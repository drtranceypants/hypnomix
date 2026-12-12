"""A faster, exactly equal Viterbi for librosa's pitch tracker (pYIN).

pYIN decodes its pitch with librosa's `sequence._viterbi`, which tries every state against every other state at every
frame (about 1200 x 1200 = 1.4 million additions a frame). The transition matrix it is given is almost all one value
(the log of "never", the same number everywhere outside a narrow band around each pitch), so almost all of that
work is the same number added again and again. This module makes the same decision with far less work:

  * the entries that differ from the common value are listed once per column (the band);
  * the best of everything outside the band is the best of v[i] + the common value over the states that are not in
    that column's band, found from one sort of the previous frame;
  * the winner is the larger of the two, the lower state number on a tie, as `np.argmax` picks.

Every sum is the same sum the plain version makes (`value[i] + log_trans[i, j]`), the maximum is a maximum of the same
numbers, and a tie goes to the same state, so the path and its log-probability are bit for bit the plain ones
(checked on random matrices and on a real vocal in tests/test_fast_viterbi.py). A matrix that is not mostly one
value (nothing pYIN builds) is decoded by librosa's own code.

`install()` swaps it into librosa as librosa loads (nothing is imported until then). HYPNOMIX_FAST_VITERBI=0 keeps
librosa's own, the way back.
"""
import importlib.abc
import importlib.machinery
import os
import sys

np = None          # numpy, loaded when a decode is first asked for (importing hypnomix must not load it)

_STATS = {"fast": 0, "plain": 0}
_MAX_BAND_SHARE = 0.25          # past this share of differing entries the plain loop is the better tool


def _load_numpy():
    global np
    if np is None:
        import numpy
        np = numpy


def _njit(fn):
    _load_numpy()
    from numba import njit
    return njit(cache=True, nogil=True)(fn)


def _decode(log_prob, log_p_init, l0, indptr, indices, bandvals):
    n_steps, n_states = log_prob.shape
    state = np.zeros(n_steps, dtype=np.uint16)
    value = np.zeros((n_steps, n_states), dtype=np.float64)
    ptr = np.zeros((n_steps, n_states), dtype=np.uint16)
    value[0] = log_prob[0] + log_p_init
    # the states outside each column's band, as runs [g0, g1) (once, not per frame)
    gptr = np.zeros(n_states + 1, dtype=np.int64)
    gl = np.zeros(len(indices) + n_states + 1, dtype=np.int64)
    gr = np.zeros(len(indices) + n_states + 1, dtype=np.int64)
    ng = 0
    for j in range(n_states):
        a, b = indptr[j], indptr[j + 1]
        at = 0
        for q in range(a, b):
            i = indices[q]
            if i > at:
                gl[ng], gr[ng] = at, i
                ng += 1
            at = i + 1
        if n_states > at:
            gl[ng], gr[ng] = at, n_states
            ng += 1
        gptr[j + 1] = ng
    levels = 1
    while (1 << levels) <= n_states:
        levels += 1
    table = np.zeros((levels, n_states), dtype=np.int64)       # table[k, i]: first best state in [i, i + 2**k)
    logs = np.zeros(n_states + 2, dtype=np.int64)
    for i in range(2, n_states + 2):
        logs[i] = logs[i >> 1] + 1
    s = np.zeros(n_states, dtype=np.float64)
    for t in range(1, n_steps):
        prev = value[t - 1]
        for i in range(n_states):
            s[i] = prev[i] + l0
            table[0, i] = i
        for k in range(1, levels):
            half = 1 << (k - 1)
            for i in range(n_states - (1 << k) + 1):
                x = table[k - 1, i]
                y = table[k - 1, i + half]
                table[k, i] = y if s[y] > s[x] else x
        for j in range(n_states):
            best_b = -np.inf
            arg_b = -1
            q0, q1 = indptr[j], indptr[j + 1]
            for q in range(q0, q1):                         # the band: its best sum ...
                c = prev[indices[q]] + bandvals[q]
                best_b = max(best_b, c)
            for q in range(q0, q1):                         # ... and the lowest state that makes it
                if prev[indices[q]] + bandvals[q] == best_b:
                    arg_b = indices[q]
                    break
            arg_k = -1
            for g in range(gptr[j], gptr[j + 1]):           # the best state outside the band
                l, r = gl[g], gr[g]
                k = logs[r - l]
                x = table[k, l]
                y = table[k, r - (1 << k)]
                m = y if s[y] > s[x] else x
                if arg_k < 0 or s[m] > s[arg_k]:
                    arg_k = m
            if arg_k < 0 or (arg_b >= 0 and (best_b > s[arg_k] or (best_b == s[arg_k] and arg_b < arg_k))):
                ptr[t, j] = arg_b
                value[t, j] = log_prob[t, j] + best_b
            else:
                ptr[t, j] = arg_k
                value[t, j] = log_prob[t, j] + s[arg_k]
    state[n_steps - 1] = np.argmax(value[n_steps - 1])
    for t in range(n_steps - 2, -1, -1):
        state[t] = ptr[t + 1, state[t + 1]]
    logp = value[n_steps - 1:, state[n_steps - 1]]
    return state, logp


_decode_jit = [None]


def _structure(log_trans):
    """(common value, column pointers, row indices of the entries that differ from it) or None."""
    flat = log_trans.ravel()
    vals, counts = np.unique(flat, return_counts=True)
    l0 = vals[int(np.argmax(counts))]
    differs = log_trans != l0
    if differs.sum() > _MAX_BAND_SHARE * log_trans.size:
        return None
    cols_t = np.ascontiguousarray(differs.T)          # row j of this lists, for column j, the states that differ
    indptr = np.zeros(log_trans.shape[1] + 1, dtype=np.int64)
    np.cumsum(cols_t.sum(axis=1), out=indptr[1:])
    indices = np.nonzero(cols_t)[1].astype(np.int64)  # np.nonzero is row-major: ascending state within a column
    cols = np.repeat(np.arange(log_trans.shape[1]), np.diff(indptr))
    bandvals = np.ascontiguousarray(log_trans[indices, cols])      # the band's values, column by column
    return float(l0), indptr, indices, bandvals


def viterbi(log_prob, log_trans, log_p_init, plain):
    """Same result as librosa's `_viterbi(log_prob, log_trans, log_p_init)`; `plain` is that function."""
    _load_numpy()
    lt = np.asarray(log_trans)
    ok = (lt.ndim == 2 and lt.dtype == np.float64 and np.asarray(log_prob).dtype == np.float64
          and lt.shape[0] == lt.shape[1] < 65535 and log_prob.shape[0] > 1
          and np.isfinite(lt).all() and np.isfinite(log_prob).all() and np.isfinite(log_p_init).all())
    st = _structure(lt) if ok else None
    if st is None:
        _STATS["plain"] += 1
        return plain(log_prob, log_trans, log_p_init)
    if _decode_jit[0] is None:
        _decode_jit[0] = _njit(_decode)
    _STATS["fast"] += 1
    l0, indptr, indices, bandvals = st
    return _decode_jit[0](np.ascontiguousarray(log_prob), np.ascontiguousarray(log_p_init), l0, indptr, indices, bandvals)


def enabled():
    return os.environ.get("HYPNOMIX_FAST_VITERBI", "1").strip().lower() not in ("0", "off", "no", "false")


def exact(plain):
    """librosa's `_viterbi` as a 3-argument exact search: librosa 1.0 added a 4th, the pruning threshold (-inf: none)."""
    code = getattr(getattr(plain, "py_func", plain), "__code__", None)
    if code is not None and code.co_argcount >= 4:
        return lambda a, b, c: plain(a, b, c, -np.inf)
    return plain


def patch(module):
    """Swap `_viterbi` in librosa's sequence module (once)."""
    plain = getattr(module, "_viterbi", None)
    if plain is None or getattr(plain, "_hypnomix_fast", False) or not enabled():
        return
    _load_numpy()
    plain3 = exact(plain)

    def _viterbi(log_prob, log_trans, log_p_init, *extra):
        if extra:
            _load_numpy()
            if len(extra) == 1 and not np.isfinite(extra[0]):
                return viterbi(log_prob, log_trans, log_p_init, lambda a, b, c: plain(a, b, c, *extra))
            _STATS["plain"] += 1
            return plain(log_prob, log_trans, log_p_init, *extra)
        return viterbi(log_prob, log_trans, log_p_init, plain3)

    _viterbi._hypnomix_fast = True
    _viterbi._hypnomix_plain = plain
    module._viterbi = _viterbi


class _Hook(importlib.abc.MetaPathFinder):
    name = "librosa.sequence"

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
    if "librosa.sequence" in sys.modules:
        patch(sys.modules["librosa.sequence"])
    elif not any(isinstance(f, _Hook) for f in sys.meta_path):
        sys.meta_path.insert(0, _Hook())
