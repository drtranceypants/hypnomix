"""A made-up session of people who played without a click, for the tests of what follows its tempo map: 0.8 s before bar 1
of the music, bars between 90 and 98 BPM, and a change of sections at known bars."""
import math
from pathlib import Path

import numpy as np

SR = 8000
SC = 282240000
LEAD = 0.8
VERSE = [1, 0, 1, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0, 1, 0, 0]
CHORUS = [1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 1, 1]


def bar_bpm(i):
    """The tempo of bar i of the music (from 0)."""
    return round(94.0 + 4.0 * math.sin(i * 0.37) * math.cos(i * 0.11), 3)


def tempo_points(bars, short):
    """[(quarter note, second, BPM)] and the quarter notes before the music. short: the time before the music is one beat
    (its bar is a short one); else one whole bar at 300 BPM. The app writes both (session/tempo_ardour.py lead_in)."""
    q0 = 1 if short else 4
    pts, sec = [(0, 0.0, q0 * 60.0 / LEAD)], LEAD
    for i in range(bars):
        pts.append((q0 + 4 * i, sec, bar_bpm(i)))
        sec += 240.0 / bar_bpm(i)
    return pts, q0


def bar_starts(bars):
    """The second each bar of the music starts at, and the end of the last."""
    return [LEAD + sum(240.0 / bar_bpm(k) for k in range(i)) for i in range(bars + 1)]


def tempo_xml(bars, short):
    pts, q0 = tempo_points(bars, short)
    m = lambda q, bar, n: (f'<Meter note-value="4" divisions-per-bar="{n}" sclock="{int(round((0 if not q else LEAD) * SC))}" '       # noqa: E731
                           f'quarters="{q}:0" bbt="{bar}|1|0"/>')
    return (f'<TempoMap superclocks-per-second="{SC}"><Tempos>' + "".join(
        f'<Tempo npm="{v}" enpm="{v}" note-type="4" type="Constant" sclock="{int(round(s * SC))}" quarters="{q}:0"/>'
        for q, s, v in pts) + "</Tempos><Meters>" + (m(0, 1, 1) + m(1, 2, 4) if short else m(0, 1, 4)) + "</Meters></TempoMap>")


def engine_map(bars, short):
    """The same map as the engine's tempo_get_map answers."""
    pts, q0 = tempo_points(bars, short)
    meters = [{"bbt": {"bar": 1, "beat": 1, "ticks": 0}, "divisionsPerBar": 1 if short else 4, "noteValue": 4}]
    if short:
        meters.append({"bbt": {"bar": 2, "beat": 1, "ticks": 0}, "divisionsPerBar": 4, "noteValue": 4})
    return {"tempos": [{"quarters": q, "beat": q, "time": s, "sample": round(s * SR), "bpm": v, "quarterBpm": v, "bpmEnd": v,
                        "ramped": False} for q, s, v in pts], "meters": meters}


def _track(starts, regions, freq, rhythm=None):
    y = np.zeros(int(starts[-1] * SR) + 1)
    for ri, (a, b) in enumerate(regions):
        for bar in range(a, b):
            s0, s1 = int(round(starts[bar] * SR)), int(round(starts[bar + 1] * SR))
            seg = 0.3 * np.sin(2 * np.pi * freq * np.arange(s0, s1) / SR)
            if rhythm is not None:
                seg *= np.asarray(rhythm[ri], dtype=float)[np.minimum(15, np.arange(s1 - s0) * 16 // (s1 - s0))]
            y[s0:s1] = seg
    return y


def write(folder, short=True, audio=True, bars=40, markers=()):
    """Song.ardour with four tracks: Intro 0-8, Verse 8-16, Chorus 16-24, Verse 24-32, Chorus 32-40 (bars of the music, from
    0). audio=False: the recordings are missing. markers: [(name, second)]. -> (the file, the second of every bar line)"""
    import soundfile as sf
    starts = bar_starts(bars)
    parts = {"Drums": ([(0, 40)], 90.0, None), "Bass": ([(8, 40)], 55.0, None), "Synth": ([(16, 24), (32, 40)], 660.0, None),
             "Lead Vocal": ([(8, 16), (16, 24), (24, 32), (32, 40)], 440.0, [VERSE, CHORUS, VERSE, CHORUS])}
    folder = Path(folder)
    af = folder / "interchange" / "Song" / "audiofiles"
    af.mkdir(parents=True)
    src, routes, pls = "", "", ""
    for i, (name, (regions, freq, rhythm)) in enumerate(parts.items()):
        if audio:
            sf.write(af / f"{name}.wav", _track(starts, regions, freq, rhythm), SR, subtype="FLOAT")
        src += f'<Source name="{name}.wav" type="audio" flags="" id="{10 + i}" origin=""/>'
        routes += (f'<Route version="7003" id="{100 * (i + 2)}" name="{name}" default-type="audio" audio-playlist="{500 + i}">'
                   f'<PresentationInfo order="{i + 1}" flags="AudioTrack,OrderSet"/><Processor id="{100 * (i + 2) + 1}" name="Amp" '
                   'active="1" type="amp"><Controllable name="gaincontrol" value="1"/></Processor></Route>')
        pls += f'<Playlist id="{500 + i}" name="{name}" type="audio" orig-track-id="{100 * (i + 2)}">'
        for n, (a, b) in enumerate(regions):
            at, ln = (int(round(v * SC)) for v in (starts[a], starts[b] - starts[a]))
            pls += (f'<Region name="{name}.{n}" id="{900 + 10 * i + n}" muted="0" opaque="1" start="a{at}" length="a{ln}@a{at}" '
                    f'layering-index="{n}" scale-amplitude="1" fade-in-active="0" fade-out-active="0" type="audio" source-0="{10 + i}"/>')
        pls += "</Playlist>"
    locs = "".join(f'<Location id="{800 + i}" name="{n}" start="a{int(round(s * SC))}" end="a{int(round(s * SC))}" flags="IsMark"/>'
                   for i, (n, s) in enumerate(markers))
    p = folder / "Song.ardour"
    p.write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<Session version="7003" name="Song" sample-rate="{SR}"><Sources>{src}'
                 f'</Sources><Locations>{locs}</Locations><Routes><Route version="7003" id="100" name="Master" default-type="audio">'
                 '<PresentationInfo order="0" flags="MasterOut,OrderSet"/></Route>'
                 f'{routes}</Routes><Playlists>{pls}</Playlists>{tempo_xml(bars, short)}</Session>', encoding="utf-8")
    return p, starts
