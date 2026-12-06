"""Random streams that can be re-rolled one bar at a time.

    rng(seed, take, bar, role) -> numpy.random.Generator

The stream is seeded from a SeedSequence of [seed, take, bar, stable hash of the role], so
  * the same (seed, take, bar, role) always gives the same numbers (same seed, same bytes);
  * changing one bar's number, or the take, gives a different stream and leaves every other bar's stream alone, so a
    locked bar can be kept while the others are re-rolled;
  * two roles never share a stream (the hash is zlib.crc32 of the role's name, the same on every computer).
Never seed with `seed + i`: neighbouring seeds then share streams. Bars count from 1 as printed in the chart; use bar 0
for a stream that belongs to a whole part rather than one bar.

    role_hash(role) -> int                  the stable 32-bit hash
    take_seed(seed, take) -> int            one integer for a library that wants a plain seed
    jitter_ms(g, n, sd_ms, cap_ms=None)     n WHITE jitter values in ms: independent draws, never correlated
                                            (no drift, no 1/f, no autoregression: a patent covers correlated drift).
                                            cap_ms limits the STANDARD DEVIATION (the song's own looseness, as
                                            sheet.jitter_cap_ms gives it), not each value: the draws are normal and are
                                            cut at 3 standard deviations, so with sd 3 ms and a cap of 4 ms the biggest
                                            value is 9 ms and with a cap of 2 ms the sd is 2 ms and the biggest 6 ms

White jitter only: this module deliberately has no smoothed, filtered or correlated noise.
"""
import zlib

import numpy as np


def role_hash(role):
    return zlib.crc32(str(role).encode("utf-8")) & 0xFFFFFFFF


def rng(seed, take=1, bar=0, role=""):
    return np.random.default_rng(np.random.SeedSequence([int(seed) & 0xFFFFFFFFFFFF, int(take) & 0xFFFFFFFF,
                                                         int(bar) & 0xFFFFFFFF, role_hash(role)]))


def take_seed(seed, take):
    return int(np.random.SeedSequence([int(seed) & 0xFFFFFFFFFFFF, int(take) & 0xFFFFFFFF]).generate_state(1)[0])


def jitter_ms(g, n, sd_ms, cap_ms=None):
    """n independent draws from a normal distribution, in ms, with standard deviation sd_ms (at most cap_ms: the cap is on the
    standard deviation) and values cut at 3 standard deviations."""
    sd = float(sd_ms) if cap_ms is None else min(float(sd_ms), float(cap_ms))
    if sd <= 0 or n <= 0:
        return np.zeros(max(int(n), 0))
    return np.clip(g.normal(0.0, sd, int(n)), -3.0 * sd, 3.0 * sd)
