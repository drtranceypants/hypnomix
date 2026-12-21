#!/usr/bin/env python3
"""How close does an imported song sound to the original? (`hypnomix importcheck`)

Imports a Live set into a scratch HypnoMix Studio session (hypnomix als2ardour), renders it offline with a
private, silent copy of the Studio engine (its own port and its own home folder; a Studio you have open is never
touched), and compares what comes out with what Live itself made:

    hypnomix importcheck SET.als [--ref MIX.wav] [--session DIR] [--out DIR] [--stems-ref DIR] [--sr N]

  --ref        Live's own export of the set (a WAV). Without it, the folder
               ~/Desktop/HypnoMix/<song>/ is searched for "<set name>.wav".
  --session    use an already imported session folder instead of importing again
  --out        where the renders and the report go (default: hypnomix-out/importcheck/<set>)
  --stems-ref  a folder of per-track renders of the SAME set (from `hypnomix render` or `hypnomix plugrender`,
               one WAV per track, named after the track) for a track-by-track table
  --no-mix     only the track-by-track part
  --tap        dry (clips only: compare with `hypnomix render`), pre_fader, or post_fader (default; compare with
               `hypnomix plugrender`)

What it measures, whole mix: integrated loudness (LUFS) difference, level difference per third-octave band,
the time offset between the two (found on the waveform in up to five loud stretches; the median is shown with how
far the stretches disagree, and the import is lined up by it before the rest is measured; it is reported, not in
the score), and how closely the short-term
loudness follows over time (correlation and mean difference of 3-second loudness). The ONE number the
ratchet watches is `score` (lower is better, 0 is the same sound):

    score = |LUFS diff| + mean |band diff| over 100 Hz-6.4 kHz + 10 * (1 - loudness correlation)

Plug-ins that cannot be reproduced (a mastering plug-in on Main, say) make the whole mix differ no matter how
good the import is, so a second line is given with the loudness difference removed (`score_matched`: the same
score after the two are set to equal loudness), which isolates balance, timing and tone from the overall level.

The track-by-track table compares each track's post-fader bounce with the reference per-track file: level
difference (RMS), correlation of their loudness over time, offset, so the track that differs stands out.
"""
import argparse
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np

BANDS = [100 * 2 ** (i / 3) for i in range(0, 20)]          # third-octave centres, 100 Hz .. ~10 kHz
BAND_HZ = (100.0, 6400.0)          # what is scored: above this the music is below -60 dB and not heard


# ---------------------------------------------------------------- measuring (no engine needed)

def load(path, sr=None):
    """(samples shape (n, 2) float64, rate); resampled when `sr` is given and differs."""
    import soundfile as sf
    y, r = sf.read(str(path), dtype="float64", always_2d=True)
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    y = y[:, :2]
    if sr and r != sr:
        from scipy.signal import resample_poly
        g = math.gcd(int(sr), int(r))
        y = resample_poly(y, int(sr) // g, int(r) // g, axis=0)
        r = sr
    return y, r


def lufs(y, sr):
    from hypnomix.core import dsp
    v = dsp.lufs(y, sr)
    return float(v) if math.isfinite(float(v)) and v > -70.0 else None


def band_levels(y, sr):
    """Long-term level (dB) of each third-octave band of the mono sum (Welch power spectrum)."""
    from scipy.signal import welch
    m = y.mean(axis=1)
    f, p = welch(m, sr, nperseg=8192)
    out = []
    for c in BANDS:
        lo, hi = c / 2 ** (1 / 6), c * 2 ** (1 / 6)
        sel = (f >= lo) & (f < hi)
        out.append(10 * math.log10(max(float(p[sel].sum()), 1e-30)))
    return out


def envelope(y, sr, hop_s=0.05):
    """RMS (dB) in `hop_s` steps of the mono sum."""
    m = y.mean(axis=1)
    h = max(1, int(sr * hop_s))
    n = len(m) // h
    if n == 0:
        return np.zeros(0)
    e = np.sqrt((m[:n * h].reshape(n, h) ** 2).mean(axis=1) + 1e-14)
    return 20 * np.log10(e + 1e-9)


def _lag(a, b, sr, seg, d, q=2):
    """Samples by which b trails a, from one segment of a, searched d samples either side (decimated by q)."""
    from scipy.signal import fftconvolve
    ra = a[seg]
    lo = max(0, seg.start - d)
    tb = b[lo:min(len(b), seg.stop + d)]
    ra_d = ra[:len(ra) // q * q].reshape(-1, q).mean(axis=1)
    tb_d = tb[:len(tb) // q * q].reshape(-1, q).mean(axis=1)
    if len(tb_d) <= len(ra_d):
        return None
    c = fftconvolve(tb_d, ra_d[::-1], mode="valid")
    cs = np.concatenate([[0.0], np.cumsum(tb_d ** 2)])
    local = cs[len(ra_d):len(ra_d) + len(c)] - cs[:len(c)]            # energy of each candidate stretch: normalise by it
    c = c / np.sqrt(np.maximum(local, 1e-18))
    lag = int(np.argmax(c)) * q + lo - seg.start
    best, best_v = lag, -1e30                       # settle it at full rate, a few samples either side
    for L in range(lag - 2 * q, lag + 2 * q + 1):
        i0 = seg.start + L
        if i0 < 0 or i0 + len(ra) > len(b):
            continue
        tw = b[i0:i0 + len(ra)]
        v = float((ra * tw).sum()) / (float(np.sqrt((tw ** 2).sum())) + 1e-12)
        if v > best_v:
            best, best_v = L, v
    return best


def offset_detail(ref, test, sr, max_s=0.25, segments=5, seg_s=6.0):
    """How late `test` is against `ref`, in ms (positive: test is later): the median over up to `segments` of
    the loudest separate stretches of the reference, each searched +-`max_s` (a import is never a quarter of a
    second out; a wider search locks onto repeats in the music). Returns (median ms, spread ms): the spread is how far
    the stretches disagree (their median absolute deviation), so a caller can tell a true delay from noise. Exact to
    about a millisecond when the stretches agree."""
    a, b = ref.mean(axis=1), test.mean(axis=1)
    n = min(len(a), len(b))
    d = int(max_s * sr)
    w = int(seg_s * sr)
    if n < w + 2 * d:
        return 0.0, 0.0, 0.0
    h = w
    starts = list(range(d, n - w - d + 1, h))
    if not starts:
        return 0.0, 0.0
    pw = np.array([float((a[i:i + w] ** 2).sum()) for i in starts])
    order = np.argsort(pw)[::-1][:segments]
    lags = []
    for k in order:
        if pw[k] < 1e-9:
            continue
        lag = _lag(a, b, sr, slice(starts[k], starts[k] + w), d)
        if lag is not None:
            lags.append(lag)
    if not lags:
        return 0.0, 0.0
    med = float(np.median(lags))
    return 1000.0 * med / sr, 1000.0 * float(np.median(np.abs(np.array(lags) - med))) / sr


def offset_ms(ref, test, sr, **kw):
    return offset_detail(ref, test, sr, **kw)[0]




def shift(y, ms, sr):
    """`y` moved earlier by `ms` (so a test that is late lines up with the reference)."""
    k = int(round(ms * sr / 1000.0))
    if k > 0:
        return y[k:]
    if k < 0:
        return np.concatenate([np.zeros((-k, y.shape[1])), y])
    return y


def short_term(y, sr, win_s=3.0, hop_s=1.0):
    """3-second loudness (LUFS-like, K-weighting left out: relative use only) every second."""
    from hypnomix.core import dsp
    n = int(win_s * sr)
    h = int(hop_s * sr)
    out = []
    for i in range(0, max(1, len(y) - n + 1), h):
        v = dsp.lufs(y[i:i + n], sr)
        out.append(float(v) if math.isfinite(float(v)) else -70.0)
    return np.array(out)


def compare(ref, test, sr, *, align=True):
    """All the whole-mix figures for `test` against `ref` (both (n, 2) arrays at `sr`)."""
    off, spread = offset_detail(ref, test, sr) if align else (0.0, 0.0)
    t = shift(test, off, sr) if align else test
    n = min(len(ref), len(t))
    ref, t = ref[:n], t[:n]
    lr, lt = lufs(ref, sr), lufs(t, sr)
    d_lufs = (lt - lr) if (lr is not None and lt is not None) else None
    br, bt = band_levels(ref, sr), band_levels(t, sr)
    # compare band SHAPE with overall level removed as well as raw
    raw = [x - y for x, y in zip(bt, br)]
    mean_raw = float(np.mean(raw))
    shape = [x - mean_raw for x in raw]
    sel = [i for i, c in enumerate(BANDS) if BAND_HZ[0] <= c <= BAND_HZ[1]]
    sr_, st_ = short_term(ref, sr), short_term(t, sr)
    m = min(len(sr_), len(st_))
    sr_, st_ = sr_[:m], st_[:m]
    ok = (sr_ > -60) & (st_ > -60)
    if ok.sum() > 3 and sr_[ok].std() > 1e-6 and st_[ok].std() > 1e-6:
        corr = float(np.corrcoef(sr_[ok], st_[ok])[0, 1])
        st_diff = float(np.mean(np.abs(st_[ok] - sr_[ok])))
        st_diff_matched = float(np.mean(np.abs((st_[ok] - st_[ok].mean()) - (sr_[ok] - sr_[ok].mean()))))
    else:
        corr, st_diff, st_diff_matched = 0.0, 0.0, 0.0
    band_abs = float(np.mean([abs(raw[i]) for i in sel]))
    band_abs_matched = float(np.mean([abs(shape[i]) for i in sel]))
    pen_off = 0.0              # the delay is reported (and the two lined up first), not scored: see the docstring
    score = (abs(d_lufs) if d_lufs is not None else 10.0) + band_abs + 10 * (1 - corr) + pen_off
    score_matched = band_abs_matched + 10 * (1 - corr) + pen_off
    return dict(ref_lufs=r1(lr), test_lufs=r1(lt), lufs_diff=r1(d_lufs), offset_ms=r1(off), offset_spread_ms=r1(spread),
                loudness_corr=round(corr, 4), short_term_mean_abs_db=r2(st_diff),
                short_term_mean_abs_db_matched=r2(st_diff_matched),
                band_diff_db={f"{BANDS[i]:.0f}": r1(raw[i]) for i in range(len(BANDS))},
                band_mean_abs_db=r2(band_abs), band_mean_abs_db_matched=r2(band_abs_matched),
                score=r2(score), score_matched=r2(score_matched),
                seconds=round(n / sr, 1))


def r1(v):
    return None if v is None else round(float(v), 1)


def r2(v):
    return None if v is None else round(float(v), 2)


def compare_track(ref, test, sr):
    """One track's figures: level (RMS dB) difference, loudness correlation over time, offset (ms)."""
    off = offset_ms(ref, test, sr)
    t = shift(test, off, sr)
    n = min(len(ref), len(t))
    ref, t = ref[:n], t[:n]

    def rms(y):
        return 20 * math.log10(max(float(np.sqrt((y ** 2).mean())), 1e-9))
    er, et = envelope(ref, sr, 0.5), envelope(t, sr, 0.5)
    m = min(len(er), len(et))
    er, et = er[:m], et[:m]
    ok = (er > -70) & (et > -70)
    corr = float(np.corrcoef(er[ok], et[ok])[0, 1]) if ok.sum() > 3 and er[ok].std() > 1e-6 and et[ok].std() > 1e-6 else 0.0
    mono_r, mono_t = ref.mean(axis=1), t.mean(axis=1)
    denom = float(np.sqrt((mono_r ** 2).sum() * (mono_t ** 2).sum()))
    wave = float((mono_r * mono_t).sum() / denom) if denom > 1e-12 else 0.0
    silent_r, silent_t = rms(ref) < -80, rms(t) < -80
    return dict(rms_diff_db=r1(rms(t) - rms(ref)), loudness_corr=round(corr, 3), waveform_corr=round(wave, 3),
                offset_ms=r1(off), ref_rms_db=r1(rms(ref)), test_rms_db=r1(rms(t)), silent_ref=silent_r,
                silent_test=silent_t)


# ---------------------------------------------------------------- the private engine

ENGINE_PORT = 47931
READY_LIMIT_SEC = 300.0      # a busy computer can take minutes to open a big session; give up only after this


def find_engine():
    from hypnomix.app import daw
    env = os.environ.get("HYPNOMIX_ENGINE")
    e = Path(env).expanduser() if env else daw.find_engine()
    if e is None:
        raise SystemExit("importcheck needs the HypnoMix Studio engine (the Studio add-on); none was found")
    return e


class Engine:
    """A private, silent (dummy audio backend) engine on a loopback port, with its own HOME folder. Stops when
    this program ends (--parent-pid) or at `close()`."""

    def __init__(self, session, home, port=None, snapshot=None):
        port = port or int(os.environ.get("HYPNOMIX_IMPORTCHECK_PORT", ENGINE_PORT))
        self.session, self.port = Path(session), port
        env = dict(os.environ, HOME=str(home))
        Path(home).mkdir(parents=True, exist_ok=True)
        self.p = subprocess.Popen([str(find_engine()), "--port", str(port), "--no-websockets", "-b", "None (Dummy)",
                                   "--parent-pid", str(os.getpid()), str(self.session), snapshot or self.session.name],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf-8", errors="replace")
        # Read the engine's output on a side thread for its whole life: the wait below can then give up on an engine
        # that is running but silent (a plain `for line in stdout` waited forever), and a chatty engine never fills
        # the pipe and stalls once READY has been read.
        heard, seen = queue.Queue(), {}
        self._listening = True
        self._reader = threading.Thread(target=self._drain, args=(heard,), daemon=True)
        self._reader.start()

        def _said_ready_or_error():
            while True:
                try:
                    line = heard.get_nowait()
                except queue.Empty:
                    return False
                if line is None:
                    return False
                for word in ("READY", "ERROR"):
                    if word in line:
                        seen[word] = line
                        return True

        from hypnomix.app import daw
        ok, why = daw.wait_engine_ready(self.p, _said_ready_or_error, limit=READY_LIMIT_SEC,
                                        say=lambda note: print("importcheck: " + note, file=sys.stderr, flush=True))
        if not ok:
            t_end = time.monotonic() + 2.0          # an engine that printed ERROR and quit: still give its last words
            while "ERROR" not in seen and time.monotonic() < t_end and _said_ready_or_error() is False:
                time.sleep(0.05)
        self._listening = False                  # from here on the side thread only empties the pipe
        if "ERROR" in seen:
            self.close()
            raise SystemExit("the engine could not open the session: " + seen["ERROR"].strip())
        if not ok:
            self.close()
            raise SystemExit("the engine did not start: " + why)
        m = re.search(r"rate=(\d+)", seen["READY"])
        self.rate = int(m.group(1)) if m else 44100
        try:
            self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                    "clientInfo": {"name": "importcheck", "version": "1"}})
        except BaseException:
            self.close()                            # never leave the engine, its reader or its pipe behind
            raise

    def _drain(self, heard):
        try:
            for line in self.p.stdout:
                if self._listening:
                    heard.put(line)
        except (OSError, ValueError):               # the pipe was closed under us: the engine is gone
            pass
        finally:
            heard.put(None)

    def rpc(self, method, params=None):
        b = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            b["params"] = params
        rq = urllib.request.Request(f"http://127.0.0.1:{self.port}/mcp", json.dumps(b).encode(),
                                    {"Content-Type": "application/json"})
        from hypnomix.core import loopback
        msg = json.loads(loopback.urlopen(rq, timeout=900).read())
        if msg.get("error"):
            raise RuntimeError(str(msg["error"].get("message") or msg["error"]))
        return msg.get("result")

    def tool(self, name, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args}) or {}
        if r.get("isError"):
            raise RuntimeError(json.dumps(r.get("content"))[:300])
        return r.get("structuredContent") or {}

    def wait(self, job):
        t0 = time.time()
        while time.time() - t0 < 1800:
            st = self.tool("export_status", job_id=job)
            if st.get("state") in ("done", "failed"):
                if st.get("state") == "failed":
                    raise RuntimeError(f"export failed: {st.get('error')}")
                return st
            time.sleep(0.5)
        raise RuntimeError("export took too long")

    def mix(self, path, end_samples=None, start_samples=0):
        a = dict(path=str(path), bit_depth=32)
        if end_samples:
            a.update(start_samples=int(start_samples), end_samples=int(end_samples))
        r = self.tool("session_export_mix", **a)
        return self.wait(r["jobId"]) if r.get("state") != "done" else r

    def tracks(self):
        return self.tool("tracks_list").get("tracks", [])

    def stems(self, ids, folder, tap="post_fader", end_samples=None, start_samples=0):
        a = dict(tracks=ids, folder=str(folder), tap=tap, bit_depth=32)
        if end_samples:
            a.update(start_samples=int(start_samples), end_samples=int(end_samples))
        r = self.tool("stems_export", **a)
        return self.wait(r["jobId"]) if r.get("jobId") and r.get("state") != "done" else r

    def close(self):
        """Stops the engine and its output reader. Safe to call again."""
        try:
            self.p.terminate()
            self.p.wait(30)
        except (OSError, subprocess.TimeoutExpired):
            try:
                self.p.kill()
                self.p.wait(timeout=5)              # reap it, so it does not stay a zombie
            except (OSError, subprocess.TimeoutExpired):
                pass
        reader = getattr(self, "_reader", None)
        if reader is not None:
            reader.join(5)                      # the engine is gone, so its output ends and the side thread stops
        if self.p.stdout is not None and (reader is None or not reader.is_alive()):
            try:
                self.p.stdout.close()
            except OSError:
                pass


# ---------------------------------------------------------------- the command

BYPASS = {"third-party": ("audiounit", "vst3", "vst", "lxvst", "luaproc"),
          "all-plugins": ("audiounit", "vst3", "vst", "lxvst", "luaproc", "lv2", "ladspa")}
PLUG_TYPES = BYPASS["all-plugins"]


def bypass_snapshot(session, spec, name="importcheck-bypass", sets=()):
    """Write <session>/<name>.ardour: a copy of the session with some plug-ins switched off. `spec` is a list of
    "third-party" (AU/VST), "all-plugins" (HypnoMix's too), "name:TEXT" (plug-ins whose name has TEXT) and
    "route:TEXT" (every plug-in on routes whose name has TEXT). Returns the snapshot name."""
    session = Path(session)
    spec = [spec] if isinstance(spec, str) else list(spec)
    text = (session / (session.name + ".ardour")).read_text(encoding="utf-8")
    types, names, routes = set(), [], []
    for x in spec:
        if x in BYPASS:
            types.update(BYPASS[x])
        elif x.startswith("name:"):
            names.append(x[5:].lower())
        elif x.startswith("route:"):
            routes.append(x[6:].lower())
        else:
            raise SystemExit(f"--bypass: unknown '{x}' (third-party, all-plugins, name:TEXT, route:TEXT)")

    def fix_route(m):
        chunk = m.group(0)
        rn = re.match(r'<Route [^>]*?name="([^"]*)"', chunk)
        on_route = bool(rn) and any(t in rn.group(1).lower() for t in routes)

        def one(pm):
            tag = pm.group(0)
            ty = re.search(r' type="([^"]*)"', tag)
            nm = re.search(r' name="([^"]*)"', tag)
            if not ty or ty.group(1) not in PLUG_TYPES:
                return tag
            if ty.group(1) in types or on_route or (nm and any(t in nm.group(1).lower() for t in names)):
                return tag.replace('active="1"', 'active="0"', 1)
            return tag
        return re.sub(r"<Processor [^>]*>", one, chunk)
    text = re.sub(r"<Route .*?</Route>", fix_route, text, flags=re.S)
    for route_t, plug_t, sym, val in sets:
        def setter(m, route_t=route_t, plug_t=plug_t, sym=sym, val=val):
            chunk = m.group(0)
            rn = re.match(r'<Route [^>]*?name="([^"]*)"', chunk)
            if not rn or route_t.lower() not in rn.group(1).lower():
                return chunk

            def proc(pm):
                c = pm.group(0)
                nm = re.match(r'<Processor [^>]*? name="([^"]*)"', c)
                if not nm or plug_t.lower() not in nm.group(1).lower():
                    return c
                c = re.sub(r'(<Port symbol="%s" value=")[^"]*(")' % re.escape(sym), r"\g<1>%s\g<2>" % val, c)
                return re.sub(r'(<Controllable [^>]*?value=")[^"]*("[^>]*symbol="%s")' % re.escape(sym), r"\g<1>%s\g<2>" % val, c)
            return re.sub(r"<Processor .*?</Processor>", proc, chunk, flags=re.S)
        text = re.sub(r"<Route .*?</Route>", setter, text, flags=re.S)
    (session / (name + ".ardour")).write_text(text, encoding="utf-8")
    return name


def parse_set(x):
    left, val = x.rsplit("=", 1)
    route, plug, sym = left.split(":")
    return route, plug, sym, val


def find_ref(als):
    """Live's export of this set: ~/Desktop/HypnoMix/<song>/<set name>.wav, when it is there."""
    root = Path.home() / "Desktop" / "HypnoMix"
    stem = Path(als).stem
    if root.is_dir():
        for p in root.glob(f"*/{stem}.wav"):
            return p
    return None


def norm_name(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def match_stems(tracks, ref_dir):
    """{route id: reference file}: the reference file named like the track (any words in front of the track's
    name, such as Live's export prefix, are ignored; the track's own number stays part of its name)."""
    files = {norm_name(p.stem): p for p in Path(ref_dir).glob("*.wav")}
    out = {}
    for t in tracks:
        key = norm_name(t["name"])
        if key in files:
            out[t["id"]] = files[key]
            continue
        cand = [k for k in files if k.endswith(" " + key)]
        if len(cand) == 1:
            out[t["id"]] = files[cand[0]]
    return out


def run(als, *, ref=None, session=None, out=None, stems_ref=None, mix=True, sr=None, tap="post_fader", window=None, tracks=None, bypass=None, sets=()):
    from hypnomix.core.paths import out_at
    als = Path(als).expanduser().resolve()
    out = out_at(out, "importcheck", als.stem)
    out = Path(out)
    if session is None:
        session = out / "session"
        if not session.exists():
            from hypnomix.project import als2ardour
            als2ardour.main([str(als), str(session)] + (["--sr", str(sr)] if sr else []))
    session = Path(session)
    ref = Path(ref).expanduser() if ref else find_ref(als)
    report = dict(set=als.name, session=str(session), reference=str(ref) if ref else None)
    eng = Engine(session, out / "engine-home", snapshot=bypass_snapshot(session, bypass or [], sets=sets) if (bypass or sets) else None)
    try:
        rate = eng.rate
        refy = None
        w0, w1 = (int(window[0] * rate), int(window[1] * rate)) if window else (0, None)
        if mix and ref:
            refy, _ = load(ref, rate)
            refy = refy[w0:w1]
        if mix:
            wav = out / "mix.wav"
            eng.mix(wav, end_samples=(w1 or (w0 + len(refy))) if refy is not None else None, start_samples=w0)
            test, _ = load(wav, rate)
            report["mix_render"] = str(wav)
            report["mix"] = compare(refy, test, rate) if refy is not None else dict(
                test_lufs=r1(lufs(test, rate)), note="no reference WAV: pass --ref")
        if stems_ref:
            tr = [t for t in eng.tracks() if t["type"] in ("audio_track", "midi_track", "bus")
                  and t["name"] != "Master" and (not tracks or any(x.lower() in t["name"].lower() for x in tracks))]
            mp = match_stems(tr, stems_ref)
            folder = out / "stems"
            folder.mkdir(exist_ok=True)
            eng.stems(list(mp), folder, tap=tap, end_samples=w1, start_samples=w0)
            rows = []
            by_id = {t["id"]: t for t in tr}
            for rid, rf in mp.items():
                got = next(iter(folder.glob(f"{by_id[rid]['name']}*.wav")), None)
                if got is None:
                    continue
                a, _ = load(rf, rate)
                a = a[w0:w1]
                b, _ = load(got, rate)
                row = compare_track(a, b, rate)
                row["track"] = by_id[rid]["name"]
                rows.append(row)
            rows.sort(key=lambda r: -abs(r["rms_diff_db"] or 0))
            report["tracks"] = rows
            report["tracks_unmatched"] = [t["name"] for t in tr if t["id"] not in mp]
    finally:
        eng.close()
    (out / "importcheck.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def show(rep):
    print(f"importcheck: {rep['set']}  (reference: {rep.get('reference') or 'none'})")
    m = rep.get("mix")
    if m and "score" in m:
        print(f"  loudness   Live {m['ref_lufs']} LUFS   import {m['test_lufs']} LUFS   diff {m['lufs_diff']:+} LU")
        print(f"  offset     {m['offset_ms']:+} ms (stretches disagree by {m['offset_spread_ms']} ms{'' if m['offset_spread_ms'] <= 10 else ': not trusted'})     loudness-over-time correlation {m['loudness_corr']}   "
              f"mean |3 s loudness diff| {m['short_term_mean_abs_db']} dB ({m['short_term_mean_abs_db_matched']} when level-matched)")
        print("  bands (dB, import - Live):  " + "  ".join(f"{k}:{v:+}" for k, v in m["band_diff_db"].items()))
        print(f"  mean |band diff| 100 Hz-6.4 kHz: {m['band_mean_abs_db']} dB   ({m['band_mean_abs_db_matched']} level-matched)")
        print(f"  SCORE {m['score']}   (level-matched {m['score_matched']})   lower is better")
    elif m:
        print(f"  import renders at {m['test_lufs']} LUFS; {m['note']}")
    for r in (rep.get("tracks") or [])[:25]:
        print(f"  track {r['track'][:34]:34} level {r['rms_diff_db']:+6} dB  loudness corr {r['loudness_corr']:5}  "
              f"wave corr {r['waveform_corr']:6}  offset {r['offset_ms']:+7} ms")
    if rep.get("tracks_unmatched"):
        print(f"  no reference for: {', '.join(rep['tracks_unmatched'][:12])}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix importcheck", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("als")
    ap.add_argument("--ref")
    ap.add_argument("--session")
    ap.add_argument("--out")
    ap.add_argument("--stems-ref")
    ap.add_argument("--no-mix", action="store_true")
    ap.add_argument("--tap", default="post_fader", choices=["dry", "pre_fader", "post_fader"],
                    help="where in each track the bounce is taken: dry (clips only, to compare with `hypnomix render`), "
                         "pre_fader (after plug-ins) or post_fader (default; compare with `hypnomix plugrender`)")
    ap.add_argument("--sr", type=int)
    ap.add_argument("--window", nargs=2, type=float, metavar=("START", "END"),
                    help="only these seconds of the song (much faster; the ratchet uses a loud minute)")
    ap.add_argument("--bypass", nargs="+", metavar="WHAT", help="render with plug-ins switched off in a copy of the "
                    "session: third-party (AU/VST), all-plugins, name:TEXT, route:TEXT")
    ap.add_argument("--set", nargs="+", metavar="ROUTE:PLUGIN:SYMBOL=VALUE", default=[],
                    help="try a plug-in setting in a copy of the session, e.g. Master:Reverb:mix=10")
    ap.add_argument("--tracks", nargs="+", help="only tracks whose name contains one of these")
    a = ap.parse_args(argv)
    show(run(a.als, ref=a.ref, session=a.session, out=a.out, stems_ref=a.stems_ref, mix=not a.no_mix, sr=a.sr, tap=a.tap, window=a.window, tracks=a.tracks, bypass=a.bypass, sets=[parse_set(x) for x in a.set]))


if __name__ == "__main__":
    main()
