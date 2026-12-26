"""HypnoDAW: Lyric Scanner, Timestamped Lyric Map, Editor & .txt Exporter (backend).

A song's lyrics as plain data, one dict per line:

    {"id": "ly1a2b3c", "start_sec": 12.4, "end_sec": 16.1,
     "start_beat": 24.8, "end_beat": 32.2, "bar": 7,
     "text": "Never let go of the light", "section": "Verse 1",
     "confidence": 0.92,
     "words": [{"word": "Never", "start_sec": 12.4, "end_sec": 12.9,
                "start_beat": 24.8, "end_beat": 25.8}]}

What it does:
  - scan_lyrics_from_audio: scans a vocal track or mix for lyrical content and word/line timestamps
    using the best available local backend (mlx-whisper, faster-whisper, openai-whisper, whisper-cli,
    macOS Speech framework, or built-in vocal-phrase detection fallback — zero paid API calls);
  - align_lyrics_text: aligns pasted or edited lyric lines to detected vocal phrases in the audio
    (pure Python + numpy, works offline on every OS);
  - find_lyrics: searches lyric lines and words for a user-referenced phrase and returns exact
    bars, beats, and seconds so users and the AI Assistant can pinpoint mix/vocal fixes by lyric;
  - format_lyrics_txt / export_lyrics_txt: formats and atomically exports editable lyrics to a .txt file
    (plain lyric sheet or timestamped with mm:ss and bar numbers);
  - save / load: persisted with the session (<session folder>/hypnomix/lyrics.json), written atomically.

Pure Python + lazy numpy (no heavy imports at module load time so server startup stays fast).
Mounted on the Studio server by get_routes() (wired in server.py).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

STATE_VERSION = 1
MAX_LINES = 2000
MAX_SEC = 86_400.0
_VOCAL_NAME_RE = re.compile(r"(?:^|[\s_\-.])(vox|vocal|vocals|lead|sing|singer|voice|rap|lyric|main\s*v)(?:$|[\s_\-.0-9])", re.I)
_AUDIO_EXTS = (".wav", ".flac", ".aif", ".aiff", ".mp3", ".ogg", ".m4a")
_WORD_CLEAN_RE = re.compile(r"[^\w']+", re.UNICODE)
_SECTION_LINE_RE = re.compile(r"^\[([^\[\]]{1,48})\]$")
_TS_LINE_RE = re.compile(
    r"^\s*\[(?:(\d+):(\d+(?:\.\d+)?))(?:\s*[|·\-–]\s*(?:Bar|bar)\s*(\d+(?:\.\d+)?))?\]\s*(.+?)\s*$"
)


class _LazyNumpy:
    """Import numpy only when audio analysis actually runs (keeps server startup budget clean)."""

    def __getattr__(self, name: str) -> Any:
        import numpy
        return getattr(numpy, name)


np = _LazyNumpy()


def _real(value: Any, what: str, default: float = 0.0) -> float:
    if value is None or value == "":
        return float(default)
    if isinstance(value, bool):
        raise ValueError(f"{what} must be a number")
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{what} must be a number") from None
    if not math.isfinite(v):
        raise ValueError(f"{what} must be a real number")
    return v


def _bpm_val(bpm: Any) -> float:
    v = _real(bpm, "bpm", 120.0)
    return v if 20.0 <= v <= 400.0 else 120.0


def _bpb_val(bpb: Any) -> int:
    try:
        n = int(round(_real(bpb, "beats_per_bar", 4)))
    except ValueError:
        return 4
    return n if 1 <= n <= 16 else 4


def sec_to_beat(sec: float, bpm: float = 120.0) -> float:
    return round(max(0.0, float(sec)) * (_bpm_val(bpm) / 60.0), 3)


def beat_to_sec(beat: float, bpm: float = 120.0) -> float:
    return round(max(0.0, float(beat)) * (60.0 / _bpm_val(bpm)), 3)


def beat_to_bar(beat: float, beats_per_bar: int = 4) -> int:
    bpb = _bpb_val(beats_per_bar)
    return int(math.floor(max(0.0, float(beat)) / bpb)) + 1


def fmt_timestamp(sec: float) -> str:
    s = max(0.0, float(sec))
    m = int(s // 60)
    r = s - (m * 60)
    return f"{m}:{r:04.1f}"


def _line_id(start_sec: float, text: str, idx: int) -> str:
    raw = f"{start_sec:.3f}|{text}|{idx}".encode("utf-8", "replace")
    return "ly" + hashlib.sha1(raw).hexdigest()[:8]


def _normalize_words(words: Any, bpm: float) -> list[dict[str, Any]]:
    if not isinstance(words, list):
        return []
    out: list[dict[str, Any]] = []
    for item in words[:256]:
        if not isinstance(item, dict):
            continue
        w = str(item.get("word") or item.get("text") or "").strip()
        if not w:
            continue
        s0 = max(0.0, min(MAX_SEC, _real(item.get("start_sec"), "word start_sec", 0.0)))
        s1 = max(s0, min(MAX_SEC, _real(item.get("end_sec"), "word end_sec", s0 + 0.15)))
        b0 = sec_to_beat(s0, bpm) if item.get("start_beat") is None else max(0.0, _real(item.get("start_beat"), "word start_beat", 0.0))
        b1 = sec_to_beat(s1, bpm) if item.get("end_beat") is None else max(b0, _real(item.get("end_beat"), "word end_beat", b0))
        out.append({
            "word": w,
            "start_sec": round(s0, 3),
            "end_sec": round(s1, 3),
            "start_beat": round(b0, 3),
            "end_beat": round(b1, 3),
        })
    return out


def normalize_lines(lines: Any, bpm: float = 120.0, beats_per_bar: int = 4) -> list[dict[str, Any]]:
    """Validate and sort lyric lines into canonical dicts."""
    if not isinstance(lines, list):
        return []
    bpm_f = _bpm_val(bpm)
    bpb = _bpb_val(beats_per_bar)
    cleaned: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, raw in enumerate(lines[:MAX_LINES]):
        if isinstance(raw, str):
            txt = raw.strip()
            if not txt:
                continue
            s0 = idx * (4.0 * 60.0 / bpm_f)
            s1 = s0 + (3.5 * 60.0 / bpm_f)
            raw = {"text": txt, "start_sec": s0, "end_sec": s1}
        if not isinstance(raw, dict):
            continue
        txt = str(raw.get("text") or "").strip()
        if not txt:
            continue
        has_sec = raw.get("start_sec") is not None
        has_beat = raw.get("start_beat") is not None
        if has_sec:
            s0 = max(0.0, min(MAX_SEC, _real(raw.get("start_sec"), "start_sec", 0.0)))
            b0 = sec_to_beat(s0, bpm_f) if not has_beat else max(0.0, _real(raw.get("start_beat"), "start_beat", 0.0))
        elif has_beat:
            b0 = max(0.0, _real(raw.get("start_beat"), "start_beat", 0.0))
            s0 = beat_to_sec(b0, bpm_f)
        else:
            s0 = 0.0
            b0 = 0.0

        if raw.get("end_sec") is not None:
            s1 = max(s0, min(MAX_SEC, _real(raw.get("end_sec"), "end_sec", s0 + 1.0)))
            b1 = sec_to_beat(s1, bpm_f) if raw.get("end_beat") is None else max(b0, _real(raw.get("end_beat"), "end_beat", b0))
        elif raw.get("end_beat") is not None:
            b1 = max(b0, _real(raw.get("end_beat"), "end_beat", b0 + 2.0))
            s1 = beat_to_sec(b1, bpm_f)
        else:
            s1 = round(s0 + max(1.0, min(8.0, len(txt) * 0.08)), 3)
            b1 = sec_to_beat(s1, bpm_f)

        lid = str(raw.get("id") or "").strip() or _line_id(s0, txt, idx)
        if lid in seen_ids:
            lid = _line_id(s0, txt, idx + len(seen_ids) + 1)
        seen_ids.add(lid)

        sec_label = str(raw.get("section") or "").strip()[:48]
        conf = raw.get("confidence")
        conf_val = None
        if conf is not None and not isinstance(conf, bool):
            try:
                cf = float(conf)
                if math.isfinite(cf):
                    conf_val = round(max(0.0, min(1.0, cf)), 3)
            except (TypeError, ValueError):
                pass

        cleaned.append({
            "id": lid,
            "start_sec": round(s0, 3),
            "end_sec": round(s1, 3),
            "start_beat": round(b0, 3),
            "end_beat": round(b1, 3),
            "bar": beat_to_bar(b0, bpb),
            "text": txt,
            "section": sec_label,
            "confidence": conf_val,
            "words": _normalize_words(raw.get("words"), bpm_f),
        })

    cleaned.sort(key=lambda r: (r["start_sec"], r["start_beat"], r["id"]))
    return cleaned


def parse_lyrics_text(text: str, bpm: float = 120.0, beats_per_bar: int = 4,
                      duration_sec: float | None = None) -> list[dict[str, Any]]:
    """Parse plain or timestamped lyrics text into normalized lyric line dicts.

    Supports:
      - Section headers like ``[Verse 1]`` or ``[Chorus]``
      - Timestamped lines like ``[0:12.4 | Bar 7] Never let go of the light``
      - Plain lyric lines (spaced evenly across ``duration_sec`` or 1 bar each)
    """
    bpm_f = _bpm_val(bpm)
    bpb = _bpb_val(beats_per_bar)
    raw_lines = [ln.strip() for ln in str(text or "").splitlines()]
    parsed: list[dict[str, Any]] = []
    current_section = ""
    untimed_indices: list[int] = []

    for raw in raw_lines:
        if not raw:
            continue
        sm = _SECTION_LINE_RE.match(raw)
        if sm:
            current_section = sm.group(1).strip()
            continue
        tm = _TS_LINE_RE.match(raw)
        if tm:
            mins = int(tm.group(1))
            secs = float(tm.group(2))
            s0 = mins * 60.0 + secs
            lyric_txt = tm.group(4).strip()
            if lyric_txt:
                parsed.append({
                    "start_sec": s0,
                    "end_sec": None,
                    "text": lyric_txt,
                    "section": current_section,
                })
            continue
        untimed_indices.append(len(parsed))
        parsed.append({
            "start_sec": None,
            "end_sec": None,
            "text": raw,
            "section": current_section,
        })

    if not parsed:
        return []

    bar_sec = bpb * (60.0 / bpm_f)
    total = float(duration_sec) if (duration_sec and duration_sec > 0) else max(bar_sec * len(parsed), 4.0)
    if len(untimed_indices) == len(parsed):
        step = total / max(1, len(parsed))
        for i, item in enumerate(parsed):
            item["start_sec"] = round(i * step, 3)
            item["end_sec"] = round(min(total, (i + 1) * step - min(0.15, step * 0.1)), 3)
    else:
        for i, item in enumerate(parsed):
            if item["start_sec"] is None:
                prev_s = parsed[i - 1]["start_sec"] if i > 0 and parsed[i - 1]["start_sec"] is not None else 0.0
                item["start_sec"] = round(prev_s + bar_sec, 3)
        for i, item in enumerate(parsed):
            if item["end_sec"] is None:
                nxt = parsed[i + 1]["start_sec"] if i + 1 < len(parsed) else item["start_sec"] + bar_sec
                item["end_sec"] = round(max(item["start_sec"] + 0.4, min(nxt - 0.1, item["start_sec"] + bar_sec * 2)), 3)

    return normalize_lines(parsed, bpm=bpm_f, beats_per_bar=bpb)


# ------------------------------------------------------------------ audio reading & vocal phrase detection
def _read_mono_audio(path: str | Path, target_sr: int = 16000) -> tuple[Any, int, float]:
    """Read an audio file as mono float32 at ``target_sr`` -> (samples, sr, duration_sec)."""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"audio file not found: {p}")
    try:
        import soundfile as sf
        data, sr = sf.read(str(p), dtype="float32", always_2d=True)
        mono = data.mean(axis=1)
        dur = float(len(mono)) / float(sr) if sr > 0 else 0.0
    except Exception:
        # Fallback to ffmpeg decode for mp3/m4a/ogg if libsndfile cannot decode it
        ff = shutil.which("ffmpeg")
        if not ff:
            raise ValueError(f"could not read audio file {p.name} (install ffmpeg for compressed formats)")
        proc = subprocess.run(
            [ff, "-v", "error", "-i", str(p), "-ac", "1", "-ar", str(target_sr), "-f", "f32le", "-"],
            capture_output=True,
            timeout=60,
        )
        if proc.returncode != 0 or not proc.stdout:
            raise ValueError(f"could not decode audio file {p.name}")
        mono = np.frombuffer(proc.stdout, dtype=np.float32)
        sr = target_sr
        dur = float(len(mono)) / float(sr) if sr > 0 else 0.0

    if sr != target_sr and len(mono) > 0:
        ratio = float(target_sr) / float(sr)
        new_len = max(1, int(round(len(mono) * ratio)))
        x_old = np.linspace(0.0, 1.0, len(mono), endpoint=False)
        x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
        mono = np.interp(x_new, x_old, mono).astype(np.float32)
        sr = target_sr
    return mono, int(sr), float(dur)


def detect_vocal_phrases(path: str | Path, bpm: float = 120.0, beats_per_bar: int = 4,
                         min_phrase_sec: float = 0.45, min_gap_sec: float = 0.55) -> tuple[list[dict[str, Any]], float]:
    """Detect active vocal phrase regions in an audio file using vocal-band RMS energy.

    Pure Python + numpy (always available offline on every OS). Returns (phrases, duration_sec).
    """
    mono, sr, dur = _read_mono_audio(path, target_sr=16000)
    if len(mono) == 0 or dur <= 0.05:
        return [], dur

    # Simple first-order difference high-pass emphasizes vocal formants over sub-bass rumble
    hp = np.empty_like(mono)
    hp[0] = mono[0]
    hp[1:] = mono[1:] - 0.92 * mono[:-1]

    hop = max(1, int(sr * 0.05))  # 50 ms frames
    n_frames = len(hp) // hop
    if n_frames <= 0:
        return [], dur
    trimmed = hp[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-12)

    # Smooth RMS over ~250 ms
    win = min(5, max(1, n_frames))
    kernel = np.ones(win, dtype=np.float32) / float(win)
    smooth = np.convolve(rms, kernel, mode="same")

    peak = float(np.max(smooth))
    if peak < 1e-4:
        return [], dur
    floor = float(np.percentile(smooth, 25))
    thresh = max(peak * 0.12, floor * 2.2, 1e-3)
    active = smooth >= thresh

    frame_dt = float(hop) / float(sr)
    raw_regions: list[list[float]] = []
    in_seg = False
    seg_start = 0.0
    for i, flag in enumerate(active):
        t = i * frame_dt
        if flag and not in_seg:
            in_seg = True
            seg_start = t
        elif not flag and in_seg:
            in_seg = False
            raw_regions.append([seg_start, t])
    if in_seg:
        raw_regions.append([seg_start, dur])

    # Merge tiny gaps and drop micro-clicks
    merged: list[list[float]] = []
    for s0, s1 in raw_regions:
        if merged and (s0 - merged[-1][1]) < min_gap_sec:
            merged[-1][1] = s1
        else:
            merged.append([s0, s1])

    phrases: list[dict[str, Any]] = []
    bpm_f = _bpm_val(bpm)
    bpb = _bpb_val(beats_per_bar)
    for idx, (s0, s1) in enumerate(merged):
        if (s1 - s0) < min_phrase_sec:
            continue
        # Split overly long continuous regions (>10s) on local RMS valleys into line-sized chunks
        span = s1 - s0
        if span > 10.0:
            chunks = max(2, int(round(span / 5.0)))
            step = span / chunks
            for c in range(chunks):
                cs0 = s0 + c * step
                cs1 = min(s1, cs0 + step - 0.1)
                phrases.append({
                    "start_sec": round(cs0, 3),
                    "end_sec": round(cs1, 3),
                    "start_beat": sec_to_beat(cs0, bpm_f),
                    "end_beat": sec_to_beat(cs1, bpm_f),
                    "bar": beat_to_bar(sec_to_beat(cs0, bpm_f), bpb),
                    "text": f"[Vocal phrase {len(phrases) + 1}]",
                })
        else:
            phrases.append({
                "start_sec": round(s0, 3),
                "end_sec": round(s1, 3),
                "start_beat": sec_to_beat(s0, bpm_f),
                "end_beat": sec_to_beat(s1, bpm_f),
                "bar": beat_to_bar(sec_to_beat(s0, bpm_f), bpb),
                "text": f"[Vocal phrase {len(phrases) + 1}]",
            })
    return normalize_lines(phrases, bpm=bpm_f, beats_per_bar=bpb), dur


def align_lyrics_text(path: str | Path, lyrics_text: str, bpm: float = 120.0,
                      beats_per_bar: int = 4) -> dict[str, Any]:
    """Align pasted/edited lyric lines to vocal phrases detected in ``path``."""
    bpm_f = _bpm_val(bpm)
    bpb = _bpb_val(beats_per_bar)
    phrases, dur = detect_vocal_phrases(path, bpm=bpm_f, beats_per_bar=bpb)

    raw_lines: list[tuple[str, str]] = []
    sec_name = ""
    for ln in str(lyrics_text or "").splitlines():
        s = ln.strip()
        if not s:
            continue
        sm = _SECTION_LINE_RE.match(s)
        if sm:
            sec_name = sm.group(1).strip()
            continue
        tm = _TS_LINE_RE.match(s)
        raw_lines.append((tm.group(4).strip() if tm else s, sec_name))

    if not raw_lines:
        return {"lines": [], "source": "aligned", "bpm": bpm_f, "duration_sec": round(dur, 3)}

    aligned: list[dict[str, Any]] = []
    if phrases:
        # Allocate lines proportionally across detected vocal phrase spans
        total_phrase_sec = sum(max(0.2, p["end_sec"] - p["start_sec"]) for p in phrases)
        weights = [max(4, len(txt)) for txt, _ in raw_lines]
        total_w = float(sum(weights))
        cum_spans: list[tuple[float, float, float, float]] = []
        acc = 0.0
        for p in phrases:
            d = max(0.2, p["end_sec"] - p["start_sec"])
            cum_spans.append((acc, acc + d, p["start_sec"], p["end_sec"]))
            acc += d

        def _map_pos(pos_norm: float) -> float:
            target = max(0.0, min(total_phrase_sec, pos_norm * total_phrase_sec))
            for a0, a1, t0, t1 in cum_spans:
                if target <= a1 + 1e-6:
                    frac = (target - a0) / max(1e-6, (a1 - a0))
                    return t0 + frac * (t1 - t0)
            return cum_spans[-1][3]

        w_acc = 0.0
        for (txt, section), w in zip(raw_lines, weights):
            s0 = _map_pos(w_acc / total_w)
            w_acc += w
            s1 = _map_pos(w_acc / total_w)
            if s1 <= s0 + 0.15:
                s1 = min(dur or (s0 + 2.0), s0 + 0.8)
            aligned.append({
                "start_sec": round(s0, 3),
                "end_sec": round(s1, 3),
                "text": txt,
                "section": section,
                "confidence": 0.75,
            })
    else:
        return {
            "lines": parse_lyrics_text(lyrics_text, bpm=bpm_f, beats_per_bar=bpb, duration_sec=dur),
            "source": "aligned",
            "bpm": bpm_f,
            "duration_sec": round(dur, 3),
            "song_times": any(_TS_LINE_RE.match(ln.strip()) for ln in str(lyrics_text or "").splitlines()),
        }

    return {
        "lines": normalize_lines(aligned, bpm=bpm_f, beats_per_bar=bpb),
        "source": "aligned",
        "bpm": bpm_f,
        "duration_sec": round(dur, 3),
    }


# ------------------------------------------------------------------ local ASR backends
def _group_words_to_lines(words: list[dict[str, Any]], bpm: float, beats_per_bar: int,
                          max_gap_sec: float = 0.65, max_words: int = 12) -> list[dict[str, Any]]:
    if not words:
        return []
    lines: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    for w in words:
        if cur:
            gap = w["start_sec"] - cur[-1]["end_sec"]
            ends_punct = cur[-1]["word"].endswith((".", "!", "?", ";"))
            if gap >= max_gap_sec or len(cur) >= max_words or ends_punct:
                lines.append({
                    "start_sec": cur[0]["start_sec"],
                    "end_sec": cur[-1]["end_sec"],
                    "text": " ".join(x["word"] for x in cur),
                    "words": cur,
                    "confidence": 0.9,
                })
                cur = []
        cur.append(w)
    if cur:
        lines.append({
            "start_sec": cur[0]["start_sec"],
            "end_sec": cur[-1]["end_sec"],
            "text": " ".join(x["word"] for x in cur),
            "words": cur,
            "confidence": 0.9,
        })
    return normalize_lines(lines, bpm=bpm, beats_per_bar=beats_per_bar)


def _try_mlx_whisper(audio_path: Path, language: str | None) -> tuple[list[dict[str, Any]], str] | None:
    try:
        import mlx_whisper  # type: ignore
    except Exception:
        return None
    kwargs: dict[str, Any] = {"word_timestamps": True}
    if language and language != "auto":
        kwargs["language"] = language
    res = mlx_whisper.transcribe(str(audio_path), **kwargs)
    return _whisper_segments_to_raw(res), "mlx-whisper"


def _try_faster_whisper(audio_path: Path, language: str | None) -> tuple[list[dict[str, Any]], str] | None:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except Exception:
        return None
    model = WhisperModel("small", device="auto", compute_type="int8")
    lang = None if (not language or language == "auto") else language
    segs, _ = model.transcribe(str(audio_path), language=lang, word_timestamps=True)
    out: list[dict[str, Any]] = []
    for seg in segs:
        words = []
        for w in (getattr(seg, "words", None) or []):
            wt = str(getattr(w, "word", "") or "").strip()
            if wt:
                words.append({"word": wt, "start_sec": float(w.start), "end_sec": float(w.end)})
        txt = str(getattr(seg, "text", "") or "").strip()
        if txt:
            out.append({
                "start_sec": float(seg.start),
                "end_sec": float(seg.end),
                "text": txt,
                "words": words,
                "confidence": 0.92,
            })
    return out, "faster-whisper"


def _try_openai_whisper(audio_path: Path, language: str | None) -> tuple[list[dict[str, Any]], str] | None:
    try:
        import whisper  # type: ignore
    except Exception:
        return None
    model = whisper.load_model("small")
    kwargs: dict[str, Any] = {"word_timestamps": True}
    if language and language != "auto":
        kwargs["language"] = language
    res = model.transcribe(str(audio_path), **kwargs)
    return _whisper_segments_to_raw(res), "whisper"


def _whisper_segments_to_raw(res: Any) -> list[dict[str, Any]]:
    if not isinstance(res, dict):
        return []
    out: list[dict[str, Any]] = []
    for seg in (res.get("segments") or []):
        if not isinstance(seg, dict):
            continue
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        words = []
        for w in (seg.get("words") or []):
            if not isinstance(w, dict):
                continue
            wt = str(w.get("word") or "").strip()
            if wt:
                words.append({
                    "word": wt,
                    "start_sec": float(w.get("start") or seg.get("start") or 0.0),
                    "end_sec": float(w.get("end") or seg.get("end") or 0.0),
                })
        out.append({
            "start_sec": float(seg.get("start") or 0.0),
            "end_sec": float(seg.get("end") or 0.0),
            "text": txt,
            "words": words,
            "confidence": 0.92,
        })
    return out


_APPLE_SPEECH_SWIFT = r"""
import Foundation
import Speech

let args = CommandLine.arguments
guard args.count >= 2 else {
    fputs("{\"error\":\"missing audio path\"}\n", stderr)
    exit(2)
}
let audioURL = URL(fileURLWithPath: args[1])
let localeId = args.count >= 3 && !args[2].isEmpty && args[2] != "auto" ? args[2] : "en-US"
let sema = DispatchSemaphore(value: 0)
var authStatus: SFSpeechRecognizerAuthorizationStatus = .notDetermined
SFSpeechRecognizer.requestAuthorization { st in
    authStatus = st
    sema.signal()
}
_ = sema.wait(timeout: .now() + 8)
guard authStatus == .authorized else {
    print("{\"error\":\"Apple Speech permission not granted\"}")
    exit(3)
}
guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: localeId)), recognizer.isAvailable else {
    print("{\"error\":\"Apple Speech recognizer unavailable\"}")
    exit(4)
}
let req = SFSpeechURLRecognitionRequest(url: audioURL)
req.shouldReportPartialResults = false
if recognizer.supportsOnDeviceRecognition {
    req.requiresOnDeviceRecognition = true
}
var finalWords: [[String: Any]] = []
var finalErr: String? = nil
let done = DispatchSemaphore(value: 0)
recognizer.recognitionTask(with: req) { result, error in
    if let err = error {
        finalErr = err.localizedDescription
        done.signal()
        return
    }
    if let res = result, res.isFinal {
        for seg in res.bestTranscription.segments {
            finalWords.append([
                "word": seg.substring,
                "start_sec": seg.timestamp,
                "end_sec": seg.timestamp + max(0.08, seg.duration),
                "confidence": Double(seg.confidence)
            ])
        }
        done.signal()
    }
}
let waitRes = done.wait(timeout: .now() + 120)
if waitRes == .timedOut {
    print("{\"error\":\"Apple Speech timed out\"}")
    exit(5)
}
if let e = finalErr, finalWords.isEmpty {
    let payload: [String: Any] = ["error": e]
    if let d = try? JSONSerialization.data(withJSONObject: payload), let s = String(data: d, encoding: .utf8) {
        print(s)
    }
    exit(6)
}
let payload: [String: Any] = ["words": finalWords]
if let d = try? JSONSerialization.data(withJSONObject: payload), let s = String(data: d, encoding: .utf8) {
    print(s)
}
"""


def _ensure_apple_speech_helper() -> Path | None:
    if sys.platform != "darwin":
        return None
    swiftc = shutil.which("swiftc")
    if not swiftc:
        return None
    cache_dir = Path("~/.hypnomix/cache").expanduser()
    cache_dir.mkdir(parents=True, exist_ok=True)
    bin_path = cache_dir / "hx-speech-scan-v1"
    if bin_path.is_file() and os.access(bin_path, os.X_OK):
        return bin_path
    src_path = cache_dir / "hx-speech-scan-v1.swift"
    try:
        src_path.write_text(_APPLE_SPEECH_SWIFT, encoding="utf-8")
        proc = subprocess.run(
            [swiftc, "-O", "-o", str(bin_path), str(src_path), "-framework", "Speech", "-framework", "Foundation"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=45,
        )
        if proc.returncode == 0 and bin_path.is_file():
            return bin_path
    except Exception:
        pass
    return None


def _try_apple_speech(audio_path: Path, language: str | None, bpm: float,
                      beats_per_bar: int) -> tuple[list[dict[str, Any]], str] | None:
    helper = _ensure_apple_speech_helper()
    if not helper:
        return None
    try:
        proc = subprocess.run(
            [str(helper), str(audio_path), str(language or "en-US")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=130,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        words = data.get("words") if isinstance(data, dict) else None
        if not isinstance(words, list) or not words:
            return None
        lines = _group_words_to_lines(_normalize_words(words, bpm), bpm=bpm, beats_per_bar=beats_per_bar)
        return lines, "apple-speech"
    except Exception:
        return None


def find_session_vocal_audio(session_dir: str | Path) -> Path | None:
    """Find the most likely vocal audio file inside a HypnoDAW session directory."""
    root = Path(session_dir)
    if not root.is_dir():
        return None
    candidates: list[Path] = []
    search_roots = [root / "interchange", root / "audiofiles", root]
    seen: set[Path] = set()
    for sr in search_roots:
        if not sr.is_dir():
            continue
        for p in sr.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in _AUDIO_EXTS:
                continue
            rp = p.resolve()
            if rp in seen:
                continue
            seen.add(rp)
            candidates.append(p)
            if len(candidates) >= 200:
                break
        if candidates:
            break
    if not candidates:
        return None
    vocal = [p for p in candidates if _VOCAL_NAME_RE.search(p.stem)]
    pool = vocal if vocal else candidates
    pool.sort(key=lambda p: p.stat().st_size, reverse=True)
    return pool[0]


def scan_lyrics_from_audio(path: str | Path, bpm: float = 120.0, beats_per_bar: int = 4,
                           language: str = "en", lyrics_text: str | None = None,
                           allow_asr: bool = True) -> dict[str, Any]:
    """Scan an audio file for timestamped lyrics.

    - If ``lyrics_text`` is provided, aligns those lyric lines to detected vocal phrases.
    - Otherwise tries local ASR backends (mlx-whisper -> faster-whisper -> whisper -> macOS Apple Speech)
      and falls back cleanly to vocal-phrase detection so the user always gets editable bar-synced slots.
    """
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"audio file not found: {p}")
    bpm_f = _bpm_val(bpm)
    bpb = _bpb_val(beats_per_bar)

    if lyrics_text and str(lyrics_text).strip():
        return align_lyrics_text(p, str(lyrics_text), bpm=bpm_f, beats_per_bar=bpb)

    if allow_asr:
        for fn in (_try_mlx_whisper, _try_faster_whisper, _try_openai_whisper):
            try:
                res = fn(p, language)
            except Exception:
                res = None
            if res and res[0]:
                lines = normalize_lines(res[0], bpm=bpm_f, beats_per_bar=bpb)
                if lines:
                    return {
                        "lines": lines,
                        "source": res[1],
                        "language": language or "en",
                        "bpm": bpm_f,
                        "beats_per_bar": bpb,
                        "audio_file": p.name,
                        "note": f"Scanned {len(lines)} lyric line{'s' if len(lines) != 1 else ''} using {res[1]}.",
                    }
        try:
            apple_res = _try_apple_speech(p, language, bpm_f, bpb)
        except Exception:
            apple_res = None
        if apple_res and apple_res[0]:
            return {
                "lines": apple_res[0],
                "source": apple_res[1],
                "language": language or "en",
                "bpm": bpm_f,
                "beats_per_bar": bpb,
                "audio_file": p.name,
                "note": f"Scanned {len(apple_res[0])} lyric line{'s' if len(apple_res[0]) != 1 else ''} using Apple Speech.",
            }

    phrases, dur = detect_vocal_phrases(p, bpm=bpm_f, beats_per_bar=bpb)
    note = (
        f"Detected {len(phrases)} vocal phrase{'s' if len(phrases) != 1 else ''} ({fmt_timestamp(dur)}). "
        "Paste your lyrics and click Align, or edit any line directly. "
        "(Install faster-whisper or mlx-whisper for automatic word-by-word transcription.)"
    )
    return {
        "lines": phrases,
        "source": "vocal-phrases",
        "language": language or "en",
        "bpm": bpm_f,
        "beats_per_bar": bpb,
        "audio_file": p.name,
        "duration_sec": round(dur, 3),
        "note": note,
    }


# ------------------------------------------------------------------ search / lyric reference lookup
def _tokens(text: str) -> list[str]:
    return [t for t in _WORD_CLEAN_RE.sub(" ", str(text or "").lower()).split() if t]


def find_lyrics(lines: list[dict[str, Any]], query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Find lyric lines/words matching ``query`` so users & the AI Assistant can reference fixes by lyric."""
    q_clean = " ".join(_tokens(query))
    if not q_clean:
        return []
    q_toks = q_clean.split()
    scored: list[tuple[float, dict[str, Any]]] = []

    for idx, line in enumerate(lines or []):
        txt = str(line.get("text") or "")
        l_clean = " ".join(_tokens(txt))
        if not l_clean:
            continue
        score = 0.0
        if q_clean in l_clean:
            score = 1.0 + (len(q_clean) / max(1.0, len(l_clean))) * 0.2
        else:
            l_toks = set(l_clean.split())
            overlap = sum(1 for t in q_toks if t in l_toks)
            if overlap > 0:
                score = overlap / float(len(q_toks))
        if score < 0.45:
            continue

        # Refine to exact matched word span if word timestamps exist
        start_sec = float(line.get("start_sec") or 0.0)
        end_sec = float(line.get("end_sec") or start_sec)
        start_beat = float(line.get("start_beat") or 0.0)
        end_beat = float(line.get("end_beat") or start_beat)
        words = line.get("words") or []
        if words and q_toks:
            w_toks = ["".join(_tokens(w.get("word") or "")) for w in words]
            for wi in range(len(w_toks)):
                if w_toks[wi : wi + len(q_toks)] == q_toks:
                    start_sec = float(words[wi]["start_sec"])
                    end_sec = float(words[wi + len(q_toks) - 1]["end_sec"])
                    start_beat = float(words[wi]["start_beat"])
                    end_beat = float(words[wi + len(q_toks) - 1]["end_beat"])
                    score += 0.25
                    break

        bar = int(line.get("bar") or 1)
        scored.append((score, {
            "id": line.get("id") or f"line-{idx + 1}",
            "line_index": idx,
            "bar": bar,
            "start_sec": round(start_sec, 3),
            "end_sec": round(end_sec, 3),
            "start_beat": round(start_beat, 3),
            "end_beat": round(end_beat, 3),
            "timestamp": f"{fmt_timestamp(start_sec)}–{fmt_timestamp(end_sec)}",
            "section": line.get("section") or "",
            "text": txt,
            "score": round(score, 3),
            "summary": f"Bar {bar} ({fmt_timestamp(start_sec)}–{fmt_timestamp(end_sec)}): \"{txt}\"",
        }))

    scored.sort(key=lambda item: (-item[0], item[1]["start_sec"]))
    return [item[1] for item in scored[: max(1, int(limit))]]


# ------------------------------------------------------------------ formatting & .txt export
def format_lyrics_txt(lines: list[dict[str, Any]], include_timestamps: bool = False,
                      title: str = "") -> str:
    """Format lyric lines into a clean plain-text or timestamped .txt document."""
    out: list[str] = []
    if title and str(title).strip():
        out.append(str(title).strip())
        out.append("")
    last_section = ""
    for ln in (lines or []):
        txt = str(ln.get("text") or "").strip()
        if not txt:
            continue
        sec = str(ln.get("section") or "").strip()
        if sec and sec != last_section:
            if out and out[-1] != "":
                out.append("")
            out.append(f"[{sec}]")
            last_section = sec
        if include_timestamps:
            ts = fmt_timestamp(float(ln.get("start_sec") or 0.0))
            bar = int(ln.get("bar") or 1)
            out.append(f"[{ts} | Bar {bar}] {txt}")
        else:
            out.append(txt)
    return "\n".join(out).rstrip() + ("\n" if out else "")


def _safe_txt_filename(name: str) -> str:
    base = re.sub(r"[^\w\s.\-]+", "_", str(name or "Untitled").strip()).strip(" .") or "Untitled"
    if not base.lower().endswith(".txt"):
        base += ".txt"
    return base


def export_lyrics_txt(folder: str | Path, filename: str, *,
                      lines: list[dict[str, Any]] | None = None,
                      raw_text: str | None = None,
                      include_timestamps: bool = False,
                      title: str = "") -> dict[str, Any]:
    """Write lyrics cleanly and atomically to a UTF-8 ``.txt`` file."""
    dest_dir = Path(str(folder or "~/Music/HypnoMix Exports")).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _safe_txt_filename(filename)
    dest = dest_dir / safe_name

    if raw_text is not None:
        content = str(raw_text).replace("\r\n", "\n")
        if content and not content.endswith("\n"):
            content += "\n"
    else:
        content = format_lyrics_txt(lines or [], include_timestamps=include_timestamps, title=title)

    fd, tmp_name = tempfile.mkstemp(prefix=".hx-lyrics-", suffix=".txt.tmp", dir=str(dest_dir))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_path, dest)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return {
        "ok": True,
        "path": str(dest),
        "filename": dest.name,
        "bytes": len(content.encode("utf-8")),
        "line_count": sum(1 for ln in content.splitlines() if ln.strip()),
        "text": content,
    }


# ------------------------------------------------------------------ session persistence
def state_path(session_dir: str | Path) -> Path:
    return Path(session_dir) / "hypnomix" / "lyrics.json"


def save(session_dir: str | Path, lines: list[dict[str, Any]], *,
         bpm: float = 120.0, beats_per_bar: int = 4, source: str = "manual",
         language: str = "en", audio_file: str = "") -> dict[str, Any]:
    """Persist the session's lyrics atomically at ``<session_dir>/hypnomix/lyrics.json``."""
    from hypnomix.core.atomic import write_json
    bpm_f = _bpm_val(bpm)
    bpb = _bpb_val(beats_per_bar)
    data = {
        "version": STATE_VERSION,
        "source": str(source or "manual"),
        "language": str(language or "en"),
        "bpm": bpm_f,
        "beats_per_bar": bpb,
        "audio_file": str(audio_file or ""),
        "updated_at": int(time.time()),
        "lines": normalize_lines(lines, bpm=bpm_f, beats_per_bar=bpb),
    }
    p = state_path(session_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_json(p, data)
    return data


def load(session_dir: str | Path) -> dict[str, Any]:
    """Load the session's saved lyrics, or an empty structure if none exist yet."""
    from hypnomix.core.atomic import load_json
    empty = {
        "version": STATE_VERSION,
        "source": "none",
        "language": "en",
        "bpm": 120.0,
        "beats_per_bar": 4,
        "audio_file": "",
        "updated_at": 0,
        "lines": [],
    }
    p = state_path(session_dir)
    if not p.exists():
        return empty
    data = load_json(p, None, warn=False)
    if not isinstance(data, dict):
        return empty
    try:
        version = int(data.get("version") or 0)
    except (TypeError, ValueError, OverflowError):
        version = 0
    if version > STATE_VERSION:
        raise ValueError("these lyrics were saved by a newer HypnoMix; update HypnoMix to open them")
    bpm_f = _bpm_val(data.get("bpm"))
    bpb = _bpb_val(data.get("beats_per_bar"))
    return {
        "version": STATE_VERSION,
        "source": str(data.get("source") or "manual"),
        "language": str(data.get("language") or "en"),
        "bpm": bpm_f,
        "beats_per_bar": bpb,
        "audio_file": str(data.get("audio_file") or ""),
        "updated_at": int(data.get("updated_at") or 0),
        "lines": normalize_lines(data.get("lines") or [], bpm=bpm_f, beats_per_bar=bpb),
    }


# ------------------------------------------------------------------ HTTP routes (mounted by server.py)
def _route_get(body: dict[str, Any]) -> dict[str, Any]:
    return load(body["session"])


def _route_save(body: dict[str, Any]) -> dict[str, Any]:
    bpm = _bpm_val(body.get("bpm"))
    bpb = _bpb_val(body.get("beats_per_bar"))
    lines = body.get("lines")
    if lines is None and isinstance(body.get("text"), str):
        lines = parse_lyrics_text(body["text"], bpm=bpm, beats_per_bar=bpb)
    return save(
        body["session"],
        lines or [],
        bpm=bpm,
        beats_per_bar=bpb,
        source=str(body.get("source") or "manual"),
        language=str(body.get("language") or "en"),
        audio_file=str(body.get("audio_file") or ""),
    )


def lines_in_song(res: dict[str, Any], at_s: Any, bpm: float = 120.0, beats_per_bar: int = 4) -> list[dict[str, Any]]:
    """The lines of a scan at their place in the song. A scan counts from the start of the audio it heard; the clip that
    plays this audio starts at `at_s` seconds. Times the person typed themselves are already times of the song."""
    at = max(0.0, _real(at_s, "at_s", 0.0))
    lines = res.get("lines") or []
    if at <= 0.0 or res.get("song_times"):
        return lines
    moved = []
    for ln in lines:
        words = [{"word": w["word"], "start_sec": w["start_sec"] + at, "end_sec": w["end_sec"] + at} for w in ln.get("words") or []]
        moved.append({**{k: v for k, v in ln.items() if k not in ("start_beat", "end_beat", "bar")},
                      "start_sec": ln["start_sec"] + at, "end_sec": ln["end_sec"] + at, "words": words})
    return normalize_lines(moved, bpm=bpm, beats_per_bar=beats_per_bar)


def _route_scan(body: dict[str, Any]) -> dict[str, Any]:
    path = body.get("path")
    sess = body.get("session")
    if not path and sess:
        found = find_session_vocal_audio(sess)
        if not found:
            raise ValueError("no audio file found in this session to scan for lyrics")
        path = str(found)
    if not path:
        raise ValueError("choose a vocal audio clip or open a session with audio to scan lyrics")
    bpm = _bpm_val(body.get("bpm"))
    bpb = _bpb_val(body.get("beats_per_bar"))
    res = scan_lyrics_from_audio(
        path,
        bpm=bpm,
        beats_per_bar=bpb,
        language=str(body.get("language") or "en"),
        lyrics_text=body.get("lyrics_text"),
        allow_asr=bool(body.get("allow_asr", True)),
    )
    res["lines"] = lines_in_song(res, body.get("at_s"), bpm, bpb)
    if sess and Path(str(sess)).is_dir() and body.get("save", True):
        saved = save(
            sess,
            res["lines"],
            bpm=bpm,
            beats_per_bar=bpb,
            source=res.get("source") or "scan",
            language=res.get("language") or "en",
            audio_file=res.get("audio_file") or Path(str(path)).name,
        )
        res["saved"] = True
        res["lines"] = saved["lines"]
    return res


def _route_align(body: dict[str, Any]) -> dict[str, Any]:
    text = str(body.get("text") or "")
    bpm = _bpm_val(body.get("bpm"))
    bpb = _bpb_val(body.get("beats_per_bar"))
    path = body.get("path")
    sess = body.get("session")
    if not path and sess:
        found = find_session_vocal_audio(sess)
        if found:
            path = str(found)
    if path and Path(str(path)).is_file():
        res = align_lyrics_text(path, text, bpm=bpm, beats_per_bar=bpb)
        res["lines"] = lines_in_song(res, body.get("at_s"), bpm, bpb)
    else:
        res = {
            "lines": parse_lyrics_text(text, bpm=bpm, beats_per_bar=bpb, duration_sec=body.get("duration_sec")),
            "source": "manual",
            "bpm": bpm,
        }
    if sess and Path(str(sess)).is_dir() and body.get("save", True):
        saved = save(sess, res["lines"], bpm=bpm, beats_per_bar=bpb, source=res.get("source") or "aligned")
        res["lines"] = saved["lines"]
        res["saved"] = True
    return res


def _route_find(body: dict[str, Any]) -> dict[str, Any]:
    query = str(body.get("query") or "").strip()
    lines = body.get("lines")
    if lines is None and body.get("session"):
        lines = load(body["session"]).get("lines") or []
    matches = find_lyrics(lines or [], query, limit=int(body.get("limit") or 8))
    return {"query": query, "matches": matches, "count": len(matches)}


def _route_export(body: dict[str, Any]) -> dict[str, Any]:
    folder = str(body.get("folder") or "~/Music/HypnoMix Exports").strip()
    name = str(body.get("name") or "Untitled_lyrics.txt").strip()
    include_ts = bool(body.get("include_timestamps", False))
    title = str(body.get("title") or "").strip()
    raw_text = body.get("text") if isinstance(body.get("text"), str) else None
    lines = body.get("lines")
    if raw_text is None and lines is None and body.get("session"):
        lines = load(body["session"]).get("lines") or []
    # Optional: also persist edited text/lines back to the session before exporting
    if body.get("save") and body.get("session") and Path(str(body["session"])).is_dir():
        bpm = _bpm_val(body.get("bpm"))
        bpb = _bpb_val(body.get("beats_per_bar"))
        save_lines = lines if isinstance(lines, list) else parse_lyrics_text(raw_text or "", bpm=bpm, beats_per_bar=bpb)
        save(body["session"], save_lines, bpm=bpm, beats_per_bar=bpb, source="manual")
    return export_lyrics_txt(
        folder,
        name,
        lines=lines,
        raw_text=raw_text,
        include_timestamps=include_ts,
        title=title,
    )


def get_routes() -> dict[tuple[str, str], Any]:
    """{(method, path): handler(body dict) -> dict} for server.py to mount."""
    return {
        ("POST", "/api/daw/lyrics/get"): _route_get,
        ("POST", "/api/daw/lyrics/save"): _route_save,
        ("POST", "/api/daw/lyrics/scan"): _route_scan,
        ("POST", "/api/daw/lyrics/align"): _route_align,
        ("POST", "/api/daw/lyrics/find"): _route_find,
        ("POST", "/api/daw/lyrics/export"): _route_export,
    }
