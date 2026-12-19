"""AI Arranger, cloud engine: Google Lyria 4 through the Gemini API, with the person's own API key.

Runs the same two jobs as the ACE-Step engine (hypnomix.app.ai_arranger dispatches here when params["engine"] ==
"lyria-4"): add_part and redo_section. Raw REST over urllib, no SDK.

API shapes used (Google's Interactions API, Api-Revision 2026-05-20):
    POST <base>/v1beta/interactions   {"model", "input": [text, audio] | text, "previous_interaction_id"?,
                                       "response_format": {"type": "audio", "mime_type": "audio/wav"}, "background": true}
                                      -> {"id", "status", "steps"?}; poll GET <base>/v1beta/interactions/<id> until
                                      status "completed" (or "failed" with errors[].code/.message)
    audio bytes                       steps[] type "model_output" -> content[] type "audio" -> data (base64)
    Files API (large input)           POST <base>/upload/v1beta/files (resumable: start, then upload+finalize) -> file.uri

Each call returns one stereo track, costs $0.10 and is never retried automatically. The key lives in
<home>/ai/lyria-key (mode 0600) and is sent only in the x-goog-api-key header: it is never logged or returned.
"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

from hypnomix.app import ai_arranger as A
from hypnomix.core import atomic, paths

MODEL = "lyria-4"
PRICE_USD = 0.10
MAX_S = 300.0
MIN_S = 3.0
POLL_S = 3.0
TASK_TIMEOUT_S = 1200.0
INLINE_MAX_BYTES = 15_000_000
API_REVISION = "2026-05-20"
SR = A.SR


def _validate_google_url(url: str, *, allow_loopback_base: str | None = None) -> str:
    parsed = urllib.parse.urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    scheme = (parsed.scheme or "").lower()
    if scheme == "https" and host == "generativelanguage.googleapis.com":
        return str(url).strip()
    if allow_loopback_base:
        base_p = urllib.parse.urlparse(allow_loopback_base)
        base_host = (base_p.hostname or "").lower()
        if base_host in ("127.0.0.1", "localhost", "::1") and scheme == base_p.scheme.lower() and parsed.netloc == base_p.netloc:
            return str(url).strip()
    raise LyriaError(f"Refused untrusted Lyria API URL: {url!r}")


def _base() -> str:
    raw = os.environ.get("HYPNOMIX_LYRIA_BASE", "https://generativelanguage.googleapis.com").strip().rstrip("/")
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or "").lower()
    scheme = (parsed.scheme or "").lower()
    if host in ("127.0.0.1", "localhost", "::1") and scheme in ("http", "https"):
        return raw
    return _validate_google_url(raw)


# ---------------------------------------------------------------- key store

def _key_file() -> Path:
    return Path(paths.HOME) / "ai" / "lyria-key"


def get_key():
    try:
        k = _key_file().read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return k or None


def set_key(k) -> dict:
    k = str(k or "").strip()
    if len(k) < 20 or any(c.isspace() for c in k):
        raise ValueError("That doesn't look like a Gemini API key.")
    f = _key_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as h:
        h.write(k)
    os.chmod(str(tmp), 0o600)
    os.replace(str(tmp), str(f))
    return key_status()


def clear_key() -> dict:
    try:
        _key_file().unlink()
    except FileNotFoundError:
        pass
    return key_status()


def key_status() -> dict:
    k = get_key()
    return {"set": bool(k), "hint": ("…" + k[-4:]) if k else None}


# ---------------------------------------------------------------- HTTP

class LyriaError(RuntimeError):
    pass


MAX_JSON_BYTES = 4_000_000
MAX_AUDIO_BYTES = 100_000_000  # a 64 MB WAV arrives base64-encoded inside JSON (about 4/3 bigger)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: it would re-send the API key to wherever Google (or anyone) points us."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise LyriaError("Google answered with a redirect, so HypnoMix stopped instead of sending your key elsewhere.")


_OPENER = urllib.request.build_opener(_NoRedirect)


def _read_capped(r, limit: int) -> bytes:
    raw = r.read(limit + 1)
    if len(raw) > limit:
        raise LyriaError("Google's answer was far bigger than expected, so HypnoMix stopped reading it.")
    return raw


BLOCK_CODES = ("recitation", "safety", "blocklist", "content_blocked")


def _friendly(status, code, message) -> str:
    code = str(code or "").lower()
    msg = str(message or "")
    low = msg.lower()
    if code == "prohibited_content":
        return ("Lyria 4 only accepts instrumental audio, and it heard vocals. Untick the vocal tracks (or make an "
                "instrumental with Tools → AI Stem Separation) and try again.")
    if code in BLOCK_CODES:
        return "Google declined this request (%s). Try a different description." % code
    if "billing" in low:
        return "Lyria 4 needs a Gemini API key with billing turned on (it has no free tier)."
    if status in (401, 403) or "api_key_invalid" in code or "api_key_invalid" in low or "api key not valid" in low:
        return "Google did not accept your Gemini API key. Check it in the AI Arranger."
    if status == 429 or "resource_exhausted" in code:
        return "Google's rate limit was reached. Wait a minute and try again."
    return "Google could not make this part%s. Try again." % ((" (" + code + ")") if code else "")


class _Session:
    def __init__(self, key):
        self.key = key
        self.billed = 0

    def _req(self, method, url, body=None, headers=None, raw=None, timeout=60, limit=MAX_JSON_BYTES):
        base = _base()
        url = _validate_google_url(url, allow_loopback_base=base)
        h = {"x-goog-api-key": self.key, "Api-Revision": API_REVISION}
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with _OPENER.open(req, timeout=timeout) as r:
                return _read_capped(r, limit), r.headers
        except urllib.error.HTTPError as e:
            code, message = "", ""
            try:
                err = json.loads(e.read(65536).decode("utf-8", "replace")).get("error") or {}
                code = err.get("code") or err.get("status") or ""
                message = err.get("message") or ""
                if isinstance(code, int):
                    code = str(err.get("status") or "")
            except (ValueError, AttributeError):
                pass
            raise LyriaError(_friendly(e.code, code, message)) from None
        except (urllib.error.URLError, OSError):
            raise LyriaError("Could not reach Google. Check your internet connection.") from None

    def _json(self, *a, **kw):
        raw, _ = self._req(*a, **kw)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise LyriaError("Google sent an answer HypnoMix could not read. Try again.") from None

    def upload(self, wav: bytes) -> str:
        base = _base()
        _, h = self._req("POST", base + "/upload/v1beta/files", body={"file": {"display_name": "hypnomix-context.wav"}},
                         headers={"X-Goog-Upload-Protocol": "resumable", "X-Goog-Upload-Command": "start",
                                  "X-Goog-Upload-Header-Content-Length": str(len(wav)),
                                  "X-Goog-Upload-Header-Content-Type": "audio/wav"})
        url = h.get("x-goog-upload-url")
        if not url:
            raise LyriaError("Google did not accept the audio upload. Try again.")
        url = _validate_google_url(url, allow_loopback_base=base)
        out = self._json("POST", url, raw=wav, timeout=300,
                         headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize",
                                  "Content-Type": "audio/wav"})
        uri = (out.get("file") or {}).get("uri")
        if not uri:
            raise LyriaError("Google did not accept the audio upload. Try again.")
        return uri

    def audio_block(self, wav: bytes) -> dict:
        """The context audio as an input part. Built once per job: every variant sends the same audio, so a large file
        is uploaded to the Files API only once."""
        if getattr(self, "_block", None) is None:
            if len(wav) <= INLINE_MAX_BYTES:
                self._block = {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(wav).decode()}
            else:
                self._block = {"type": "audio", "mime_type": "audio/wav", "uri": self.upload(wav)}
        return self._block

    def interact(self, body, job_id, ai):
        """One request. Returns (interaction id, audio bytes) or (None, None) when cancelled."""
        body = dict(body, model=MODEL, background=True, response_format={"type": "audio", "mime_type": "audio/wav"})
        base = _base()
        out = self._json("POST", base + "/v1beta/interactions", body=body, limit=MAX_AUDIO_BYTES)
        iid = out.get("id")
        t0 = time.time()
        while True:
            status = out.get("status")
            if out.get("steps") and status in (None, "completed"):
                break
            if status == "completed":
                break
            if status in ("failed", "cancelled", "incomplete"):
                e = (out.get("errors") or [{}])[0]
                raise LyriaError(_friendly(None, e.get("code"), e.get("message")))
            if not iid:
                raise LyriaError("Google sent an answer HypnoMix could not read. Try again.")
            if ai.cancelled(job_id):
                return None, None
            if time.time() - t0 > TASK_TIMEOUT_S:
                raise LyriaError("Google took too long. Try a shorter region.")
            time.sleep(POLL_S)
            if ai.cancelled(job_id):
                return None, None
            out = self._json("GET", base + "/v1beta/interactions/" + str(iid), limit=MAX_AUDIO_BYTES)
        self.billed += 1
        return iid, _extract_audio(out)


def _extract_audio(out) -> bytes:
    for step in out.get("steps") or []:
        if step.get("type") != "model_output":
            continue
        for c in step.get("content") or []:
            if c.get("type") == "audio" and c.get("data"):
                return base64.b64decode(c["data"])
    raise LyriaError("Lyria 4 did not return any audio. Try again.")


def _decode(raw: bytes) -> np.ndarray:
    y, sr = A._sf().read(io.BytesIO(raw), dtype="float32", always_2d=True)
    return A._resample(A._stereo(y), sr, SR)


def _wav16(y: np.ndarray) -> bytes:
    b = io.BytesIO()
    A._sf().write(b, np.clip(y, -1.0, 1.0), SR, format="WAV", subtype="PCM_16")
    return b.getvalue()


# ---------------------------------------------------------------- alignment

def _shift(y: np.ndarray, lag: int) -> np.ndarray:
    """Move y earlier by `lag` samples (later when negative), keeping its length."""
    if lag == 0:
        return y
    n = y.shape[0]
    out = np.zeros_like(y)
    if lag > 0:
        out[:max(0, n - lag)] = y[lag:]
    else:
        out[-lag:] = y[:max(0, n + lag)]
    return out


def _xcorr_lag(a, b, max_lag):
    """Lag (samples) at which b best matches a: b[t] ~ a[t - lag]; positive when b is late."""
    from scipy.signal import fftconvolve
    n = min(a.shape[0], b.shape[0])
    a, b = a[:n], b[:n]
    cc = fftconvolve(b, a[::-1], mode="full")      # index n-1 is lag 0
    m = min(max_lag, n - 1)
    seg = cc[n - 1 - m:n + m]
    return int(np.argmax(seg)) - m


def _align(ref, y, sr, max_lag_s=1.0):
    """Shift y so it lines up with ref. Both (frames, channels) or mono. Returns (shifted y, lag in samples)."""
    from scipy.signal import resample_poly
    a, b = A._mono(ref), A._mono(y)
    n = min(a.shape[0], b.shape[0])
    if n < 64:
        return y, 0
    lo = 8000
    g = int(np.gcd(int(sr), lo))
    a8, b8 = resample_poly(a[:n], lo // g, int(sr) // g), resample_poly(b[:n], lo // g, int(sr) // g)
    coarse = _xcorr_lag(a8, b8, int(max_lag_s * lo)) * int(round(sr / lo))
    # refine at full rate on up to 20 s from the middle
    seg = min(n - abs(coarse) - 1, int(20 * sr))
    if seg > 256:
        s0 = max(0, (n - seg) // 2)
        ra = a[s0:s0 + seg]
        rb = b[max(0, s0 + coarse):max(0, s0 + coarse) + seg]
        k = min(ra.shape[0], rb.shape[0])
        if k > 256:
            coarse += _xcorr_lag(ra[:k], rb[:k], int(sr / lo) * 2)
    return _shift(y, coarse), coarse


# ---------------------------------------------------------------- helpers

def _mss(t) -> str:
    t = max(0, int(round(t)))
    return "%d:%02d" % (t // 60, t % 60)


def _key_or_fail() -> str:
    k = get_key()
    if not k:
        raise RuntimeError("Add your Gemini API key first (AI Arranger → Engine → Google Lyria 4).")
    return k


def _billed_note(billed) -> str:
    if not billed:
        return ""
    return " (%d request%s %s billed, about $%.2f.)" % (billed, "" if billed == 1 else "s",
                                                         "was" if billed == 1 else "were", billed * PRICE_USD)


def _check_len(length_s):
    if length_s < MIN_S or length_s > MAX_S:
        A._fail("Lyria 4 can work on 3 seconds to 5 minutes at a time. Set a loop range inside that.")


def _run(sess, fn):
    try:
        return fn()
    except LyriaError as e:
        raise RuntimeError(str(e) + _billed_note(sess.billed)) from None


def _cancelled_result(dropped=None):
    return {"cancelled": True, "variants": [], "dropped": dropped or [], "retries": 0}


def _extras(sess, t_begin):
    return {"engine": "lyria-4", "model": MODEL, "requests": sess.billed,
            "cost_usd": round(sess.billed * PRICE_USD, 2), "seconds": round(time.time() - t_begin, 1)}


# ---------------------------------------------------------------- runners

def add_part(job, progress):
    p = dict(job.get("params") or {})
    part = p.get("part")
    if part not in A.PART_CLASSES:
        A._fail("Pick one of the instruments: %s." % ", ".join(A.PART_LABELS[c] for c in A.PART_CLASSES))
    count = A._check_count(p)
    start_s, end_s = A._check_region(p)
    if not p.get("sources"):
        A._fail("Tick at least one track for the model to hear.")
    length_s = end_s - start_s
    _check_len(length_s)
    key = _key_or_fail()
    job_id = job.get("id", "job")
    ai = A._models()
    t_begin = time.time()
    work = A._work_folder(job_id)
    n_out = int(round(length_s * SR))
    sess = _Session(key)

    progress(0.02, "Preparing the tracks the model will hear")
    ctx_path = A.build_context(p["sources"], start_s, end_s, work / "context.wav")
    context = A._read(ctx_path)
    if ai.cancelled(job_id):
        return _cancelled_result()
    wav = _wav16(context)

    label = A.PART_LABELS[part]
    low = label.lower()
    tail = " Keep the tempo (%d BPM)" % int(round(float(p["bpm"]))) if p.get("bpm") else " Keep the tempo"
    if p.get("key"):
        tail += ", the key (%s)" % p["key"]
    text1 = ("Add a %s part to this instrumental: %s.%s and every existing instrument exactly as they are; only add "
             "the %s." % (low, str(p.get("caption") or "").strip().rstrip("."), tail, low))
    if part in ("vocals", "backing_vocals"):
        words = str(p.get("lyrics") or "").strip()
        text1 += (" Sing these lyrics: " + words) if words else " Sing without words."
    text2 = "Isolate the %s: return only the %s stem, with every other instrument removed." % (low, low)

    kept, dropped = [], []
    exempt = part in A.NOISE_EXEMPT

    def work_all():
        for i in range(count):
            progress(0.05 + 0.8 * i / count, "Asking Lyria 4 for variant %d of %d" % (i + 1, count))
            iid, raw = sess.interact({"input": [{"type": "text", "text": text1}, sess.audio_block(wav)]}, job_id, ai)
            if iid is None:
                return False
            iid2, raw2 = sess.interact({"previous_interaction_id": iid, "input": text2}, job_id, ai)
            if iid2 is None:
                return False
            full = _decode(raw)
            stem = _decode(raw2)
            _, lag = _align(context, full, SR)
            y = A._fit(_shift(stem, lag), n_out)
            ns = A.noise_score(y, SR)
            cs = A.copy_score(y, context, SR)
            if not exempt and ns >= A.NOISE_LIMIT:
                dropped.append({"reason": "noise", "score": round(ns, 3)})
            elif cs > A.COPY_LIMIT:
                dropped.append({"reason": "copy", "score": round(cs, 3)})
            else:
                kept.append((y, ns, cs))
        return True

    ok = _run(sess, work_all)
    if not ok:
        shutil.rmtree(work, ignore_errors=True)
        r = _cancelled_result(dropped)
        r.update(_extras(sess, t_begin))
        return r
    if not kept:
        why = ", ".join("%s %.2f" % (d["reason"], d["score"]) for d in dropped) or "none came back"
        raise RuntimeError("The model's variants did not pass the quality checks (%s). Try again or change the "
                           "description.%s" % (why, _billed_note(sess.billed)))

    progress(0.9, "Saving the variants")
    folder = A._out_folder(p, job_id)
    variants = []
    for i, (y, ns, cs) in enumerate(kept, 1):
        name = "%s (Lyria %d)" % (label, i)
        f = A._write24(A._unique(folder, name), y)
        variants.append({"path": str(f), "name": name, "color": A.PART_COLORS[part], "position_s": start_s,
                         "noise": round(ns, 3), "copy": round(cs, 3)})
    shutil.rmtree(work, ignore_errors=True)
    progress(1.0, "Done")
    return dict({"variants": variants, "dropped": dropped, "retries": 0}, **_extras(sess, t_begin))


def redo_section(job, progress):
    p = dict(job.get("params") or {})
    count = A._check_count(p)
    start_s, end_s = A._check_region(p)
    src = p.get("source")
    if not isinstance(src, dict) or not src.get("path"):
        A._fail("Pick the track to redo.")
    length_s = end_s - start_s
    _check_len(length_s)
    key = _key_or_fail()
    job_id = job.get("id", "job")
    ai = A._models()
    t_begin = time.time()
    work = A._work_folder(job_id)
    n_out = int(round(length_s * SR))
    sess = _Session(key)

    margin = max(0.0, min(A.REDO_CONTEXT_S, (MAX_S - length_s) / 2.0))
    ctx_start = max(0.0, start_s - margin)
    clip_end = float(src.get("position_s", 0.0)) + float(src.get("length_s", 0.0))
    ctx_end = max(end_s, min(end_s + margin, clip_end))
    progress(0.02, "Preparing the track")
    ctx_path = A.build_context([dict(src, muted=False)], ctx_start, ctx_end, work / "source.wav", normalize=False)
    if ai.cancelled(job_id):
        return _cancelled_result()
    context = A._read(ctx_path)
    wav = _wav16(context)
    a, b = _mss(start_s - ctx_start), _mss(end_s - ctx_start)
    text = ("Between %s and %s, play a new version of this part: %s. Keep everything before %s and after %s identical, "
            "with the same tempo and key." % (a, b, str(p.get("caption") or "").strip().rstrip("."), a, b))
    off = int(round((start_s - ctx_start) * SR))
    outs = []

    def work_all():
        for i in range(count):
            progress(0.05 + 0.85 * i / count, "Asking Lyria 4 for variant %d of %d" % (i + 1, count))
            iid, raw = sess.interact({"input": [{"type": "text", "text": text}, sess.audio_block(wav)]}, job_id, ai)
            if iid is None:
                return False
            full = _decode(raw)
            full, _ = _align(context, full, SR)
            outs.append(A._fit(full[off:], n_out))
        return True

    if not _run(sess, work_all):
        shutil.rmtree(work, ignore_errors=True)
        r = _cancelled_result()
        r.update(_extras(sess, t_begin))
        return r

    progress(0.92, "Saving the variants")
    folder = A._out_folder(p, job_id)
    track = str(p.get("track_name") or "Track")
    variants = []
    for i, y in enumerate(outs, 1):
        name = "%s (Lyria redo %d)" % (track, i)
        f = A._write24(A._unique(folder, name), y)
        variants.append({"path": str(f), "name": name, "color": src.get("color") or "#56b986", "position_s": start_s,
                         "noise": round(A.noise_score(y, SR), 3), "copy": None})
    shutil.rmtree(work, ignore_errors=True)
    progress(1.0, "Done")
    return dict({"variants": variants, "dropped": [], "retries": 0}, **_extras(sess, t_begin))
