"""How long a new or resized MIDI clip gets in a song whose tempo changes.

The engine (0.6.2) keeps the length of a MIDI clip in beats. When a clip is made or resized it takes the time between the two
ends and turns it into beats at the tempo of the song's START, not at the tempo where the clip is: a clip from bar 5 to bar 9
of a song people played came out 15.9 beats long, one over a slow part much longer than asked, one over a fast part so short
that its last notes were cut off. `fitted` moves the end that is sent, so the beats come out right. In a song that keeps one
tempo nothing is changed."""
from __future__ import annotations

import bisect
import math
from typing import Any

NEW = ("midi_region_add_bbt", "midi_region_add_samples",
       "midi_note_import_json_to_new_region_bbt", "midi_note_import_json_to_new_region_samples")
RESIZE = ("region_resize_bbt", "region_resize_samples")
TICK = 1.0 / 1920.0


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


class Ruler:
    """The engine's tempo_get_map: quarter notes, seconds and bars of the song, one from the other."""

    def __init__(self, tempo_map: dict[str, Any]):
        self.t = sorted((float(p["quarters"]), float(p["time"]), float(p.get("quarterBpm") or p["bpm"]),
                         float(p.get("bpmEnd") or 0) if p.get("ramped") else 0.0, float(p.get("sample") or 0))
                        for p in tempo_map["tempos"])
        self.m, q = [], 0.0
        for m in sorted(tempo_map.get("meters") or [], key=lambda m: m["bbt"]["bar"]):
            bar, div = int(m["bbt"]["bar"]), 4.0 / float(m["noteValue"])
            if self.m:
                q += (bar - self.m[-1][0]) * self.m[-1][3]
            self.m.append((bar, q, div, div * float(m["divisionsPerBar"])))
        if not self.t or not self.m or min(p[2] for p in self.t) <= 0 or min(m[3] for m in self.m) <= 0:
            raise ValueError("not a tempo map")

    def steady(self) -> bool:
        return all(abs(p[2] - self.t[0][2]) < 1e-6 and not p[3] for p in self.t)

    def rate(self) -> float | None:
        """The session's sample rate, as its own list of tempos has it."""
        q, sec, _bpm, _end, sample = self.t[-1]
        return round(sample / sec / 50.0) * 50.0 if sec > 0 and sample > 0 else None

    def _slope(self, i: int) -> float:
        q, _s, bpm, end, _n = self.t[i]
        if not end or i + 1 >= len(self.t) or abs(end - bpm) < 1e-9:
            return 0.0
        return (end - bpm) / ((self.t[i + 1][0] - q) * bpm)

    def seconds(self, quarters: float) -> float:
        i = max(0, bisect.bisect_right([p[0] for p in self.t], quarters + 1e-9) - 1)
        q, sec, bpm, k = *self.t[i][:3], self._slope(i)
        d = quarters - q
        return sec + (60.0 / (bpm * k) * math.log1p(k * d) if k else d * 60.0 / bpm)

    def quarters(self, seconds: float) -> float:
        i = max(0, bisect.bisect_right([p[1] for p in self.t], seconds + 1e-9) - 1)
        q, sec, bpm, k = *self.t[i][:3], self._slope(i)
        d = seconds - sec
        return q + (math.expm1(bpm * k * d / 60.0) / k if k else d * bpm / 60.0)

    def at(self, bar: float, beat: float) -> float:
        first, q, div, whole = [m for m in self.m if m[0] <= max(bar, self.m[0][0])][-1]
        return q + (bar - first) * whole + (beat - 1.0) * div

    def bar_seconds(self, bar: float) -> float:
        """Where bar `bar` starts (3.5: the middle of bar 3), in seconds."""
        return self.seconds(self.at(bar, 1.0))

    def bpm_range(self) -> tuple[float, float]:
        v = [p[2] for p in self.t] + [p[3] for p in self.t if p[3]]
        return min(v), max(v)

    def bbt(self, quarters: float) -> tuple[int, float]:
        ticks = round(quarters / TICK) * TICK
        first, q, div, whole = [m for m in self.m if m[1] <= max(ticks, self.m[0][1]) + 1e-9][-1]
        n = math.floor((ticks - q) / whole + 1e-9)
        return first + n, round(1.0 + max(0.0, ticks - q - n * whole) / div, 6)


def ruler(tempo_map: Any) -> Ruler | None:
    """The song's Ruler, or None when the engine's answer is not a tempo map."""
    try:
        return Ruler(tempo_map)
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def fitted(args: dict[str, Any], tempo_map: Any) -> dict[str, Any] | None:
    """The arguments with the end that gives the clip the beats asked for, or None when they are right as they are."""
    try:
        ruler = Ruler(tempo_map)
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if ruler.steady():
        return None
    bars = [_num(args.get(k)) for k in ("startBar", "startBeat", "endBar", "endBeat")]
    if all(v is not None for v in bars):
        start, end = ruler.at(bars[0], bars[1]), ruler.at(bars[2], bars[3])
        if not end > start >= 0:
            return None
        bar, beat = ruler.bbt(ruler.quarters(ruler.seconds(start) + ruler.seconds(end - start)))
        return {**args, "endBar": bar, "endBeat": beat}
    a, b, rate = _num(args.get("startSample")), _num(args.get("endSample")), ruler.rate()
    if a is None or b is None or not rate or not b > a >= 0:
        return None
    beats = ruler.quarters(b / rate) - ruler.quarters(a / rate)
    return {**args, "endSample": int(round(a + ruler.seconds(beats) * rate))}
