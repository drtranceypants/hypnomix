"""Snap a MIDI pitch into a key. Pure Python, no numpy / scipy / librosa, so a Remix plan with no audio (demo mode,
the first Generate after start) never waits seconds for the audio libraries to load just to keep notes in key.
daw_harmonic re-exports it for its own callers."""
from __future__ import annotations

from typing import List, Tuple, Union


def quantize_midi_to_scale(
    pitch: int,
    root_pc: int,
    ivs: Union[List[int], Tuple[int, ...]],
) -> int:
    """Snap a MIDI pitch to the nearest note in the `(root_pc, ivs)` diatonic scale.
    Eliminates half-step clashes (e.g. B natural in Bb Minor).
    """
    scale_pcs = {(int(root_pc) + int(iv)) % 12 for iv in (ivs or (0, 2, 3, 5, 7, 8, 10))}
    p = int(pitch)
    if (p % 12) in scale_pcs:
        return p
    for delta in (1, -1, 2, -2, 3, -3):
        cand = p + delta
        if (cand % 12) in scale_pcs:
            return cand
    return p
