"""Floating Ableton Live Remixer & 64-Pad Slicer UI (`/m4l-remixer`) and `/api/m4l/remixer/*` routes."""
import html as _html
import json
import math
import re
import secrets
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

from hypnomix.app import m4l_chat_ui as MCU
from hypnomix.core import paths

_ALLOWED_AUDIO_EXTS = frozenset({".wav", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a"})
_SLICE_WAV_RE = re.compile(r"^\d{2}_.*\.wav$")
_MAX_SOURCE_SEC = 900.0   # longer sources are skipped (15 minutes)
_KIT_LOCK = threading.Lock()
_STALE_TMP_RE = re.compile(r"^\.(?:(?:\d{2}_.*\.wav|kit\.json)\.[0-9a-f]{8}\.tmp|tmp-[A-Za-z0-9_]{6,}\.(?:wav|json))$")   # ours, and HypnoRemix's helper's

REMIXER_GENRES = (
    {"id": "organic_indie", "label": "Organic Indie Folk", "default_bpm": 96},
    {"id": "astral_trance", "label": "Astral Trance", "default_bpm": 136},
    {"id": "dubstep", "label": "Dubstep", "default_bpm": 140},
    {"id": "house", "label": "House", "default_bpm": 122},
    {"id": "hiphop", "label": "Hip-Hop", "default_bpm": 92},
    {"id": "lofi", "label": "Lo-Fi", "default_bpm": 82},
    {"id": "ambient", "label": "Ambient", "default_bpm": 80},
)

BREAKDOWN_STYLES = (
    {"id": "auto_vary", "label": "Auto-Vary"},
    {"id": "warm_pad_bridge", "label": "Warm Pad & Shimmer Bridge"},
    {"id": "filter_washout", "label": "Filter Washout -> Drop"},
    {"id": "halftime_pocket", "label": "Half-Time Pocket"},
    {"id": "arp_drift", "label": "Chord-Locked Arp Drift"},
)


def default_kit_dir():
    """Return `~/.hypnomix/ableton_kits/latest_64pad` (honouring `HYPNOMIX_HOME`)."""
    return Path(paths.HOME) / "ableton_kits" / "latest_64pad"


def _load_latest_kit():
    kf = default_kit_dir() / "kit.json"
    if not kf.is_file():
        return None
    try:
        return json.loads(kf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def get_remixer_state():
    """Return Live Set snapshot, remixer genres/breakdown options, and latest 64-pad kit info."""
    ctx = MCU.get_context()
    return {
        "connected": ctx.get("connected", False),
        "live_set": ctx.get("live_set"),
        "engine_stopped": ctx.get("engine_stopped", True),
        "genres": list(REMIXER_GENRES),
        "breakdown_styles": list(BREAKDOWN_STYLES),
        "latest_kit": _load_latest_kit(),
        "kit_dir": str(default_kit_dir()),
        "kit_json": str(default_kit_dir() / "kit.json"),
    }


def _collect_source_paths(body):
    raw = []
    if isinstance(body.get("audio_paths"), list):
        raw.extend(body["audio_paths"])
    if body.get("audio_path"):
        raw.append(body["audio_path"])
    if not raw:
        ls = MCU.get_context().get("live_set") or {}
        for c in ls.get("audio_clips") or []:
            if isinstance(c, dict) and c.get("file_path"):
                raw.append(c["file_path"])
    out = []
    seen = set()
    for item in raw:
        s = str(item or "").strip()
        if not s:
            continue
        p = Path(s).expanduser()
        try:
            if not p.is_file():
                continue
            rp = p.resolve()
        except (OSError, ValueError):
            continue
        if not rp.is_file() or rp.suffix.lower() not in _ALLOWED_AUDIO_EXTS:
            continue
        rps = str(rp)
        if rps not in seen:
            seen.add(rps)
            out.append(rp)
    return out


def _fallback_groove_notes(pads, bars=16):
    notes_pool = [int(p.get("midi_note", 36 + i)) for i, p in enumerate(pads[:64])]
    if not notes_pool:
        return []
    out = []
    steps = (0.0, 0.75, 1.5, 2.5, 3.25)
    for bar in range(max(1, int(bars))):
        base = float(bar * 4)
        for si, off in enumerate(steps):
            pitch = notes_pool[(bar * 5 + si * 3) % len(notes_pool)]
            out.append(
                {
                    "pitch": max(36, min(99, pitch)),
                    "start_time": round(base + off, 4),
                    "duration": 0.35,
                    "velocity": 78 + ((bar * 7 + si * 11) % 36),
                    "mute": 0,
                }
            )
    return out


def _first_loud(y, threshold, block=1 << 16):
    """Index of the first frame where any channel is above `threshold` (-1 when none), reading block by block so a
    long stem with a short silent start is not scanned whole."""
    import numpy as np
    for a in range(0, len(y), block):
        hit = np.flatnonzero((np.abs(y[a:a + block]) > threshold).any(axis=1))
        if hit.size:
            return a + int(hit[0])
    return -1


def _tmp_sibling(dest):
    return dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.tmp")


def _atomic_write_text(dest, text):
    """Write to a temp sibling then os.replace, so a symlink planted at `dest` is replaced, never written through."""
    tmp = _tmp_sibling(dest)
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()


def _previous_pad_names(kit_json_path):
    """File names the previous kit.json lists (the Remixer writes `file`, a HypnoRemix kit writes `wav_file`)."""
    try:
        old = json.loads(kit_json_path.read_text(encoding="utf-8"))
        pads = old.get("pads") or []
    except (OSError, ValueError, AttributeError):
        return []
    names = []
    for pad in pads if isinstance(pads, list) else []:
        if isinstance(pad, dict):
            names.append(str(pad.get("file") or pad.get("wav_file") or ""))
    return names


def _remove_previous_pads(kit_dir, kit_json_path, keep=()):
    """Delete only the pad files named by the previous kit.json (names resolved inside kit_dir; a link is unlinked itself).
    Names in `keep` are left for the caller to replace."""
    root = kit_dir.resolve()
    keep = set(keep)
    for name in _previous_pad_names(kit_json_path):
        if not name or Path(name).name != name or name in (".", "..", "kit.json") or name in keep:
            continue
        target = kit_dir / name
        try:
            if target.parent.resolve() != root or not (target.is_symlink() or target.is_file()):
                continue
            target.unlink()
        except OSError:
            pass


@contextmanager
def _kit_lock(kit_dir):
    """One kit build at a time per folder: a thread lock here plus a file lock other processes can see."""
    with _KIT_LOCK:
        fd = _open_kit_lock(kit_dir)
        try:
            yield fd is not None   # True only when the folder lock is held (other processes are kept out)
        finally:
            if fd is not None:
                _close_kit_lock(fd)   # releases the lock


def _open_kit_lock(kit_dir):
    """Open and lock `<kit_dir>/.kit.lock` without following a link planted there (a link is removed and the lock
    made fresh). Returns the descriptor, or None when locking isn't possible here. HypnoRemix's helper takes the same lock. On Windows (no `flock`, no
    O_NOFOLLOW) a link is removed before the open and checked for again after it, and the lock is `msvcrt.locking`."""
    import errno
    try:
        import fcntl
    except ImportError:
        fcntl = None
        try:
            import msvcrt  # noqa: F401  (Windows)
        except ImportError:
            return None
    path = kit_dir / ".kit.lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    for _attempt in (1, 2, 3):
        if fcntl is None and path.is_symlink():
            try:
                path.unlink()
            except OSError:
                return None
        try:
            fd = os.open(str(path), flags, 0o644)
        except OSError as exc:
            if exc.errno == errno.ELOOP and path.is_symlink():
                try:
                    path.unlink()
                except OSError:
                    return None
                continue
            return None
        if fcntl is None and path.is_symlink():   # a link planted between the check and the open: start again
            os.close(fd)
            continue
        if _lock_kit_fd(fd, fcntl):
            return fd
        os.close(fd)
        return None
    return None


def _lock_kit_fd(fd, fcntl) -> bool:
    """Wait for the exclusive lock on an open `.kit.lock` (up to 10 minutes on Windows, where a wait is ~10 s a try)."""
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return True
        except OSError:
            return False
    import errno
    import msvcrt
    import time
    busy = {errno.EACCES, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)}
    deadline = time.monotonic() + 600
    while True:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)   # byte 0; Windows retries for about 10 s, then raises
            return True
        except OSError as exc:
            if exc.errno not in busy or time.monotonic() > deadline:
                return False


def _close_kit_lock(fd) -> None:
    """Release and close a `.kit.lock` descriptor (Windows wants the byte unlocked before the close)."""
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
    if msvcrt is not None:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    os.close(fd)


def _sweep_stale_tmp(kit_dir):
    """Temp files an earlier build left after a hard stop (only ours: `.NN_*.wav.<hex>.tmp` and `.kit.json.<hex>.tmp`)."""
    for f in kit_dir.iterdir():
        if _STALE_TMP_RE.match(f.name) and (f.is_symlink() or f.is_file()):
            try:
                f.unlink()
            except OSError:
                pass


def _swap_in_kit(kit_dir, build_dir, pad_files, kit_json_text):
    """Replace the kit in kit_dir with the pads in build_dir. Every new pad is copied in under a temp name first; only
    when all of them are in place are the old pads removed and the new ones renamed over, so a full disk or a blocked
    name leaves the old kit as it was."""
    import shutil
    for name in pad_files:
        dest = kit_dir / name
        if dest.is_dir() and not dest.is_symlink():
            raise ValueError(f"'{name}' in the kit folder is a folder; move or rename it and build again")
    staged = []
    try:
        for name in pad_files:
            tmp = _tmp_sibling(kit_dir / name)
            staged.append((tmp, kit_dir / name))
            shutil.copyfile(build_dir / name, tmp)
    except OSError:
        for tmp, _ in staged:
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    _remove_previous_pads(kit_dir, kit_dir / "kit.json", keep=pad_files)
    for tmp, dest in staged:
        os.replace(tmp, dest)
    _atomic_write_text(kit_dir / "kit.json", kit_json_text)


def build_64pad_kit(body):
    """Slice Live Set audio clips with active-p85 calibration into a 64-pad kit + queue MIDI track & clip in Live."""
    if not isinstance(body, dict):
        raise ValueError("payload must be a JSON object")
    src_paths = _collect_source_paths(body)
    if not src_paths:
        raise ValueError("Provide at least one audio file or load audio clips in Live first.")

    import numpy as np
    import soundfile as sf
    from hypnomix.app import daw_sample_flip as DSF

    ls = MCU.get_context().get("live_set") or {}
    bpm = max(40.0, min(240.0, float(body.get("bpm") or ls.get("tempo") or 120.0)))
    genre = str(body.get("genre") or "organic_indie").strip().lower()
    organic_only = bool(body.get("organic_only", False))
    honor_fades = bool(body.get("honor_intro_outro_fades", True))
    breakdown_style = str(body.get("breakdown_style") or "auto_vary").strip().lower()
    blend_pct = max(0.0, min(150.0, float(body.get("remix_blend_pct") if body.get("remix_blend_pct") is not None else 100.0)))
    bars = max(4, min(64, int(body.get("bars") or 16)))
    variation = max(0.1, min(1.0, float(body.get("variation") or 0.65)))

    kits_root = (Path(paths.HOME) / "ableton_kits").resolve()
    raw_out = body.get("out_dir")
    if raw_out:
        try:
            kit_dir = Path(str(raw_out)).expanduser().resolve()
            kit_dir.relative_to(kits_root)
        except (OSError, ValueError):
            raise ValueError("out_dir must be inside ableton_kits")
        if kit_dir == kits_root:
            raise ValueError("out_dir must be a subfolder inside ableton_kits")
    else:
        kit_dir = default_kit_dir().resolve()
        try:
            kit_dir.relative_to(kits_root)
        except ValueError:
            raise ValueError("the kit folder (latest_64pad) points outside ableton_kits; remove that link and build again")
    kit_dir.mkdir(parents=True, exist_ok=True)
    sr = 48000
    with tempfile.TemporaryDirectory(prefix="hypnomix-64pad-") as td:
        tmp = Path(td)
        build_dir = tmp / "pads_new"
        build_dir.mkdir()
        stems = []
        skipped = []
        for idx, sp in enumerate(src_paths[:16]):
            try:
                info = sf.info(str(sp))
                if int(info.samplerate) > 0 and info.frames / float(info.samplerate) > _MAX_SOURCE_SEC:
                    skipped.append(f"{sp.name}: longer than {int(_MAX_SOURCE_SEC // 60)} minutes, skipped")
                    continue
                y, fsr = sf.read(str(sp), dtype="float32", always_2d=True)
            except (RuntimeError, OSError, ValueError):   # soundfile's LibsndfileError is a RuntimeError
                skipped.append(f"{sp.name}: could not be read (this format may need converting to WAV), skipped")
                continue
            if y.size == 0 or int(fsr) <= 0:
                continue
            # Trim leading silence so short micro-sample slices (perc_micro / glitch_stutter) never land on dead air
            first = _first_loud(y, 10.0 ** (-55.0 / 20.0))
            if first > 0:
                y = y[first:]
            if y.size == 0:
                continue
            y_cal = DSF._calibrate_rms(y, target_db=-18.0, max_peak=0.88, sr=int(fsr))
            cal_path = tmp / f"cal_{idx:02d}.wav"
            sf.write(str(cal_path), y_cal.astype(np.float32), int(fsr), subtype="FLOAT")   # a temp copy: no 24-bit step
            role = DSF._classify_stem_path(str(sp))
            stems.append(
                {
                    "id": f"src_{idx:02d}",
                    "name": sp.stem[:24],
                    "role": role,
                    "path": str(cal_path),
                }
            )
            sr = int(fsr)

        if not stems:
            raise ValueError("Selected audio files contained no readable audio."
                             + (" " + "; ".join(skipped) if skipped else ""))

        raw_pads = DSF.extract_sample_pad_slices(
            stems,
            bpm=bpm,
            sr=sr,
            out_dir=tmp / "slice_work",
            max_pads=64,
            version_prefix="R1",
        )
        if not raw_pads:
            raise ValueError("Could not extract non-silent slices from the selected audio.")

        blend_gain = max(0.05, blend_pct / 100.0) if blend_pct > 0 else 0.0
        pads_out = []
        for i, pad in enumerate(raw_pads[:64]):
            src_slice = Path(pad["path"])
            sy, ssr = sf.read(str(src_slice), dtype="float32", always_2d=True)
            # Active-p85 calibration per pad slice + remix blend scaling
            sy_cal = DSF._calibrate_rms(sy, target_db=-18.0, max_peak=0.88, sr=int(ssr))
            if blend_gain != 1.0:
                sy_cal = np.clip(sy_cal * blend_gain, -0.92, 0.92)
            p85_rms = DSF._active_p85_rms(sy_cal, sr=int(ssr))
            p85_db = round(20.0 * math.log10(max(1e-12, p85_rms)), 2)

            fname = f"{i + 1:02d}_{DSF._safe_file_stem(pad.get('role'), 'part')}_{DSF._safe_file_stem(pad.get('flavor'), 'clean')}.wav"
            dest_wav = kit_dir / fname
            sf.write(str(build_dir / fname), sy_cal.astype(np.float32), int(ssr), subtype="PCM_24")

            midi_note = 36 + i
            pads_out.append(
                {
                    "pad_index": i,
                    "midi_note": midi_note,
                    "note_name": pad.get("note_name") or "",
                    "label": pad.get("label") or f"Pad {i + 1:02d}",
                    "role": pad.get("role") or "other",
                    "flavor": pad.get("flavor") or "clean",
                    "file": fname,
                    "path": str(dest_wav),
                    "duration_sec": pad.get("duration_sec") or round(len(sy_cal) / float(ssr), 3),
                    "bars": pad.get("bars") or 0.5,
                    "p85_rms_db": p85_db,
                }
            )

        raw_midi = DSF.build_microsample_midi_sequence(pads_out, bpm=bpm, bars=bars, variation=variation, sparse=True)
        live_notes = []
        for n in raw_midi:
            live_notes.append(
                {
                    "pitch": max(36, min(99, int(n.get("pitch", 36)))),
                    "start_time": round(float(n.get("start_beat", 0.0)), 4),
                    "duration": round(max(0.05, float(n.get("length_beats", 0.35))), 4),
                    "velocity": max(1, min(127, int(n.get("velocity", 84)))),
                    "mute": 0,
                }
            )
        if not live_notes:
            live_notes = _fallback_groove_notes(pads_out, bars=bars)

        track_name = "64-Pad Remix Sampler"
        kit_meta = {
            "version": 1,
            "name": track_name,
            "bpm": round(bpm, 2),
            "genre": genre,
            "organic_only": organic_only,
            "honor_intro_outro_fades": honor_fades,
            "breakdown_style": breakdown_style,
            "remix_blend_pct": round(blend_pct, 1),
            "calibration": "active_p85",
            "pad_count": len(pads_out),
            "pads": pads_out,
            "midi_notes": live_notes,
        }

        kit_json_path = kit_dir / "kit.json"
        with _kit_lock(kit_dir) as locked:
            if locked:   # without the folder lock another writer's staged files could be in flight
                _sweep_stale_tmp(kit_dir)
            _swap_in_kit(kit_dir, build_dir, [pad["file"] for pad in pads_out], json.dumps(kit_meta, indent=2))

    # Queue track + 64-pad groove clip directly into Ableton Live via the LiveAPI action queue
    q_trk = MCU.queue_action(
        {
            "action": "create_midi_track",
            "name": track_name,
            "insert_index": -1,
            "label": f"Create MIDI track: {track_name}",
        }
    )
    q_clip = MCU.queue_action(
        {
            "action": "create_midi_clip",
            "track": track_name,
            "slot_index": 0,
            "clip_name": "64-Pad Remix Groove",
            "length_beats": float(bars * 4),
            "notes": live_notes,
            "label": f"Write 64-Pad Push 3 groove ({len(live_notes)} notes, Notes 36-99)",
        }
    )

    return {
        "ok": True,
        "kit_dir": str(kit_dir),
        "kit_json": str(kit_json_path),
        "pad_count": len(pads_out),
        "notes_count": len(live_notes),
        "bpm": round(bpm, 2),
        "calibration": "active_p85",
        "track_name": track_name,
        "track_seq": q_trk["seq"],
        "clip_seq": q_clip["seq"],
        "pads": pads_out[:8],
        "skipped": skipped,
    }


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>HypnoMix Remixer</title>
<style>
:root {
  --bg: #181715;
  --surface: #201e1c;
  --raised: #282522;
  --hover: #312d29;
  --line: #332e29;
  --line2: #443d36;
  --ink: #ede6da;
  --sub: #bfb6a9;
  --mute: #9a9186;
  --amber: #e0895d;
  --amber-bg: rgba(224, 137, 93, 0.16);
  --ok: #7cbf8e;
  --ok-bg: rgba(124, 191, 142, 0.14);
  --bad: #e2705f;
  --ui: "Inter", "SF Pro Text", -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
  --mono: "JetBrains Mono", "SF Mono", ui-monospace, Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }   /* hidden always wins over a display set inline or by a class */
input[type="checkbox"], input[type="range"] { accent-color: var(--amber); }   /* the theme colour, not the browser's blue */
html, body {
  margin: 0; padding: 0; width: 100%; height: 100%;
  background: var(--bg); color: var(--ink); font: 13px/1.45 var(--ui); overflow: hidden;
}
.shell { display: flex; flex-direction: column; height: 100vh; width: 100vw; }
.topbar {
  position: relative; padding: 9px 12px 8px; background: var(--surface);
  border-bottom: 1px solid var(--line); display: flex; flex-direction: column; gap: 6px; flex-shrink: 0;
}
.topbar::before {
  content: ""; position: absolute; left: 0; right: 0; top: 0; height: 2px;
  background: linear-gradient(90deg, var(--amber), var(--ok), var(--amber));
}
.row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: space-between; }
.brand { font-weight: 700; font-size: 12.5px; display: inline-flex; align-items: center; gap: 6px; }
.pill {
  display: inline-flex; align-items: center; gap: 6px; font: 11px var(--mono);
  background: var(--bg); border: 1px solid var(--line); border-radius: 99px;
  padding: 2px 9px; color: var(--sub); max-width: 100%; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
}
.dot { width: 7px; height: 7px; border-radius: 50%; background: var(--amber); flex: none; }
.dot.ok { background: var(--ok); }
.main {
  flex: 1 1 auto; overflow-y: auto; overscroll-behavior: contain; padding: 11px 12px;
  display: flex; flex-direction: column; gap: 10px;
}
.card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 9px;
  padding: 10px; display: flex; flex-direction: column; gap: 8px;
}
.card-title { font-size: 11.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--sub); }
button {
  font: inherit; color: var(--ink); background: var(--raised); border: 1px solid var(--line2);
  border-radius: 6px; padding: 5px 9px; cursor: pointer;
}
button:hover:not(:disabled) { background: var(--hover); border-color: var(--mute); }
button:disabled { opacity: 0.45; cursor: default; }
button.primary { background: var(--amber); color: #1b120c; border-color: var(--amber); font-weight: 700; }
button.mini { padding: 2px 7px; font: 11px var(--mono); color: var(--sub); }
select, input[type="text"], input[type="range"] {
  font: inherit; font-size: 12px; background: var(--bg); color: var(--ink);
  border: 1px solid var(--line2); border-radius: 6px; padding: 5px 8px; width: 100%;
}
input[type="range"] { padding: 0; border: none; background: transparent; }
.chk { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--ink); cursor: pointer; }
.clips-list { max-height: 110px; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; }
.clip-row {
  display: flex; align-items: center; gap: 6px; font-size: 11.5px; padding: 3px 6px;
  background: var(--bg); border: 1px solid var(--line); border-radius: 6px;
}
.status-msg { font: 11.5px var(--mono); color: var(--ok); }
.err-msg { font: 11.5px var(--mono); color: var(--bad); }
.muted { font-size: 11px; color: var(--mute); }
.pad-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px; }
.pad-cell {
  background: var(--bg); border: 1px solid var(--line); border-radius: 5px;
  padding: 4px 5px; font: 10.5px var(--mono); color: var(--sub); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="row">
      <div class="brand">&#10022; HypnoMix Remixer <span class="muted">&middot; 64-Pad Push 3</span></div>
      <div style="display:inline-flex;gap:4px">
        <button type="button" class="mini" data-size="400,560">S</button>
        <button type="button" class="mini" data-size="460,660">M</button>
        <button type="button" class="mini" data-size="540,820">L</button>
      </div>
    </div>
    <div class="row">
      <div class="pill"><span class="dot" id="liveDot"></span><span id="liveText">Waiting for Ableton Live&hellip;</span></div>
      <button type="button" class="mini" id="btnRefresh">Refresh</button>
    </div>
  </header>

  <main class="main">
    <section class="card">
      <div class="card-title">Remix Style &amp; Guardrails</div>
      <div>
        <div class="muted" style="margin-bottom:3px">Genre</div>
        <select id="genrePick">
          <option value="organic_indie">Organic Indie Folk</option>
          <option value="astral_trance">Astral Trance</option>
          <option value="dubstep">Dubstep</option>
          <option value="house">House</option>
          <option value="hiphop">Hip-Hop</option>
          <option value="lofi">Lo-Fi</option>
          <option value="ambient">Ambient</option>
        </select>
      </div>

      <div>
        <div class="muted" style="margin-bottom:3px">Breakdown Style</div>
        <select id="breakdownPick">
          <option value="auto_vary">Auto-Vary</option>
          <option value="warm_pad_bridge">Warm Pad &amp; Shimmer Bridge</option>
          <option value="filter_washout">Filter Washout -&gt; Drop</option>
          <option value="halftime_pocket">Half-Time Pocket</option>
          <option value="arp_drift">Chord-Locked Arp Drift</option>
        </select>
      </div>

      <label class="chk"><input type="checkbox" id="chkOrganic"> <span>Organic Recordings Only</span></label>
      <label class="chk"><input type="checkbox" id="chkFades" checked> <span>Honor Original Intro &amp; Outro Fades</span></label>

      <div>
        <div class="row">
          <span class="muted" title="How loud the remix layers sit: 100% is the matched level, up to 150% pushes them louder">Remix Layer Blend</span>
          <span class="pill" id="blendVal">100%</span>
        </div>
        <input type="range" id="blendSlider" min="0" max="150" step="5" value="100">
      </div>
    </section>

    <section class="card">
      <div class="row">
        <div class="card-title">Live Audio Sources &rarr; 64-Pad Kit</div>
        <span class="muted" title="Each pad is levelled by its loud parts, so quiet tails and silence don't throw it off">Pad levels matched</span>
      </div>
      <div class="clips-list" id="clipsList"></div>
      <div>
        <div class="muted" style="margin-bottom:3px">Or paste local stem / mix WAV path</div>
        <input type="text" id="customAudioPath" placeholder="/path/to/stem.wav (optional)">
      </div>
      <div class="row">
        <button type="button" id="btnPreviewPlan">Preview Remix Plan</button>
        <button type="button" class="primary" id="btnBuild64Pad">Build 64-Pad Kit &amp; Queue in Live</button>
      </div>
      <div id="remixerMsg" class="status-msg"></div>
    </section>

    <section class="card" id="kitSummaryCard">
      <div class="row">
        <div class="card-title">64-Pad Push 3 Kit (Notes 36&ndash;99)</div>
        <button type="button" class="mini" id="btnRevealKit">Reveal Kit Folder</button>
      </div>
      <div id="kitSummary" class="muted">No 64-pad kit built yet.</div>
      <div id="padPreviewGrid" class="pad-grid"></div>
    </section>
  </main>
</div>

<script>
window.HX_TOKEN = __TOKEN_JSON__;
(function () {
  'use strict';
  const S = { state: null, selectedClips: {}, msg: '', err: '', planSummary: '' };
  const $ = (sel) => document.querySelector(sel);

  function esc(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  async function apiGet(path) {
    const r = await fetch(path, { headers: { 'X-Hypnomix': window.HX_TOKEN || '' } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
    return d;
  }

  async function apiPost(path, body) {
    const r = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Hypnomix': window.HX_TOKEN || '' },
      body: JSON.stringify(body || {})
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status));
    return d;
  }

  function resizeMaxWindow(w, h) {
    if (window.max && typeof window.max.outlet === 'function') window.max.outlet('resize', w, h);
    else if (window.MaxAPI && typeof window.MaxAPI.outlet === 'function') window.MaxAPI.outlet('resize', w, h);
  }

  function selectedAudioPaths() {
    const ls = S.state && S.state.live_set;
    const clips = (ls && Array.isArray(ls.audio_clips)) ? ls.audio_clips : [];
    const out = clips.filter((c) => S.selectedClips[c.file_path] !== false && c.file_path).map((c) => c.file_path);
    const custom = ($('#customAudioPath') && $('#customAudioPath').value || '').trim();
    if (custom) out.push(custom);
    return out;
  }

  function render() {
    const st = S.state || {};
    const ls = st.live_set;
    const dot = $('#liveDot');
    const txt = $('#liveText');
    if (dot && txt) {
      dot.className = 'dot' + (st.connected ? ' ok' : '');
      txt.textContent = ls
        ? (Number(ls.tempo || 120).toFixed(1) + ' BPM · ' + (ls.audio_clips || []).length + ' audio clips')
        : (st.connected ? 'Connected to Live' : 'Waiting for Live Set…');
    }

    const clips = (ls && Array.isArray(ls.audio_clips)) ? ls.audio_clips : [];
    const clipsEl = $('#clipsList');
    if (clipsEl) {
      clipsEl.innerHTML = clips.length
        ? clips.map((c, i) => {
            const chk = S.selectedClips[c.file_path] !== false ? ' checked' : '';
            return '<label class="clip-row"><input type="checkbox" data-clip-idx="' + i + '"' + chk + '>'
              + '<span><b>' + esc(c.track || 'Track') + '</b> · ' + esc(c.name || c.file_path) + '</span></label>';
          }).join('')
        : '<div class="muted">No Live audio clips detected yet, or enter a WAV path below.</div>';
    }

    const msgEl = $('#remixerMsg');
    if (msgEl) {
      msgEl.className = S.err ? 'err-msg' : 'status-msg';
      msgEl.textContent = S.err || S.msg || S.planSummary || '';
    }

    const kit = st.latest_kit;
    const ksEl = $('#kitSummary');
    const gridEl = $('#padPreviewGrid');
    if (ksEl && gridEl) {
      if (kit && Array.isArray(kit.pads)) {
        ksEl.textContent = kit.pad_count + ' WAV slices · ' + kit.bpm + ' BPM · ' + kit.genre + ' · ' + kit.calibration;
        gridEl.innerHTML = kit.pads.slice(0, 12).map((p) =>
          '<div class="pad-cell" title="' + esc(p.label) + '">N' + esc(p.midi_note) + ' ' + esc(p.role) + '</div>'
        ).join('');
      } else {
        ksEl.textContent = 'No 64-pad kit exported yet.';
        gridEl.innerHTML = '';
      }
    }
  }

  async function refresh() {
    try {
      S.state = await apiGet('/api/m4l/remixer/state');
      render();
    } catch (e) {
      S.err = e.message;
      render();
    }
  }

  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('button');
    if (!btn) return;
    if (btn.dataset.size) {
      const p = btn.dataset.size.split(',').map((n) => parseInt(n, 10));
      resizeMaxWindow(p[0], p[1]);
      return;
    }
    if (btn.id === 'btnRefresh') { await refresh(); return; }
    if (btn.id === 'btnBuild64Pad') {
      btn.disabled = true;
      S.err = '';
      S.msg = 'Slicing 64-pad kit with active-p85 calibration…';
      render();
      try {
        const res = await apiPost('/api/m4l/remixer/build_64pad_kit', {
          audio_paths: selectedAudioPaths(),
          genre: $('#genrePick').value,
          organic_only: !!$('#chkOrganic').checked,
          honor_intro_outro_fades: !!$('#chkFades').checked,
          breakdown_style: $('#breakdownPick').value,
          remix_blend_pct: parseFloat($('#blendSlider').value || '100')
        });
        S.msg = 'Exported ' + res.pad_count + ' pads & queued "' + res.track_name + '" (' + res.notes_count + ' notes) in Live!';
        await refresh();
      } catch (err) {
        S.err = err.message;
        render();
      } finally {
        btn.disabled = false;
      }
      return;
    }
    if (btn.id === 'btnPreviewPlan') {
      S.err = '';
      try {
        const ls = (S.state && S.state.live_set) || {};
        const paths = selectedAudioPaths();
        const r = await apiPost('/api/daw/remix/build', {
          genre: $('#genrePick').value,
          bpm: Number(ls.tempo || 120),
          organic_only: !!$('#chkOrganic').checked,
          honor_intro_outro_fades: !!$('#chkFades').checked,
          breakdown_style: $('#breakdownPick').value,
          remix_blend_pct: parseFloat($('#blendSlider').value || '100'),
          host_audio_paths: paths,
          daw: 'ableton_live'
        });
        S.planSummary = 'Plan: ' + (r.genre_label || r.genre) + ' @ ' + r.bpm + ' BPM · Breakdown: ' + (r.resolved_breakdown_style || r.breakdown_style);
        render();
      } catch (err) {
        S.err = err.message;
        render();
      }
      return;
    }
    if (btn.id === 'btnRevealKit') {
      const kf = (S.state && S.state.kit_json) || ((S.state && S.state.kit_dir) ? (S.state.kit_dir.replace(/[\\/]+$/, '') + '/kit.json') : '');
      if (kf) {
        apiPost('/api/m4l/reveal', { path: kf }).catch((err) => { S.err = err.message; render(); });
      }
    }
  });

  document.addEventListener('input', (e) => {
    if (e.target && e.target.id === 'blendSlider' && $('#blendVal')) {
      $('#blendVal').textContent = e.target.value + '%';
    }
  });

  document.addEventListener('change', (e) => {
    if (e.target && e.target.dataset && e.target.dataset.clipIdx != null) {
      const ls = S.state && S.state.live_set;
      const clips = (ls && ls.audio_clips) || [];
      const cl = clips[parseInt(e.target.dataset.clipIdx, 10)];
      if (cl && cl.file_path) S.selectedClips[cl.file_path] = !!e.target.checked;
    }
  });

  setInterval(() => { if (!document.hidden) refresh(); }, 2500);
  refresh();
})();
</script>
</body>
</html>
"""


def render_m4l_remixer_html(token="", nonce=""):
    """Render the `/m4l-remixer` UI page with `HX_TOKEN` and optional CSP `nonce`."""
    page = HTML_TEMPLATE.replace("__TOKEN_JSON__", json.dumps(str(token or "")))
    if nonce:
        safe_nonce = _html.escape(str(nonce), quote=True)
        page = page.replace("<script>", f'<script nonce="{safe_nonce}">', 1)
    return page


def handle_get(path, q, token=""):
    """Serve `/m4l-remixer` and `/api/m4l/remixer/*` GET routes."""
    MCU._ensure_standalone("m4l")
    if path in ("/m4l-remixer", "/m4l-remixer/"):
        nonce = secrets.token_urlsafe(16)
        body = render_m4l_remixer_html(token, nonce=nonce).encode("utf-8")
        return 200, body, "text/html; charset=utf-8", None, nonce
    if path == "/api/m4l/remixer/state":
        return 200, get_remixer_state()
    return None


def handle_post(path, body):
    """Serve `/api/m4l/remixer/*` POST routes."""
    MCU._ensure_standalone("m4l")
    if path == "/api/m4l/remixer/build_64pad_kit":
        return 200, build_64pad_kit(body)
    return None
