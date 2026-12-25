"""Causal real-time tempo follower core: audio block in, tempo and beat phase out.

No lookahead, no devices, no audio I/O: feed blocks from an engine callback or a file in tests.

  f = CausalFollower(sr=44100, feel="tight")   # or feel="relaxed"
  state = f.process(block)                     # -> dict(time_s, bpm, phase, confidence, locked, frozen, beat, onset)
  f.freeze(True)                               # hold tempo steady until unfrozen
  rep = follow_file("song.wav", feel="tight")  # run over a file and return beats + tempo_curve + stats

How it works (strictly causal):
  1. Each incoming block feeds a ring buffer producing a ~100 Hz causal 3-band log-spectral flux stream
     (low < 115 Hz, mid 115–3000 Hz, high >= 3000 Hz) normalized by a leaky running peak.
  2. An exponentially decayed causal autocorrelation comb over the last 4.5 s estimates the current beat period
     in [min_bpm, max_bpm], with gentle octave inertia toward the locked period so it resists sudden half/double jumps.
  3. A phase-locked oscillator advances beat phase [0, 1) every hop, nudges phase toward 0 on strong onsets,
     emits beat events on wrap when locked, goes quiet during stops/silences (> 1.8 s without hits), and
     re-locks phase on the first strong transient when playing resumes.

What the Studio engine and a Max for Live device will need to wrap this core:
  - HypnoMix Studio engine (C++ / JUCE or Rust audio thread): run the 100 Hz flux + 512-sample FFT on a lock-free
    ring buffer off the audio callback (or every 10 ms hop in a worker thread), publish `(bpm, phase, locked)`
    atomically to the transport clock, expose `tight`/`relaxed` feel + `Freeze` toggle + `Record tempo map` capture.
  - Max for Live device: tap the track's audio stream in a `gen~` / `pfft~` or `node.script` / external wrapper
    running the same 100 Hz causal comb + PLL, drive `live_set tempo` (smoothed, clamped, never stepping faster than
    Live's transport comfortably tracks) and expose Tight / Relaxed, Freeze, and Tap re-sync buttons in the 169 px bar.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import soundfile as sf

FEEL_PRESETS = {
    "tight": dict(comb_tau=2.0, bpm_alpha=0.28, phase_pull=0.45, max_step_pct=0.06),
    "relaxed": dict(comb_tau=3.8, bpm_alpha=0.09, phase_pull=0.22, max_step_pct=0.025),
}


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


class CausalFollower:
    """Strictly causal block-by-block tempo and phase follower."""

    def __init__(
        self,
        sr: int = 44100,
        min_bpm: float = 60.0,
        max_bpm: float = 185.0,
        feel: str = "tight",
        block_size: int = 512,
    ) -> None:
        if sr <= 0:
            raise ValueError("sr must be positive")
        if min_bpm <= 0 or max_bpm <= min_bpm:
            raise ValueError("max_bpm must be greater than min_bpm > 0")
        if feel not in FEEL_PRESETS:
            raise ValueError(f"feel must be one of {tuple(FEEL_PRESETS)} (got {feel!r})")
        self.sr = int(sr)
        self.min_bpm = float(min_bpm)
        self.max_bpm = float(max_bpm)
        self.feel = str(feel)
        self._cfg = dict(FEEL_PRESETS[self.feel])
        self.block_size = int(block_size)

        # Internal causal analysis at ~100 Hz (10 ms hop)
        self.hop = max(64, int(round(self.sr / 100.0)))
        self.fps = self.sr / self.hop
        self.n_fft = 1 << int(math.ceil(math.log2(max(512, int(self.sr * 0.046)))))
        self._win = np.hanning(self.n_fft).astype(np.float32)
        freqs = np.fft.rfftfreq(self.n_fft, 1.0 / self.sr)
        self._m_low = (freqs >= 30.0) & (freqs < 115.0)
        self._m_mid = (freqs >= 115.0) & (freqs < 3000.0)
        self._m_high = (freqs >= 3000.0) & (freqs <= min(11000.0, self.sr * 0.48))

        # Period grid (in internal ~100 Hz frames)
        p_lo = max(12, int(round(self.fps * 60.0 / self.max_bpm)))
        p_hi = int(round(self.fps * 60.0 / self.min_bpm))
        self._P = np.arange(p_lo, p_hi + 1, dtype=int)
        self._comb_len = int(round(5.0 * self.fps))
        self._comb_exp = np.exp(-np.arange(self._comb_len, dtype=np.float32)[::-1] / (self._cfg["comb_tau"] * self.fps))
        self._wb_cache: dict[int, np.ndarray] = {}

        self.reset()

    def set_feel(self, feel: str) -> None:
        if feel not in FEEL_PRESETS:
            raise ValueError(f"feel must be one of {tuple(FEEL_PRESETS)} (got {feel!r})")
        self.feel = str(feel)
        self._cfg = dict(FEEL_PRESETS[self.feel])
        self._comb_exp = np.exp(-np.arange(self._comb_len, dtype=np.float32)[::-1] / (self._cfg["comb_tau"] * self.fps))
        self._wb_cache.clear()

    def freeze(self, on: bool = True) -> None:
        """Freeze (hold) the current tempo while continuing to advance phase cleanly."""
        self.frozen = bool(on)

    def reset(self) -> None:
        self._pcm_buf = np.zeros(self.n_fft, dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)
        self._prev_spec = np.zeros(self.n_fft // 2 + 1, dtype=np.float32)
        self._flux_ring = np.zeros(self._comb_len, dtype=np.float32)
        self._low_ring = np.zeros(self._comb_len, dtype=np.float32)
        self._flux_peak = 0.5
        self._low_peak = 0.5
        self._rms_peak = 1e-3
        self._frame_idx = 0
        self._hop_counter = 0

        self.sample_pos = 0
        self.time_s = 0.0
        self.bpm = math.sqrt(self.min_bpm * self.max_bpm)
        self.raw_bpm = self.bpm
        self.phase = 0.0
        self._next_beat_t = -1e9
        self.confidence = 0.0
        self.locked = False
        self.frozen = False
        self._last_hit_s = -1e9
        self._last_beat_s = -1e9
        self._was_silent = True
        self._prev_flux = 0.0
        self._prev2_flux = 0.0
        self._onset_count = 0

        self.beats: list[float] = []
        self.onsets: list[float] = []
        self.tempo_curve: list[tuple[float, float]] = []
        self._locked_frames = 0
        self._total_frames = 0

    def _estimate_tempo(self) -> tuple[float, float, float]:
        """Causal unbiased weighted autocorrelation over the filled flux + low rings -> (est_bpm, conf, target_phase)."""
        m = min(self._frame_idx, self._comb_len)
        if m < int(1.2 * self.fps):
            return self.bpm, 0.0, self.phase
        w = self._comb_exp[-m:]
        # Combine full-band flux with low-end (kick/bass) flux so 8th-note hats don't trigger 2x locks
        raw_x = self._flux_ring[-m:] + 0.35 * self._low_ring[-m:]
        xw = (raw_x - raw_x.mean()) * w
        energy = float(np.dot(xw, xw))
        if energy < 1e-5:
            return self.bpm, 0.0, self.phase
        n_fft = 1 << int(math.ceil(math.log2(2 * m)))
        F = np.fft.rfft(xw, n_fft)
        ac = np.fft.irfft(F.real * F.real + F.imag * F.imag, n_fft)
        max_lag = min(m - 1, 4 * int(self._P[-1]))
        wb = self._wb_cache.get(m)
        if wb is None:
            W = np.fft.rfft(w, n_fft)
            wb_full = np.fft.irfft(W.real * W.real + W.imag * W.imag, n_fft)
            wb = np.maximum(wb_full[: max_lag + 1] / (wb_full[0] + 1e-9), 0.22)
            if m == self._comb_len:
                self._wb_cache[m] = wb
        ac = ac[: max_lag + 1] / (ac[0] + 1e-9) / wb
        P = self._P
        sc = np.zeros(len(P), dtype=np.float64)
        wsum = np.zeros(len(P), dtype=np.float64)
        for mult, wt in ((1, 0.42), (2, 0.34), (3, 0.14), (4, 0.10)):
            idx = mult * P
            valid = idx <= max_lag
            sc[valid] += wt * ac[idx[valid]]
            wsum[valid] += wt
        sc = sc / np.maximum(wsum, 0.4)
        bpms = 60.0 * self.fps / P
        prior = -0.11 * (np.log2(bpms / 106.0) ** 2)
        # Engage octave inertia only after at least 2.5 s of evidence so early partial-window lags can't lock at 2x
        if self.locked and m >= int(2.5 * self.fps):
            inertia = -0.24 * np.minimum(1.5, (np.log2(bpms / self.bpm) / 0.28) ** 2)
        else:
            inertia = 0.0
        total = sc + prior + inertia
        best_i = int(np.argmax(total))
        raw_pk = float(sc[best_i])
        p_best = float(P[best_i])
        if 0 < best_i < len(P) - 1:
            y0, y1, y2 = float(total[best_i - 1]), float(total[best_i]), float(total[best_i + 1])
            denom = (y0 - 2.0 * y1 + y2)
            if abs(denom) > 1e-9:
                p_best += _clamp(0.5 * (y0 - y2) / denom, -0.5, 0.5)
        est_bpm = _clamp(60.0 * self.fps / p_best, self.min_bpm, self.max_bpm)
        med = float(np.median(sc))
        conf = _clamp((raw_pk - max(0.0, med)) / 0.38, 0.0, 1.0)
        # Causal beat phase at current time (using last ~3.5 beats of flux+low, compensating STFT half-window delay)
        p_use = self.fps * 60.0 / (self.bpm if self.locked else est_bpm)
        span = min(m, int(round(3.5 * p_use)))
        ages = np.arange(span - 1, -1, -1, dtype=np.float64)   # frames ago (0 = now)
        # Compensate ~0.5 * n_fft causal window group delay so emitted beats sit near 0 ms lag
        delay_fr = 0.5 * self.n_fft / self.hop
        ph_w = np.exp(-ages / (1.8 * p_use)) * np.maximum(0.0, raw_x[-span:])
        z = np.sum(ph_w * np.exp(2j * math.pi * (ages + delay_fr) / p_use))
        target_phase = (math.atan2(z.imag, z.real) / (2.0 * math.pi)) % 1.0 if abs(z) > 1e-6 else self.phase
        return est_bpm, conf, target_phase

    def _step_hop(self, chunk: np.ndarray) -> tuple[bool, bool]:
        """Advance one ~10 ms causal hop. Returns (beat_emitted, onset_detected)."""
        n = len(chunk)
        self._pcm_buf[:-n] = self._pcm_buf[n:]
        self._pcm_buf[-n:] = chunk
        self._frame_idx += 1
        self._total_frames += 1
        t_now = self._frame_idx * self.hop / self.sr

        rms = float(np.sqrt(np.mean(chunk * chunk)) + 1e-12)
        self._rms_peak = max(rms, self._rms_peak * 0.9985)
        is_audible = rms > max(1e-4, 0.015 * self._rms_peak)

        spec = np.abs(np.fft.rfft(self._pcm_buf * self._win))
        log_spec = np.log1p(80.0 * spec / (self._rms_peak * math.sqrt(self.n_fft) + 1e-6))
        diff = np.maximum(0.0, log_spec - self._prev_spec)
        self._prev_spec = log_spec

        fl_low = float(diff[self._m_low].mean()) if self._m_low.any() else 0.0
        fl_mid = float(diff[self._m_mid].mean()) if self._m_mid.any() else 0.0
        fl_high = float(diff[self._m_high].mean()) if self._m_high.any() else 0.0
        raw_flux = 0.40 * fl_low + 0.38 * fl_mid + 0.22 * fl_high if is_audible else 0.0

        self._flux_peak = max(raw_flux, self._flux_peak * 0.996, 0.15)
        self._low_peak = max(fl_low, self._low_peak * 0.996, 0.15)
        norm_flux = min(1.8, raw_flux / self._flux_peak)
        norm_low = min(1.8, fl_low / self._low_peak)

        self._flux_ring[:-1] = self._flux_ring[1:]
        self._flux_ring[-1] = norm_flux
        self._low_ring[:-1] = self._low_ring[1:]
        self._low_ring[-1] = norm_low

        # Peak-pick onset causally (1-hop confirmation = 10 ms latency)
        onset = False
        refrac = max(0.12, 0.42 * 60.0 / max(self.bpm, self.min_bpm))
        if (
            self._prev_flux > 0.32
            and self._prev_flux >= self._prev2_flux
            and self._prev_flux >= norm_flux
            and (t_now - self._last_hit_s) >= refrac
        ):
            onset = True
            self._last_hit_s = t_now
            self._onset_count += 1
            self.onsets.append(round(t_now, 4))

        self._prev2_flux = self._prev_flux
        self._prev_flux = norm_flux

        # Stop / silence detection: drop lock cleanly when hits cease for > 1.35 s (or 2.1 beats)
        dt = self.hop / self.sr
        gap_s = t_now - self._last_hit_s
        stop_limit = min(1.8, max(1.25, 2.1 * 60.0 / max(self.bpm, self.min_bpm)))
        if self._last_hit_s > -1e8 and gap_s > stop_limit:
            self._was_silent = True
            self.confidence = max(0.0, self.confidence - 1.4 * dt)
            if self.confidence < 0.28:
                self.locked = False

        # Re-entry after stop: immediately snap phase to 0 on the first strong transient
        beat_emitted = False
        if onset and self._was_silent and self._onset_count >= 1:
            self._was_silent = False
            self.phase = 0.0
            if self._onset_count >= 4:
                self.locked = True
                self.confidence = max(self.confidence, 0.45)
                if (t_now - self._last_beat_s) > 0.25:
                    self.beats.append(round(t_now, 4))
                    self._last_beat_s = t_now
                    beat_emitted = True

        # Update causal tempo & phase estimate every 8 hops (~80 ms) or on onset
        self._hop_counter += 1
        target_phase = None
        if not self.frozen and not self._was_silent and (self._hop_counter >= 8 or onset):
            self._hop_counter = 0
            if self._frame_idx >= int(1.4 * self.fps):
                est_bpm, conf, target_phase = self._estimate_tempo()
                self.raw_bpm = est_bpm
                if not self.locked and conf >= 0.25:
                    self.bpm = est_bpm
                    self.confidence = 0.5 * self.confidence + 0.5 * conf
                elif conf >= 0.18:
                    alpha = self._cfg["bpm_alpha"] * (0.4 + 0.6 * conf)
                    max_delta = self.bpm * self._cfg["max_step_pct"]
                    delta = _clamp(alpha * (est_bpm - self.bpm), -max_delta, max_delta)
                    self.bpm = _clamp(self.bpm + delta, self.min_bpm, self.max_bpm)
                    self.confidence = 0.82 * self.confidence + 0.18 * conf
                else:
                    self.confidence = max(0.0, self.confidence * 0.95)
                if self.confidence >= 0.30 and self._onset_count >= 3:
                    self.locked = True
                elif self.confidence < 0.16:
                    self.locked = False
                self.tempo_curve.append((round(t_now, 4), round(self.bpm, 3)))

        # Advance beat phase oscillator monotonically using frequency+phase PLL (no backward wrap-around glitches)
        dt_phase = dt * (self.bpm / 60.0)
        corr = 0.0
        if target_phase is not None and not self.frozen and not beat_emitted:
            diff = (target_phase - self.phase + 0.5) % 1.0 - 0.5
            # Bound correction to at most ±0.08 beats per update so phase stays monotonic and smooth
            corr = _clamp(self._cfg["phase_pull"] * diff, -0.08, 0.08)
        new_unwrapped = self.phase + max(0.0, dt_phase + corr)
        wrapped = new_unwrapped >= 1.0
        self.phase = new_unwrapped % 1.0

        # Emit beat on monotonic wrap while locked and not in a silence/stop
        min_gap = 0.58 * 60.0 / max(self.bpm, self.min_bpm)
        if self.locked and not self._was_silent and not beat_emitted:
            if wrapped and (t_now - self._last_beat_s) >= min_gap:
                self.beats.append(round(t_now, 4))
                self._last_beat_s = t_now
                beat_emitted = True
        if self.locked:
            self._locked_frames += 1

        return beat_emitted, onset

    def process(self, block: np.ndarray) -> dict:
        """Process one audio block (mono 1D or stereo 2D) causally and return current state."""
        arr = np.asarray(block, dtype=np.float32)
        if arr.ndim == 2:
            arr = arr.mean(axis=1)
        elif arr.ndim != 1:
            arr = arr.reshape(-1)
        if len(arr):
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
            self.sample_pos += len(arr)
            self.time_s = self.sample_pos / self.sr
            buf = np.concatenate([self._pending, arr]) if len(self._pending) else arr
        else:
            buf = self._pending
        beat_any = False
        onset_any = False
        pos = 0
        end = len(buf)
        hop = self.hop
        while pos + hop <= end:
            b, o = self._step_hop(buf[pos: pos + hop])
            beat_any = beat_any or b
            onset_any = onset_any or o
            pos += hop
        self._pending = buf[pos:].copy() if pos < end else np.zeros(0, dtype=np.float32)
        return self.state(beat=beat_any, onset=onset_any)

    def state(self, beat: bool = False, onset: bool = False) -> dict:
        return dict(
            time_s=round(self.time_s, 4),
            bpm=round(self.bpm, 3),
            raw_bpm=round(self.raw_bpm, 3),
            phase=round(self.phase, 4),
            confidence=round(self.confidence, 4),
            locked=bool(self.locked),
            frozen=bool(self.frozen),
            beat=bool(beat),
            onset=bool(onset),
        )


def follow_file(
    path: str | Path,
    feel: str = "tight",
    min_bpm: float = 60.0,
    max_bpm: float = 185.0,
    block_size: int = 512,
) -> dict:
    """Stream an audio file block by block through CausalFollower (strictly causal)."""
    y, sr = sf.read(str(path), always_2d=True, dtype="float32")
    mono = np.nan_to_num(y.mean(axis=1), nan=0.0, posinf=0.0, neginf=0.0)
    f = CausalFollower(sr=sr, min_bpm=min_bpm, max_bpm=max_bpm, feel=feel, block_size=block_size)
    for a in range(0, len(mono), block_size):
        f.process(mono[a: a + block_size])
    bpms = [b for _, b in f.tempo_curve]
    med_bpm = float(np.median(bpms)) if bpms else f.bpm
    steadiness = float(np.median(np.abs(np.diff(bpms)))) if len(bpms) >= 2 else 0.0
    locked_pct = 100.0 * f._locked_frames / max(1, f._total_frames)
    return dict(
        file=str(path),
        feel=feel,
        duration_s=round(len(mono) / sr, 4),
        bpm=round(med_bpm, 2),
        final_bpm=round(f.bpm, 2),
        steadiness_bpm=round(steadiness, 3),
        locked_pct=round(locked_pct, 1),
        confidence=round(f.confidence, 3),
        beats=list(f.beats),
        tempo_curve=[[t, b] for t, b in f.tempo_curve],
    )


def measure_live(rep: dict, song) -> dict:
    """Measure live follower delay, steadiness and recovery after a stop against a Song with known truth."""
    from tests import tempo_truth as TT
    beats = np.asarray(rep["beats"], dtype=float)
    tb = np.asarray(song.beats, dtype=float)
    row = TT.measure(dict(beats=beats, bars=[], free=[], conf=None), song)
    # Phase lag on matched beats (ms)
    pairs = TT.hits(beats, tb, tol=0.10)
    lag_ms = float(np.median([beats[j] - tb[i] for j, i in pairs]) * 1000.0) if pairs else None
    # Tempo change response delay (when true BPM shifts by > 4%)
    delay_s = None
    tc = rep.get("tempo_curve") or []
    if len(tb) >= 12 and len(tc) >= 6:
        t_true = tb[:-1]
        bpm_true = 60.0 / np.maximum(0.1, np.diff(tb))
        # Find first jump > 4.5% between consecutive 4-beat averages
        for i in range(4, len(bpm_true) - 8):
            b0 = float(np.median(bpm_true[i - 4:i]))
            b1 = float(np.median(bpm_true[i:i + 6]))
            if abs(b1 - b0) / max(b0, 1.0) > 0.045:
                t_step = float(t_true[i])
                target_mid = b0 + 0.65 * (b1 - b0)
                for tc_t, tc_b in tc:
                    if tc_t >= t_step and ((b1 > b0 and tc_b >= target_mid) or (b1 < b0 and tc_b <= target_mid)):
                        delay_s = round(tc_t - t_step, 2)
                        break
                break
    # Recovery after a stop / free passage: seconds from first true beat after stop to first matched beat
    recovery_s = None
    if song.free and len(beats) and len(tb):
        for a, z in song.free:
            after = tb[tb >= z - 0.1]
            if not len(after):
                continue
            t_resume = float(after[0])
            for b in beats:
                if b >= t_resume - 0.07 and np.min(np.abs(after - b)) <= 0.07:
                    recovery_s = round(max(0.0, b - t_resume), 2)
                    break
            if recovery_s is not None:
                break
    return dict(
        F=row["F"],
        CMLt=row["CMLt"],
        AMLt=row["AMLt"],
        stray=row["stray"],
        lag_ms=round(lag_ms, 1) if lag_ms is not None else None,
        steadiness_bpm=rep["steadiness_bpm"],
        delay_s=delay_s,
        recovery_s=recovery_s,
    )
