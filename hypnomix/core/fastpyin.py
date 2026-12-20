"""librosa's pitch tracker (pYIN) with its per-frame candidate step done for all frames at once: the same numbers, bit for bit.

Before its Viterbi pass, pYIN turns every frame's YIN curve into pitch candidates with a Python loop over the frames
(`librosa.core.pitch.__pyin_helper`): find the troughs, compare them with 100 thresholds, and ask scipy for a
Boltzmann prior over them, one scipy call per frame (about 100 a second of audio, each mostly scipy checking its
arguments). With librosa 1.0 (the app's), whose Viterbi pass is cheap, that loop is about a third of pYIN's time; this
takes pYIN about 30% less (tune's pitch tracking of a 2-minute vocal: 3.8 -> 2.6 s of CPU).

Here every step that is the same arithmetic whatever the batch is done for all frames together:

  * troughs, the threshold comparisons and the trough counts are comparisons and integer counts: exact;
  * the Boltzmann prior is ONE `scipy.stats.boltzmann.pmf` call over all frames. scipy evaluates it element by element
    on a flat list of the valid entries (`argsreduce`), the same flat list per element as it makes for one frame, so
    every value is the same double;
  * the sum over thresholds is still librosa's own `trough_prior.dot(beta_probs)` per frame, on a fresh copy of that
    frame's rows, the same matrix-vector call librosa makes, so its rounding is the same;
  * the "no trough below the threshold" share is librosa's own `np.sum(beta_probs[:n])`, made once for each n.

What follows the loop is librosa's own code, copied as it is for each version. It is only swapped in when librosa's
helper is, word for word, one this was written against (librosa 0.11.0, and 1.0.1 as the app ships it); any other
librosa keeps its own. HYPNOMIX_FAST_PYIN=0 keeps librosa's own, the way back. tests/test_fast_pyin.py compares the two
on singing, noise, silence, tones, chords and clicks.
"""
import hashlib
import importlib.abc
import importlib.machinery
import inspect
import os
import sys

_STATS = {"fast": 0, "plain": 0}
_NAME = "__pyin_helper"
# sha1 of librosa's helper source (inspect.getsource) -> which tail (the code after the loop) that version has
KNOWN = {
    "94c89bf6198b886e13f9c42e3e37eaffa4849c23": "0.11",     # librosa 0.11.0: parabolic shifts handed in
    "fe9f6a116efba4fad55b9f7b0d83c1a027f05ee1": "1.0",      # librosa 1.0.1: parabolic shift worked out per candidate
}


def enabled():
    return os.environ.get("HYPNOMIX_FAST_PYIN", "1").strip().lower() not in ("0", "off", "no", "false")


def fingerprint(fn):
    try:
        src = inspect.getsource(fn)
    except (OSError, TypeError):
        return None
    return hashlib.sha1(src.encode("utf-8")).hexdigest()


BLOCK = 64          # frames done together: every frame is on its own, so blocks only bound the memory used


def yin_probs_all(np, util, scipy_stats, yin_frames, thresholds, boltzmann_parameter, beta_probs, no_trough_prob):
    """librosa's per-frame loop (steps 2 to 5), for every frame: the yin_probs array it fills, BLOCK frames at a time
    (a block's work arrays are troughs x thresholds, a few MB however long the audio is)."""
    yin_probs = np.zeros_like(yin_frames)
    share = [np.sum(beta_probs[:n]) for n in range(len(beta_probs) + 1)]
    for c0 in range(0, yin_frames.shape[1], BLOCK):
        c1 = min(c0 + BLOCK, yin_frames.shape[1])
        _block(np, util, scipy_stats, yin_frames[:, c0:c1], yin_probs[:, c0:c1], thresholds, boltzmann_parameter,
               beta_probs, no_trough_prob, share)
    return yin_probs


def localmin0(np, x):
    """librosa.util.localmin(x, axis=0) in plain numpy, the same booleans: inside, x[i] < x[i-1] and x[i] <= x[i+1];
    the first row False (librosa's stencil leaves it), the last x[-1] < x[-2]. No numba call: librosa's compiled
    localmin, called on many small blocks, crashed the whole process once on a CI Mac (2.1.2 candidate)."""
    out = np.zeros(x.shape, dtype=bool)
    out[1:-1] = (x[1:-1] < x[:-2]) & (x[1:-1] <= x[2:])
    out[-1] = x[-1] < x[-2]
    return out


def _block(np, util, scipy_stats, yin_frames, yin_probs, thresholds, boltzmann_parameter, beta_probs, no_trough_prob,
           share):
    # 2. every frame's troughs (librosa: util.localmin on the frame, then the first lag by hand)
    is_trough = localmin0(np, yin_frames)
    is_trough[0] = yin_frames[0] < yin_frames[1]
    frame_of, lag_of = np.nonzero(is_trough.T)              # frame by frame, lags ascending: librosa's order
    if not len(frame_of):
        return
    heights = yin_frames[lag_of, frame_of]
    # 3. troughs below each threshold
    below = np.less.outer(heights, thresholds[1:])
    # where each frame's troughs start and end in the flat list
    starts = np.flatnonzero(np.concatenate(([True], frame_of[1:] != frame_of[:-1])))
    ends = np.append(starts[1:], len(frame_of))
    # 4. the prior over the troughs: positions counted within the frame, trough counts per frame
    csum = np.cumsum(below, axis=0)
    base = np.zeros((len(starts), below.shape[1]), dtype=csum.dtype)
    base[1:] = csum[starts[1:] - 1]
    reps = ends - starts
    positions = csum - np.repeat(base, reps, axis=0) - 1
    counts = np.repeat(csum[ends - 1] - base, reps, axis=0)
    prior = scipy_stats.boltzmann.pmf(positions, boltzmann_parameter, counts)
    prior[~below] = 0
    # 5. the share of each threshold, frame by frame (librosa's own dot product, on a fresh copy of the frame's rows),
    # and the lowest trough takes what no trough below a threshold left (share[n] = np.sum(beta_probs[:n]))
    probs = np.empty(len(frame_of))
    for a, b in zip(starts.tolist(), ends.tolist()):
        p = prior[a:b].copy().dot(beta_probs)
        g = int(np.argmin(heights[a:b]))
        p[g] += no_trough_prob * share[int(np.count_nonzero(~below[a + g, :]))]
        probs[a:b] = p
    yin_probs[lag_of, frame_of] = probs


def _usable(np, yin_frames, thresholds, beta_probs):
    return (getattr(yin_frames, "ndim", 0) == 2 and yin_frames.shape[0] >= 2 and yin_frames.shape[1] > 0
            and np.ndim(thresholds) == 1 and np.ndim(beta_probs) == 1 and len(thresholds) == len(beta_probs) + 1)


def make_fast(plain, util, scipy_stats, tail):
    """The batched helper with librosa `tail`'s ("0.11" or "1.0") own code after the loop; `plain` is librosa's own
    (used for anything out of the ordinary)."""
    import numpy as np

    if tail == "0.11":
        def fast_pyin_helper(yin_frames, parabolic_shifts, sr, thresholds, boltzmann_parameter, beta_probs,
                             no_trough_prob, min_period, fmin, n_pitch_bins, n_bins_per_semitone):
            if not _usable(np, yin_frames, thresholds, beta_probs):
                _STATS["plain"] += 1
                return plain(yin_frames, parabolic_shifts, sr, thresholds, boltzmann_parameter, beta_probs,
                             no_trough_prob, min_period, fmin, n_pitch_bins, n_bins_per_semitone)
            _STATS["fast"] += 1
            yin_probs = yin_probs_all(np, util, scipy_stats, yin_frames, thresholds, boltzmann_parameter, beta_probs,
                                      no_trough_prob)
            # ---- librosa 0.11.0's helper from here on, as it is
            yin_period, frame_index = np.nonzero(yin_probs)
            period_candidates = min_period + yin_period
            period_candidates = period_candidates + parabolic_shifts[yin_period, frame_index]
            f0_candidates = sr / period_candidates
            bin_index = 12 * n_bins_per_semitone * np.log2(f0_candidates / fmin)
            bin_index = np.clip(np.round(bin_index), 0, n_pitch_bins).astype(int)
            observation_probs = np.zeros((2 * n_pitch_bins, yin_frames.shape[1]))
            observation_probs[bin_index, frame_index] = yin_probs[yin_period, frame_index]
            voiced_prob = np.clip(np.sum(observation_probs[:n_pitch_bins, :], axis=0, keepdims=True), 0, 1)
            observation_probs[n_pitch_bins:, :] = (1 - voiced_prob) / n_pitch_bins
            return observation_probs[np.newaxis], voiced_prob
    elif tail == "1.0":
        def fast_pyin_helper(yin_frames, sr, thresholds, boltzmann_parameter, beta_probs, no_trough_prob, min_period,
                             fmin, n_pitch_bins, n_bins_per_semitone):
            if not _usable(np, yin_frames, thresholds, beta_probs):
                _STATS["plain"] += 1
                return plain(yin_frames, sr, thresholds, boltzmann_parameter, beta_probs, no_trough_prob, min_period,
                             fmin, n_pitch_bins, n_bins_per_semitone)
            _STATS["fast"] += 1
            yin_probs = yin_probs_all(np, util, scipy_stats, yin_frames, thresholds, boltzmann_parameter, beta_probs,
                                      no_trough_prob)
            # ---- librosa 1.0.1's helper from here on, as it is
            yin_period, frame_index = np.nonzero(yin_probs)
            n_periods = yin_frames.shape[0]
            interior = (yin_period > 0) & (yin_period < n_periods - 1)
            p_safe = np.clip(yin_period, 1, n_periods - 2)
            v_center = yin_frames[p_safe, frame_index]
            v_plus = yin_frames[p_safe + 1, frame_index]
            v_minus = yin_frames[p_safe - 1, frame_index]
            a = v_plus + v_minus - 2.0 * v_center
            b = 0.5 * (v_plus - v_minus)
            valid = interior & (np.abs(b) < np.abs(a))
            shift = np.zeros_like(b)
            np.divide(-b, a, out=shift, where=valid)
            period_candidates = min_period + yin_period + shift
            f0_candidates = sr / period_candidates
            bin_index = 12 * n_bins_per_semitone * np.log2(f0_candidates / fmin)
            bin_index = np.clip(np.round(bin_index), 0, n_pitch_bins).astype(int)
            observation_probs = np.zeros((2 * n_pitch_bins, yin_frames.shape[1]))
            observation_probs[bin_index, frame_index] = yin_probs[yin_period, frame_index]
            voiced_prob = np.clip(np.sum(observation_probs[:n_pitch_bins, :], axis=0, keepdims=True), 0, 1)
            observation_probs[n_pitch_bins:, :] = (1 - voiced_prob) / n_pitch_bins
            return observation_probs[np.newaxis], voiced_prob
    else:
        raise ValueError(f"unknown librosa helper {tail!r}")

    fast_pyin_helper._hypnomix_fast = True
    fast_pyin_helper._hypnomix_plain = plain
    return fast_pyin_helper


def patch(module):
    """Swap the helper in librosa's pitch module (once), when it is one this reproduces. True when swapped."""
    plain = getattr(module, _NAME, None)
    if plain is None or getattr(plain, "_hypnomix_fast", False) or not enabled():
        return False
    tail = KNOWN.get(fingerprint(plain))
    util = getattr(module, "util", None)
    if tail is None or util is None:
        return False
    import scipy.stats                                   # what librosa's helper calls (scipy.stats.boltzmann.pmf)
    setattr(module, _NAME, make_fast(plain, util, scipy.stats, tail))
    return True


def unpatch(module):
    """Put librosa's own helper back (tests)."""
    fn = getattr(module, _NAME, None)
    if getattr(fn, "_hypnomix_fast", False):
        setattr(module, _NAME, fn._hypnomix_plain)


class _Hook(importlib.abc.MetaPathFinder):
    name = "librosa.core.pitch"

    def find_spec(self, fullname, path, target=None):
        if fullname != self.name:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        loader = getattr(spec, "loader", None)
        if loader is None or not hasattr(loader, "exec_module"):
            return None
        inner = loader.exec_module

        def exec_module(module):
            inner(module)
            try:
                patch(module)
            except Exception:
                pass

        loader.exec_module = exec_module
        return spec


def install():
    if not enabled():
        return
    if "librosa.core.pitch" in sys.modules:
        try:
            patch(sys.modules["librosa.core.pitch"])
        except Exception:
            pass
    elif not any(isinstance(f, _Hook) for f in sys.meta_path):
        sys.meta_path.insert(0, _Hook())
