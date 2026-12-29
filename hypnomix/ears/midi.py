#!/usr/bin/env python3
"""Turn audio into MIDI with Spotify's Basic Pitch, estimate the key from the notes,
and optionally drop the notes into a Session View clip in Live.

Works best on one instrument or voice: a sung or hummed idea, or a stem from ears/separate.py.

Usage:
    hypnomix midi idea.wav [--out DIR] [--bpm 64]
            [--onset 0.5] [--frame 0.3] [--min-ms 80] [--fmin 60] [--fmax 2000]
            [--to-live TRACK SLOT]     # write into Live (track name or index, scene slot index)

Writes <out>/<name>.mid and prints note count, range and key.
"""
from hypnomix.core.paths import out_at
from hypnomix.core import args as A
import argparse, bisect, importlib.util, math, shutil, struct, subprocess, sys, tempfile, warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
from hypnomix.core.paths import out as out_dir
PITCHES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
# Krumhansl-Kessler key profiles
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def key_from_notes(notes):
    hist = np.zeros(12)
    for start, end, pitch, amp, _ in notes:
        hist[int(pitch) % 12] += (end - start) * amp
    if not (hist.sum() > 0) or hist.std() == 0:   # nothing, or every pitch class equal: no key (corrcoef would be NaN)
        return "?", 0.0
    scores = [(np.corrcoef(hist, np.roll(prof, k))[0, 1], f"{PITCHES[k]} {mode}")
              for prof, mode in ((MAJOR, "major"), (MINOR, "minor")) for k in range(12)]
    scores.sort(reverse=True)
    return scores[0][1], round(float(scores[0][0]), 2)


def to_live(notes, track, slot, bpm):
    from hypnomix.live.osc import Live
    live = Live()
    bpm = bpm or live.tempo()
    tid = live.tid(track)
    beat = lambda s: s * bpm / 60.0
    length = max(4.0, np.ceil(beat(max(e for _, e, *_ in notes)) / 4) * 4)
    if live.query("/live/clip_slot/get/has_clip", tid, slot)[2]:
        raise SystemExit(f"slot {slot} on {live.name(tid)} already has a clip; pick an empty one")
    live.send("/live/clip_slot/create_clip", tid, slot, float(length))
    live.query("/live/clip_slot/get/has_clip", tid, slot)  # wait until it exists
    flat = []
    for s, e, p, amp, _ in notes:
        flat += [int(p), float(beat(s)), float(max(beat(e) - beat(s), 1 / 16)), int(np.clip(amp * 127, 1, 127)), False]
    for i in range(0, len(flat), 5 * 64):  # keep OSC packets small
        live.send("/live/clip/add/notes", tid, slot, *flat[i:i + 5 * 64])
    live.send("/live/clip/set/name", tid, slot, "Basic Pitch")
    print(f"wrote {len(notes)} notes into {live.name(tid)} slot {slot} ({length:.0f} beats at {bpm:g} BPM)", file=sys.stderr)
    live.close()


def _read_vlq(data, pos):
    val = 0
    while pos < len(data):
        b = data[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return val, pos


def _parse_smf_notes(midi_path, default_bpm=120.0):
    """Zero-dependency Standard MIDI File reader returning sorted (start_s, end_s, pitch, amp, track_name)."""
    raw = Path(midi_path).read_bytes()
    if len(raw) < 14 or raw[:4] != b"MThd":
        raise ValueError(f"not a valid Standard MIDI file: {midi_path}")
    hdr_len, _fmt, n_tracks, division = struct.unpack(">IHHH", raw[4:14])
    if division & 0x8000:
        raise ValueError("SMPTE timecode MIDI files are not supported")
    tpq = max(1, division)
    pos = 8 + hdr_len

    # Collect tempo changes and note events in ticks across all tracks
    tempos = [(0, 60_000_000.0 / max(20.0, float(default_bpm or 120.0)))]
    raw_notes = []  # (start_tick, end_tick, pitch, velocity, track_name, is_drum)

    for t_idx in range(n_tracks):
        if pos + 8 > len(raw) or raw[pos:pos + 4] != b"MTrk":
            break
        trk_len = struct.unpack(">I", raw[pos + 4:pos + 8])[0]
        end_pos = min(len(raw), pos + 8 + trk_len)
        p = pos + 8
        tick = 0
        running = 0
        track_name = f"Track {t_idx + 1}"
        active = {}  # (ch, pitch) -> (start_tick, vel)

        while p < end_pos:
            delta, p = _read_vlq(raw, p)
            tick += delta
            if p >= end_pos:
                break
            status = raw[p]
            if status & 0x80:
                p += 1
                if status < 0xF0:
                    running = status
            else:
                status = running

            if status == 0xFF:
                if p >= end_pos:
                    break
                meta_type = raw[p]
                p += 1
                m_len, p = _read_vlq(raw, p)
                m_data = raw[p:p + m_len]
                p += m_len
                if meta_type == 0x51 and len(m_data) == 3:
                    us_per_qn = (m_data[0] << 16) | (m_data[1] << 8) | m_data[2]
                    if us_per_qn > 0:
                        tempos.append((tick, float(us_per_qn)))
                elif meta_type == 0x03 and m_data:
                    track_name = m_data.decode("utf-8", errors="replace").strip() or track_name
            elif status in (0xF0, 0xF7):
                s_len, p = _read_vlq(raw, p)
                p += s_len
            else:
                ev_type = status & 0xF0
                ch = status & 0x0F
                if ev_type in (0xC0, 0xD0):
                    p += 1
                elif ev_type in (0x80, 0x90, 0xA0, 0xB0, 0xE0):
                    if p + 2 > end_pos:
                        break
                    d1, d2 = raw[p], raw[p + 1]
                    p += 2
                    if ev_type == 0x90 and d2 > 0:
                        active[(ch, d1)] = (tick, d2)
                    elif ev_type == 0x80 or (ev_type == 0x90 and d2 == 0):
                        prev = active.pop((ch, d1), None)
                        if prev is not None and tick > prev[0]:
                            raw_notes.append((prev[0], tick, d1, prev[1], track_name, ch == 9))
                else:
                    break

        for (ch, pitch), (st, vel) in active.items():
            raw_notes.append((st, max(st + tpq // 4, tick), pitch, vel, track_name, ch == 9))
        pos = end_pos

    tempos.sort(key=lambda x: x[0])

    # seconds at every tempo change, summed once (was re-summed for every note: notes x tempo changes)
    t_ticks = [tt for tt, _ in tempos]
    t_secs, sec, last_t, cur_us = [], 0.0, 0, tempos[0][1]
    for tt, us in tempos:
        sec += (tt - last_t) * (cur_us / 1_000_000.0) / tpq
        t_secs.append(sec)
        last_t, cur_us = tt, us

    def _tick_to_sec(t_val):
        k = bisect.bisect_left(t_ticks, t_val)          # tempo changes strictly before t_val
        if k == 0:
            return 0.0 + (t_val - 0) * (tempos[0][1] / 1_000_000.0) / tpq
        return t_secs[k - 1] + (t_val - t_ticks[k - 1]) * (tempos[k - 1][1] / 1_000_000.0) / tpq

    notes = []
    for st, en, pitch, vel, tname, is_drum in raw_notes:
        s_sec = _tick_to_sec(st)
        e_sec = max(s_sec + 0.02, _tick_to_sec(en))
        amp = max(0.01, min(1.0, float(vel) / 127.0))
        meta = {"track": tname, "is_drum": bool(is_drum)}
        notes.append((s_sec, e_sec, int(pitch), amp, meta))
    notes.sort(key=lambda n: (n[0], n[2]))
    return notes


def dettato_available():
    """Return True when KobiMusic's optional Dettato multi-instrument transcriber is installed."""
    if sys.version_info < (3, 10):
        return False
    try:
        return importlib.util.find_spec("dettato") is not None
    except (ImportError, ValueError):
        return False


def transcribe_dettato(audio, bpm=120, device="auto"):
    """Transcribe an audio file into multi-instrument + drum MIDI using KobiMusic's Dettato (Apache-2.0).

    Supports offline weights via the ``DETTATO_WEIGHTS`` environment variable.
    Returns ``(midi_bytes, sorted_notes)`` where ``sorted_notes`` are
    ``(start_s, end_s, pitch, amp, meta)`` tuples with ``meta = {"track", "program", "is_drum"}``.
    """
    try:
        import dettato
    except ImportError as exc:
        from hypnomix.extras import hint
        raise ImportError(f"audio to MIDI (Dettato): {hint('dettato')}") from exc

    dev = str(device or "auto").strip().lower()
    if dev == "auto":
        result = dettato.transcribe(str(audio))
    else:
        model = dettato.Dettato.from_pretrained(dev)
        result = model.transcribe(str(audio))

    with tempfile.TemporaryDirectory(prefix="hypnomix-dettato-") as td:
        out_mid = Path(td) / "out.mid"
        result.save_midi(str(out_mid))
        if not out_mid.is_file():
            raise RuntimeError("Dettato finished without writing a .mid file")
        midi_bytes = out_mid.read_bytes()

    notes = []
    tracks = getattr(result, "tracks", None)
    if tracks is None or isinstance(tracks, (str, bytes)):
        tracks = ()
    for idx, tr in enumerate(tracks):
        tname = str(getattr(tr, "name", "") or f"Track {idx + 1}")
        raw_prog = getattr(tr, "program", 0)
        try:
            prog_f = float(raw_prog if raw_prog is not None else 0)
            program = max(0, min(127, int(round(prog_f)))) if math.isfinite(prog_f) else 0
        except (TypeError, ValueError):
            program = 0
        is_drum = bool(getattr(tr, "is_drum", False))
        meta = {"track": tname, "program": program, "is_drum": is_drum}
        tr_notes = getattr(tr, "notes", None)
        if tr_notes is None or isinstance(tr_notes, (str, bytes, dict)):
            continue
        if isinstance(tr_notes, np.ndarray):
            if tr_notes.ndim == 0 or tr_notes.size == 0:
                continue
            if tr_notes.ndim == 1:
                tr_notes = [tr_notes]
            elif tr_notes.ndim > 2:
                continue
        for row in tr_notes:
            if isinstance(row, (str, bytes, dict)) or not hasattr(row, "__len__"):
                continue
            try:
                if len(row) < 4:
                    continue
                start_s = float(row[0])
                end_raw = float(row[1])
                pitch_f = float(row[2])
                vel = float(row[3])
            except (TypeError, ValueError, IndexError):
                continue
            if not (math.isfinite(start_s) and math.isfinite(end_raw) and math.isfinite(pitch_f)):
                continue
            start_s = max(0.0, start_s)
            end_s = max(start_s + 0.02, end_raw)
            pitch = max(0, min(127, int(round(pitch_f))))
            if not math.isfinite(vel) or vel <= 0.0:
                amp = 0.01
            else:
                amp = max(0.01, min(1.0, vel / 127.0 if vel > 1.0 else vel))
            notes.append((start_s, end_s, pitch, amp, dict(meta)))
    notes.sort(key=lambda n: (n[0], n[2]))
    return midi_bytes, notes


def muscriptor_available(muscriptor_bin=None):
    """Return path to a locally installed `muscriptor` CLI binary, or None."""
    if muscriptor_bin:
        p = Path(muscriptor_bin)
        return str(p) if p.is_file() else shutil.which(str(muscriptor_bin))
    return shutil.which("muscriptor")


def transcribe_muscriptor(audio, bpm=120, muscriptor_bin=None, timeout=180):
    """Transcribe an audio file using a user-installed MuScriptor CLI (MIT code; weights user-supplied).

    Returns (midi_bytes, sorted_notes) where sorted_notes are (start_s, end_s, pitch, amp, meta).
    """
    exe = muscriptor_available(muscriptor_bin)
    if not exe:
        raise ImportError(
            "muscriptor CLI not found on PATH. Install NeuralNote v2 from the HypnoMix Store "
            "or install muscriptor locally (`uvx muscriptor`) to enable multi-instrument transcription."
        )
    with tempfile.TemporaryDirectory(prefix="hypnomix-muscriptor-") as td:
        out_mid = Path(td) / "out.mid"
        cmd = [exe, "transcribe", str(audio), "--output", str(out_mid)]
        if bpm:
            cmd += ["--bpm", str(float(bpm)), "--fixed-tempo"]
        from hypnomix.core.tools import no_window_kwargs
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=timeout, **no_window_kwargs())   # no console window flashing up on Windows
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"muscriptor took longer than {timeout} s and was stopped; try a shorter file") from None
        except OSError as e:                             # missing, not executable, or blocked by the OS
            raise RuntimeError(f"muscriptor could not be started: {e}") from None
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[:300]
            raise RuntimeError(f"muscriptor transcribe failed (exit {proc.returncode}): {detail}")
        if not out_mid.is_file():
            # Some CLI versions write <stem>.mid inside an output directory
            mids = list(Path(td).rglob("*.mid"))
            if not mids:
                raise RuntimeError("muscriptor finished without writing a .mid file")
            out_mid = mids[0]
        midi_bytes = out_mid.read_bytes()
        notes = _parse_smf_notes(out_mid, default_bpm=bpm or 120)
    return midi_bytes, notes


def transcribe(audio, bpm=120, onset=0.5, frame=0.3, min_ms=80, fmin=None, fmax=None, backend="basic_pitch", device="auto"):
    """Transcribe an audio file to notes with Basic Pitch, Dettato, or user-installed MuScriptor."""
    if backend == "dettato":
        return transcribe_dettato(audio, bpm=bpm, device=device)
    if backend == "muscriptor":
        return transcribe_muscriptor(audio, bpm=bpm)
    if backend == "auto":
        if dettato_available():
            try:
                return transcribe_dettato(audio, bpm=bpm, device=device)
            except Exception:
                pass
        if muscriptor_available():
            try:
                return transcribe_muscriptor(audio, bpm=bpm)
            except Exception:
                pass
    try:
        from basic_pitch.inference import predict
        from basic_pitch import ICASSP_2022_MODEL_PATH
    except ImportError as e:
        from hypnomix.extras import hint
        raise ImportError(f"audio to MIDI: {hint('ml')}") from e
    _, midi, notes = predict(str(audio), ICASSP_2022_MODEL_PATH, onset_threshold=onset, frame_threshold=frame,
                             minimum_note_length=min_ms, minimum_frequency=fmin, maximum_frequency=fmax,
                             midi_tempo=bpm or 120)
    return midi, sorted(notes, key=lambda n: n[0])


def transcribe_array(y, sr, bpm=120, onset=0.5, frame=0.3, min_ms=80, fmin=None, fmax=None):
    """Transcribe a mono numpy audio array to notes: returns sorted [(start_s, end_s, pitch, amp, ...)]."""
    import soundfile as sf
    if isinstance(sr, bool) or not isinstance(sr, (int, float)) or not math.isfinite(sr) or sr <= 0:
        raise ValueError(f"sr must be a positive finite number, got {sr!r}")
    arr = np.asarray(y, dtype=np.float32)
    if arr.size == 0:
        return []
    if not np.isfinite(arr).all():
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    if arr.ndim == 2:
        arr = arr.mean(axis=1)
    elif arr.ndim > 2:
        arr = arr.reshape(-1)
    with tempfile.TemporaryDirectory(prefix="hypnomix-midi-") as td:
        wav = Path(td) / "part.wav"
        sf.write(str(wav), np.ascontiguousarray(arr, dtype=np.float32), max(1, int(round(sr))))
        _, notes = transcribe(wav, bpm=bpm, onset=onset, frame=frame, min_ms=min_ms, fmin=fmin, fmax=fmax)
    return notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("--out", default=None)
    ap.add_argument("--bpm", type=A.number(20, 400), help="tempo (20 to 400) written into the .mid and used for Live (default: Live's tempo, else 120)")
    ap.add_argument("--onset", type=float, default=0.5, help="higher = fewer notes start")
    ap.add_argument("--frame", type=float, default=0.3, help="higher = notes end sooner")
    ap.add_argument("--min-ms", type=float, default=80)
    ap.add_argument("--fmin", type=float); ap.add_argument("--fmax", type=float)
    ap.add_argument("--backend", choices=("auto", "dettato", "basic_pitch", "muscriptor"), default="basic_pitch",
                    help="transcription backend (basic_pitch default; dettato for multi-instrument + drums; muscriptor CLI)")
    ap.add_argument("--device", choices=("auto", "mps", "cuda", "cpu"), default="auto",
                    help="compute device for dettato (default: auto)")
    ap.add_argument("--to-live", nargs=2, metavar=("TRACK", "SLOT"))
    a = ap.parse_args()

    try:
        midi, notes = transcribe(a.audio, bpm=a.bpm or 120, onset=a.onset, frame=a.frame,
                                 min_ms=a.min_ms, fmin=a.fmin, fmax=a.fmax, backend=a.backend, device=a.device)
    except (ImportError, RuntimeError) as e:
        sys.exit(str(e))
    if not notes:
        raise SystemExit("no notes found — try a lower --onset/--frame")
    out = out_at(a.out, "midi"); out.mkdir(parents=True, exist_ok=True)
    mid = out / (Path(a.audio).stem + ".mid")
    if isinstance(midi, (bytes, bytearray)):
        mid.write_bytes(midi)
    else:
        midi.write(str(mid))
    lo, hi = min(int(n[2]) for n in notes), max(int(n[2]) for n in notes)
    name = lambda p: f"{PITCHES[p % 12]}{p // 12 - 1}"
    key, conf = key_from_notes(notes)
    print(f"{len(notes)} notes, {name(lo)}–{name(hi)}, key {key} (r={conf}) → {mid}")
    if a.to_live:
        to_live(notes, a.to_live[0], int(a.to_live[1]), a.bpm)


if __name__ == "__main__":
    main()
