"""hypnomix sampler: turn a short clip of your own audio into an instrument and play a part on it.

Give it a sung note, a pluck, a chord or a drum hit, and a MIDI part (from `part` or `drums`, or any .mid file). It measures
the clip, builds the instrument, plays every note of the part on it, and writes the result as audio that lines up with the
song. No model, no downloaded sample: the only sound in the output is your clip.

  hypnomix sampler NOTE.wav                                       what it found in the clip; writes nothing
  hypnomix sampler NOTE.wav --midi take-1.mid --sheet sheet.json  what it would play; writes nothing
  hypnomix sampler NOTE.wav --midi take-1.mid --sheet sheet.json --out takes
  hypnomix sampler HIT.wav --clip-kind hit --midi drums.mid --only-pitch 36 --out takes   a kick part, the hit as it is

WHAT IT DOES WITH THE CLIP
  pitch       finds the clip's pitch (hypnomix's own pitch tracker, then refined on the audio itself). A clip with one steady
              pitch is "pitched"; a chord, noise or a hit is not, and plays from --root (default middle C) if you give none.
              Every note is made at its exact pitch (A = 440 Hz, moved by --tuning-cents if your song sits off it), so a clip
              that was a little flat plays in tune.
  sustain     for a held sound, it finds a steady stretch (level and tone barely moving), cuts a loop that is a whole number
              of periods long, and joins its ends with a crossfade, so a note can last as long as the part says without a
              click. A pluck or a hit has no steady stretch and plays once, through to its end (--mode picks).
  repitch     a note within --resample-max semitones (default 3) of the clip is made by resampling: pitch and tone move
              together, like a tape. Further away, with --clip-kind voice, the clip is first shifted with Rubber Band keeping
              the vowel colour, then resampled the last few semitones; with any other kind it is resampled all the way.
  envelope    --attack-ms and --release-ms shape every note (a fade of at least 1.5 ms is always there, so no note clicks).
  velocity    each note's MIDI velocity sets its level: velocity 127 is full, velocity 1 is --vel-range-db lower.
  round robin --round-robin 3 (or more) starts a repeated note a few milliseconds into the clip, a different amount each time
              (never the same twice in a row), so a repeated note does not sound like a copy. It is random, but fixed by --seed.
              Leave it at 1 for a clip whose first few milliseconds matter (a pluck or a hit).

THE PART
  --midi FILE   the notes to play: a .mid file written by hypnomix (part, drums) or by anything else. --track picks a track by
                number or name; the default is every track. --transpose, --only-pitch and --no-repitch change what is played.
  A DRUM PART (every track a drum track, as `drums` writes it) is played differently without being asked: its note numbers say
  which drum, not which pitch, so the notes are NOT re-pitched and the clip plays once through, whatever the note length. The
  report says so; --repitch and --mode sustain put the old behaviour back. A part with several drum pitches plays one clip for
  all of them: --only-pitch N picks one drum. A hit clip on a melodic part still re-pitches (a pitched hit) and the report
  says so once.
  Times: with --sheet the notes are placed through the song's tempo map, so they land on its bars; without it, through the
  tempo in the .mid file. Notes are never moved: whatever timing the part has, it keeps.
  The output starts at the song's second 0 and is as long as the part plus the last release (--length makes it exact;
  --to-song-end makes it as long as the song).

READS      CLIP (an audio file; --bars A-B uses only those bars of it, needs --sheet), --midi, --sheet
WRITES     with --out DIR, in DIR/sampler-N/, new files only: take-1.wav (the rendered part), take-1.mid (the notes as played),
           instrument.json (what was found in the clip), a .prov.json beside each, and manifest.json.
           --takes N makes N renderings (they differ only through --round-robin, so by default there is one).
           --lock BARS keeps those bars of the earlier take exactly (needs --sheet) and renders the rest again.
SAFETY     the whole rendering is turned down by one gain, if needed, to stay at or under -1 dBTP (no limiter, no clipping).
           Output length is exact. Same seed, same bytes. Only the notes that START inside the output are counted, played
           and written to take-N.mid; the report says how many start after its end, and a take with no note in it is
           flagged as silent. A value out of range is changed and said at the top of the report.
NEVER      it never changes the clip, the MIDI file or the song, never writes over a file, and does not claim a result sounds
           good: it measures pitches, times, lengths and levels. Listening is for you.
"""
import math
import sys
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, audio, notes as N, out as O, params as P, rng as R, smf
from hypnomix.create.granulate import (Song, bars_span, f0_frames, merge_spans, parse_bars, previous_audio, refine_f0,
                                       say_clipped, keep_locked_spans, steady_pitch)
from hypnomix.create.params import Param

PARAMS = {
    "root": Param("", kind="str", help="the clip's pitch as a note name (A3, C#4) or a MIDI number (default: measured)"),
    "clip_kind": Param("instrument", kind="choice", choices=("instrument", "voice", "hit"),
                       help="what the clip is: a voice keeps its vowel colour when shifted far; a hit is not pitched"),
    "mode": Param("auto", kind="choice", choices=("auto", "sustain", "oneshot"),
                  help="sustain loops a steady stretch for as long as a note lasts; oneshot plays the clip once through"),
    "attack_ms": Param(5.0, 0.0, 500.0, 1.0, "float", "fade-in of every note (at least 1.5 ms is always applied)", unit="ms"),
    "release_ms": Param(120.0, 5.0, 5000.0, 5.0, "float", "fade-out after a note ends", unit="ms"),
    "vel_range_db": Param(18.0, 0.0, 40.0, 1.0, "float", "how much quieter velocity 1 is than velocity 127", unit="dB"),
    "round_robin": Param(1, 1, 8, 1, "int", "how many different start points a repeated note chooses from (1 = always the same)"),
    "rr_ms": Param(15.0, 1.0, 200.0, 1.0, "float", "how far apart the round-robin start points are", unit="ms"),
    "resample_max": Param(3.0, 0.0, 12.0, 0.5, "float", "the biggest interval made by resampling alone", unit="semitones"),
    "loop_ms": Param(400.0, 100.0, 2000.0, 50.0, "float", "the longest steady stretch to look for", unit="ms"),
    "xfade_ms": Param(40.0, 5.0, 200.0, 5.0, "float", "the crossfade where the loop joins", unit="ms"),
    "transpose": Param(0, -48, 48, 1, "int", "move the whole part by this many semitones", unit="semitones"),
    "repitch": Param(True, kind="bool", help="re-pitch each note to its MIDI note (off: every note plays the clip as it is)"),
    "only_pitch": Param(-1, -1, 127, 1, "int", "play only the notes of this MIDI pitch (-1 = all); for a drum part"),
    "tuning_cents": Param(0.0, -100.0, 100.0, 1.0, "float", "how far the song's tuning sits from A = 440 Hz", unit="cents"),
    "track": Param("", kind="str", help="which track of the .mid file: its number (1, 2...) or part of its name (default: all)"),
    "bars": Param("", kind="str", help="use only these bars of the clip file, as 5-8 or 5 (needs --sheet)"),
    "length": Param(0.0, 0.0, 3600.0, 0.5, "float", "output length in seconds (0 = the part plus its last release)", unit="s"),
    "to_song_end": Param(False, kind="bool", help="make the output as long as the song (needs --sheet)"),
    "rate": Param(0, 0, 192000, 1, "int", "sample rate to make (0 = the clip's own)", unit="Hz"),
}

MIN_FADE_SEC = 0.0015
ONE_SHOT_TAIL_SEC = 0.005
STEADY_DB = 3.0               # the most the level may change across a loop's steady stretch
MAX_CLIP_SEC = 60.0
SILENT_OUT = 1e-6             # an output whose loudest sample is under this holds no audible note


# ---------------------------------------------------------------- reading names and numbers
def parse_root(text):
    """'A3' -> 57.0, 'C#4' -> 61.0, '60' -> 60.0 (a MIDI pitch, as a float)."""
    s = str(text).strip()
    if not s:
        return None
    try:
        x = float(s)
        if 0 <= x <= 127:
            return x
    except ValueError:
        pass
    try:
        return float(N.midi_pitch(s))
    except (ValueError, IndexError):
        raise CreateError(f"can't read --root {text!r}: write a note name such as A3 or C#4, or a MIDI number 0-127")


def note_text(midi):
    n = int(round(midi))
    cents = int(round((midi - n) * 100.0))
    return f"{N.pitch_name(n)} {cents:+d} cents" if cents else f"{N.pitch_name(n)} exactly"


# ---------------------------------------------------------------- finding a steady stretch
def _frames_db(mono, hop):
    n = len(mono) // hop
    if n < 1:
        return np.zeros(0)
    r = np.sqrt(np.mean(mono[:n * hop].astype(np.float64).reshape(n, hop) ** 2, axis=1))
    return 20.0 * np.log10(r + 1e-9)


def _band_flux(mono, hop, n_frames):
    """Frame to frame change of the tone (a 24-band log spectrum, 10 ms apart), in dB."""
    win = 1024
    pad = np.concatenate([np.zeros(win // 2), mono.astype(np.float64), np.zeros(win)])
    idx = (np.arange(n_frames)[:, None] * hop) + np.arange(win)[None, :]
    spec = np.abs(np.fft.rfft(pad[idx] * np.hanning(win)[None, :], axis=1)) ** 2
    edges = np.unique(np.round(np.geomspace(2, spec.shape[1] - 1, 25)).astype(int))
    bands = np.stack([spec[:, a:b].sum(axis=1) for a, b in zip(edges[:-1], edges[1:])], axis=1)
    lg = 10.0 * np.log10(bands + 1e-12)
    return np.concatenate([[0.0], np.mean(np.abs(np.diff(lg, axis=0)), axis=1)])


def find_steady(mono, sr, loop_ms, min_ms=100.0, xfade_ms=40.0):
    """The steadiest stretch after the attack: (start sample, length samples, level change dB, ok) or None.
    Tries windows of loop_ms, half of it and a quarter of it (not under min_ms) and keeps the first that is steady: its
    level changes by at most 3 dB, sits within 30 dB of the peak, and its tone barely moves. The stretch starts at least one
    crossfade after the attack, so the sound the loop is crossfaded into is steady too."""
    hop = int(0.01 * sr)
    db = _frames_db(mono, hop)
    nfr = len(db)
    if nfr < 12:
        return None
    pk = float(db.max())
    flux = _band_flux(mono, hop, nfr)
    first = int(np.argmax(db >= pk - 3.0)) + 2 + int(math.ceil(xfade_ms / 10.0))
    best = None
    for w_ms in (loop_ms, loop_ms / 2.0, loop_ms / 4.0):
        if w_ms < min_ms:
            continue
        nw = int(round(w_ms / 10.0))
        if first + nw > nfr:
            continue
        found = None
        for i in range(first, nfr - nw + 1):
            seg = db[i:i + nw]
            if seg.min() < pk - 30.0:
                continue
            change = abs(float(seg[-1] - seg[0]))
            score = float(np.mean(flux[i + 1:i + nw])) + 0.5 * float(np.std(seg)) + 0.3 * change + 0.002 * i
            if i + nw > nfr - 5:                      # not the very end of the clip, where it is about to fade
                score += 1.0
            if best is None or score < best[0]:
                best = (score, i * hop, nw * hop, change)
            if change <= STEADY_DB and (found is None or score < found[0]):
                found = (score, i * hop, nw * hop, change)
        if found is not None:
            return found[1], found[2], found[3], True
    if best is None:
        return None
    return best[1], best[2], best[3], False


def _corr(a, b):
    na, nb = float(np.dot(a, a)), float(np.dot(b, b))
    return float(np.dot(a, b) / math.sqrt(na * nb)) if na > 1e-18 and nb > 1e-18 else 0.0


def make_loop(y, sr, start, width, period, xfade_ms):
    """A seamless loop out of y (samples, channels): (buffer, L0, Ll, X, corr). The buffer holds everything before the loop,
    then the loop body, then its first 8 samples again (so a read at the join needs no special case). The loop is a whole
    number of periods long (best of the lengths round about it, by how well its two ends match), and its last X samples are
    crossfaded into the sound that came just before its start, so playing round the loop is continuous.
    The crossfade is amplitude-complementary when the two stretches are in phase (a pitched, periodic sound) and equal-power
    when they are not (noise)."""
    n = len(y)
    mono = y.mean(axis=1)
    X = int(min(xfade_ms / 1000.0 * sr, width // 3))
    X = max(X, 16)
    L0 = max(int(start), X)
    if period:
        m = max(1, int(round(width / period)))
        guess = m * period
        r = max(3, int(0.25 * period))
        cands = [c for c in range(int(round(guess)) - r, int(round(guess)) + r + 1) if c >= 2 * X and L0 + c <= n]
    else:
        cands = [c for c in (width,) if L0 + c <= n]
    if not cands:
        c = min(width, n - L0)
        cands = [c]
    best, best_c = -2.0, cands[0]
    for c in cands:
        a = mono[L0 - X:L0]
        b = mono[L0 + c - X:L0 + c]
        k = _corr(a, b)
        if k > best:
            best, best_c = k, c
    Ll = int(best_c)
    X = min(X, Ll // 2)
    ramp = (np.arange(X) + 0.5) / X
    if best > 0.7:
        fi, fo = ramp, 1.0 - ramp
    else:
        fi, fo = np.sin(0.5 * np.pi * ramp), np.cos(0.5 * np.pi * ramp)
    body = y[L0:L0 + Ll].astype(np.float64).copy()
    body[Ll - X:] = y[L0 + Ll - X:L0 + Ll] * fo[:, None] + y[L0 - X:L0] * fi[:, None]
    buf = np.concatenate([y[:L0].astype(np.float64), body, body[:8]]).astype(np.float32)
    return buf, L0, Ll, X, best


# ---------------------------------------------------------------- the instrument
class Layer:
    """The clip (or the clip shifted by an anchor interval) ready to read: a buffer, the pitch it sounds at, and its loop."""

    def __init__(self, buf, root, loop=None):
        self.buf, self.root, self.loop = buf, float(root), loop      # loop = (L0, Ll) or None


class Instrument:
    """A clip made playable. Build it with Instrument(clip, sr, values); describe() says what was found."""

    def __init__(self, clip, sr, values):
        v = values
        y = np.asarray(clip, np.float32)
        if y.ndim == 1:
            y = y[:, None]
        if len(y) < 256:
            raise CreateError("the clip is shorter than 256 samples: there is nothing to build an instrument from")
        if len(y) > MAX_CLIP_SEC * sr:
            raise CreateError(f"the clip is {len(y) / sr:.0f} s long: a sampler clip should be a short sound (under {MAX_CLIP_SEC:.0f} s)")
        self.sr, self.v = int(sr), v
        mono = y.mean(axis=1)
        top = float(np.max(np.abs(mono)))
        if top < 1e-5:
            raise CreateError("the clip is silent: there is nothing to build an instrument from")
        lead = int(np.argmax(np.abs(mono) > top * 10 ** (-50 / 20.0)))
        lead = max(0, lead - int(0.001 * sr))
        self.lead_ms = lead / sr * 1000.0
        y = np.ascontiguousarray(y[lead:])
        mono = y.mean(axis=1)
        self.y = y
        self.notes = []
        # pitch
        self.pitched, self.root_midi, self.why = False, 60.0, ""
        given = parse_root(v["root"])
        if v["clip_kind"] == "hit":
            self.why = "a hit is not pitched"
        else:
            midi, why = steady_pitch(y, sr, 40.0, 1500.0, max_sec=30.0)
            self.why = why
            if midi is not None:
                self.pitched, self.root_midi = True, midi
        self.root_given = given is not None
        if given is not None:
            self.root_midi = given
            self.pitched = self.pitched or v["clip_kind"] != "hit"
        elif not self.pitched:
            self.notes.append(f"the clip has no steady pitch ({self.why}), so it plays from middle C: give --root to say what note it is")
        self.period = sr / (440.0 * 2.0 ** ((self.root_midi - 69.0) / 12.0)) if self.pitched else None
        # sustain or one shot
        steady = find_steady(mono, sr, v["loop_ms"], xfade_ms=v["xfade_ms"])
        want = v["mode"]
        if want == "auto":
            want = "sustain" if (steady is not None and steady[3] and v["clip_kind"] != "hit") else "oneshot"
        self.mode, self.steady = want, steady
        self.loop_info = None
        if self.mode == "sustain":
            if steady is None:
                self.notes.append("the clip is too short to hold a steady stretch, so it plays once through")
                self.mode = "oneshot"
            else:
                if not steady[3]:
                    self.notes.append(f"no stretch is really steady (the best one changes by {steady[2]:.1f} dB): the loop may be audible")
        self.layers = {}
        if self.mode == "sustain":
            self.layers[0] = self._layer(0)
            L = self.layers[0].loop
            self.loop_info = {"start_s": L[0] / sr, "length_s": L[1] / sr, "crossfade_ms": L[2] / sr * 1000.0, "match": L[3],
                              "periods": (L[1] / self.period) if self.period else None}
        else:
            self.layers[0] = Layer(y, self.root_midi, None)

    def _layer(self, anchor):
        """The layer shifted by `anchor` semitones (0 = the clip itself)."""
        sr, v = self.sr, self.v
        y = self.y if anchor == 0 else audio.pitch_shift(self.y, sr, float(anchor), keep_formant=True).astype(np.float32)
        root = self.root_midi + anchor
        if self.mode != "sustain":
            return Layer(y, root, None)
        period = sr / (440.0 * 2.0 ** ((root - 69.0) / 12.0)) if self.pitched else None
        s, w = self.steady[0], self.steady[1]
        buf, L0, Ll, X, corr = make_loop(y, sr, s, w, period, v["xfade_ms"])
        lay = Layer(buf, root, (L0, Ll, X, corr))
        return lay

    def layer_for(self, interval):
        """(layer, remaining interval in semitones) for a note `interval` semitones from the clip's pitch."""
        v = self.v
        if v["clip_kind"] != "voice" or abs(interval) <= v["resample_max"] + 1e-9:
            return self.layers[0], interval
        step = max(1.0, 2.0 * v["resample_max"])
        anchor = int(round(interval / step) * step) if v["resample_max"] >= 0.5 else int(round(interval))
        if anchor not in self.layers:
            self.layers[anchor] = self._layer(anchor)
        return self.layers[anchor], interval - anchor

    def describe(self):
        d = [f"Clip: {len(self.y) / self.sr:.2f} s, {self.y.shape[1]} channel{'s' if self.y.shape[1] != 1 else ''}, {self.sr} Hz"
             + (f" (silence of {self.lead_ms:.0f} ms at the start taken off, so notes sound on time)" if self.lead_ms > 2 else "")]
        if self.root_given:
            d.append(f"Pitch: {note_text(self.root_midi)} ({'the note you gave' if abs(self.root_midi - round(self.root_midi)) < 1e-9 else 'given'})")
        elif self.pitched:
            f = 440.0 * 2.0 ** ((self.root_midi - 69.0) / 12.0)
            d.append(f"Pitch: {note_text(self.root_midi)}, {f:.1f} Hz ({self.why}); every note is made exactly in tune")
        else:
            d.append(f"Pitch: none found ({self.why}); plays from {N.pitch_name(int(round(self.root_midi)))}")
        if self.mode == "sustain":
            li = self.loop_info
            d.append(f"Sustain: loops {li['start_s']:.3f} s to {li['start_s'] + li['length_s']:.3f} s"
                     + (f" ({li['periods']:.0f} periods)" if li["periods"] else "")
                     + f", crossfade {li['crossfade_ms']:.0f} ms, ends match {li['match']:.2f}")
        else:
            d.append("One shot: the clip plays once through, whatever the note length")
        d += [f"Note: {n}" for n in self.notes]
        return d

    def as_json(self):
        return {"seconds": len(self.y) / self.sr, "sample_rate": self.sr, "channels": int(self.y.shape[1]), "pitched": self.pitched,
                "root_midi": round(float(self.root_midi), 3), "root_given": self.root_given, "pitch_found": self.why,
                "mode": self.mode, "clip_kind": self.v["clip_kind"], "loop": self.loop_info, "leading_silence_ms": round(self.lead_ms, 2),
                "notes": list(self.notes)}


# ---------------------------------------------------------------- what a drum part needs
def drum_defaults(v, parts):
    """Settle the defaults for a drum part, in place on `v` (the resolved settings); returns plain sentences to say or warn.

    A drum part's note numbers say WHICH drum, not which pitch, so re-pitching them would play a kick two octaves down and
    four times as long. When every track of the part is a drum track, re-pitching is switched off and the clip plays once
    through, unless the person set --repitch or --mode themselves. `parts` is a list of notes.Part (or []).
    A hit clip on a part that is not a drum part keeps re-pitching (a pitched hit is a real use) but is said once."""
    said = []
    drums = [bool(p.is_drum) for p in parts]
    all_drums = bool(parts) and all(drums)
    if all_drums:
        changed = []
        if "repitch" not in v.given and v["repitch"]:
            v["repitch"] = False
            changed.append("its notes are not re-pitched")
        if "mode" not in v.given and v["mode"] != "oneshot":
            v["mode"] = "oneshot"
            changed.append("the clip plays once through whatever the note length")
        if changed:
            said.append("This is a drum part: " + " and ".join(changed) + " (--repitch or --mode sustain change that).")
        if v["repitch"] and "repitch" in v.given:
            said.append("This is a drum part and you asked for re-pitching: note numbers on a drum part say which drum, "
                        "so a kick will play far down and long.")
    elif any(drums):
        said.append("The file mixes drum tracks and pitched tracks, and one clip plays them all the same way: pick one kind "
                    "with --track.")
    elif v["clip_kind"] == "hit" and v["repitch"] and "repitch" not in v.given:
        said.append("The clip is a hit, so each note plays it re-pitched from middle C like a tape (higher is shorter, "
                    "lower is longer): give --root to say what note it is, or --no-repitch to play it as it is.")
    return said


# ---------------------------------------------------------------- playing notes
def _read(layer, q):
    """Cubic read of the layer at float positions q (in clip samples): round the loop if it has one."""
    buf = layer.buf
    if layer.loop is not None:
        L0, Ll = layer.loop[0], layer.loop[1]
        q = np.where(q >= L0, L0 + np.mod(q - L0, float(Ll)), q)
    return audio.frac_read(buf, q)


def render_notes(inst, notes, timemap, sr, values, seed=1, take=1, n_out=None):
    """Play `notes` (a list of notes.Note, in beats) on the instrument. Returns (float32 stereo array, info).

    Each note starts at timemap.sec(start_beat) (a fractional sample: nothing is rounded to the grid) and lasts until
    timemap.sec(end_beat). n_out is the exact length in samples; None means the part plus its last release.
    info["notes"] counts the notes that start inside the output; info["after_end"] those that start after it (not played);
    info["played"] lists the first kind; info["silent"] is True when nothing audible was made.
    The whole result is turned down by ONE gain if its true peak would pass -1 dBTP; nothing is limited."""
    v = values
    g = R.rng(seed, take, 0, "sampler")
    rr = int(v["round_robin"])
    rr_samples = v["rr_ms"] / 1000.0 * sr
    att = max(v["attack_ms"] / 1000.0, MIN_FADE_SEC) * sr
    rel = v["release_ms"] / 1000.0 * sr
    cur = {}
    plan = []                      # (start sample, note length in samples, note, layer, speed, skip samples, samples it sounds for)
    for nt in sorted(notes, key=lambda n: (n.start_beat, n.pitch)):
        if v["only_pitch"] >= 0 and nt.pitch != v["only_pitch"]:
            continue
        target = nt.pitch + v["transpose"] + v["tuning_cents"] / 100.0
        if v["repitch"]:
            layer, rest = inst.layer_for(target - inst.root_midi)
            r = 2.0 ** (rest / 12.0)
        else:
            layer, r = inst.layers[0], 1.0
        skip = 0.0
        if rr > 1:
            prev = cur.get(nt.pitch)
            k = int(g.integers(0, rr - 1)) if prev is not None else int(g.integers(0, rr))
            if prev is not None and k >= prev:
                k += 1
            cur[nt.pitch] = k
            skip = k * rr_samples
        t0 = float(timemap.sec(nt.start_beat)) * sr
        dur = max((float(timemap.sec(nt.start_beat + nt.length_beat)) - float(timemap.sec(nt.start_beat))) * sr, 1.0)
        sounds = (dur + rel) if layer.loop is not None else max((len(layer.buf) - 1 - skip) / r, 1.0)
        plan.append((t0, dur, nt, layer, r, skip, sounds))
    if n_out is None:
        n_out = int(math.ceil(max(p[0] + p[6] for p in plan))) + 1 if plan else 1
    out = np.zeros((n_out, 2))
    cut = False
    played = []                    # the notes that start inside the output (a note after its end makes no sound)
    for t0, dur, nt, layer, r, skip, sounds in plan:
        i0 = int(math.floor(t0))
        f = t0 - i0
        m = int(math.ceil(sounds)) + 2
        if i0 >= n_out or i0 + m < 0:
            continue
        played.append(nt)
        k = np.arange(max(0, -i0), min(m, n_out - i0))
        if i0 + m > n_out + 2:
            cut = True
        tau = k - f
        ok = (tau >= 0.0) & (tau < sounds)
        x = _read(layer, skip + r * tau)
        if x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        env = np.sin(0.5 * np.pi * np.minimum(1.0, tau / att))
        if layer.loop is not None:
            env = env * np.cos(0.5 * np.pi * np.clip((tau - dur) / rel, 0.0, 1.0))
        else:
            env = env * np.sin(0.5 * np.pi * np.clip((sounds - tau) / (ONE_SHOT_TAIL_SEC * sr), 0.0, 1.0))
        gain = 10.0 ** (-(127 - nt.vel) / 126.0 * v["vel_range_db"] / 20.0)
        out[i0 + k[0]:i0 + k[-1] + 1] += x[:, :2] * (env * gain * ok)[:, None]
    fade_end = 0
    if cut:                                                    # a note was cut by the end of the output: no click
        fade_end = min(n_out, int(0.01 * sr))
        out[n_out - fade_end:] *= np.cos(0.5 * np.pi * ((np.arange(fade_end) + 0.5) / fade_end))[:, None]
    y = out.astype(np.float32)
    tp = audio.true_peak_db(y, sr)
    down_db = 0.0
    if tp > -1.0:
        down_db = -1.0 - tp - 0.02
        y = (y * np.float32(10 ** (down_db / 20.0))).astype(np.float32)
    info = {"notes": len(played), "after_end": len(plan) - len(played), "played": played,
            "silent": bool(not len(played) or float(np.max(np.abs(y))) < SILENT_OUT),
            "true_peak_db": float(audio.true_peak_db(y, sr)), "turned_down_db": float(down_db),
            "truncated": bool(cut), "layers": sorted(inst.layers)}
    return y, info


def play_part(part, clip, sr, timemap, values=None, seed=1, take=1, n_out=None):
    """The simple call for other tools: play a notes.Part (or a list of Note) on `clip` (samples, channels) at sample rate sr.
    `values` is a dict of PARAMS overrides. Returns (audio float32 stereo, info)."""
    v = P.from_dict(values or {}, PARAMS)
    if hasattr(part, "is_drum"):
        drum_defaults(v, [part])
    inst = Instrument(clip, sr, v)
    notes = part.notes if hasattr(part, "notes") else list(part)
    y, info = render_notes(inst, notes, timemap, sr, v, seed, take, n_out)
    info["instrument"] = inst.as_json()
    return y, info


# ---------------------------------------------------------------- the command
def _pick_notes(parts, track):
    if not parts:
        raise CreateError("the MIDI file holds no notes")
    chosen = parts
    if track:
        if str(track).strip().isdigit():
            i = int(track) - 1
            if not 0 <= i < len(parts):
                raise CreateError(f"--track {track}: the file has {len(parts)} track{'s' if len(parts) != 1 else ''} with notes "
                                  f"({', '.join(p.name or '?' for p in parts)})")
            chosen = [parts[i]]
        else:
            chosen = [p for p in parts if str(track).lower() in (p.name or "").lower()]
            if not chosen:
                raise CreateError(f"--track {track!r}: no track of the file has that in its name "
                                  f"({', '.join(p.name or '?' for p in parts)})")
    notes = [n for p in chosen for n in p.notes]
    return chosen, notes


def main(argv=None):
    ap = O.parser("sampler", __doc__, PARAMS, None, takes=1)
    ap.add_argument("clip", metavar="CLIP", help="the short audio clip to make an instrument from")
    ap.add_argument("--midi", default=None, metavar="FILE.mid", help="the part to play on it (from part, drums, or any .mid file)")
    a = ap.parse_args(argv)
    v = P.resolve(a, PARAMS)
    run = O.Run.from_args("sampler", a, v)
    need = [n for n, on in (("--bars", bool(v["bars"])), ("--to-song-end", v["to_song_end"]), ("--lock", bool(run.lock))) if on]
    if need and not a.sheet:
        raise CreateError(f"{' and '.join(need)} need{'s' if len(need) == 1 else ''} the song's lead sheet: give --sheet PATH")
    if run.lock and not a.midi:
        raise CreateError("--lock keeps bars of an earlier rendering of a part: give the part with --midi")
    sheet = run.load_sheet(required=False, need_chords=False)
    song = Song(sheet) if sheet else None
    say_clipped(run, v)
    path = Path(a.clip).expanduser()
    y, sr = audio.load(path, v["rate"] or None)
    title = path.name
    if v["bars"]:
        b0, b1 = parse_bars(v["bars"])
        run.check_bars([b0, b1], what="--bars")
        s0, s1 = audio.bars_to_samples(song.tm, b0, b1, sr, n_bars=song.n_bars)
        if s0 >= len(y):
            raise CreateError(f"bars {b0}-{b1} start at {s0 / sr:.1f} s but {path.name} is only {len(y) / sr:.1f} s long")
        y = y[s0:min(s1, len(y))]
        title += f", bars {b0}-{b1}"
    chosen, notes, mid_tm, meter, drum_lines = [], [], None, None, []
    if a.midi:                                  # read the part first: a drum part changes how the clip is played
        parts, mid_tm, meter = smf.read_smf(a.midi)
        chosen, notes = _pick_notes(parts, v["track"])
        drum_lines = drum_defaults(v, chosen)
    inst = Instrument(y, sr, v)
    for line in inst.describe():
        run.say(line)
    run.title(title)
    if not a.midi:
        run.say("No part given (--midi FILE.mid): this is what was found in the clip.")
        if run.writing:
            run.write_json("instrument.json", inst.as_json())
        run.finish({"instrument": inst.as_json(), "clipped": list(v.clipped)})
        return 0
    for note in getattr(mid_tm, "notes", []):
        run.warn(note)
    tm = song.tm if song else mid_tm
    run.say(f"Part: {len(notes)} notes from {', '.join(p.name or 'a track' for p in chosen)}, pitches "
            f"{N.pitch_name(min(n.pitch for n in notes))} to {N.pitch_name(max(n.pitch for n in notes))}"
            + (f", placed through the song's tempo map" if song else ", placed through the tempo in the .mid file"))
    for line in drum_lines:
        run.say(line)
    if v["only_pitch"] >= 0:
        left = [n for n in notes if n.pitch == v["only_pitch"]]
        if not left:
            raise CreateError(f"the part has no notes of pitch {v['only_pitch']} ({N.pitch_name(v['only_pitch'])})")
        run.say(f"Only pitch {v['only_pitch']} ({N.pitch_name(v['only_pitch'])}) is played: {len(left)} notes.")
        notes = left
    elif drum_lines and not v["repitch"] and len({n.pitch for n in notes}) > 1 and all(p.is_drum for p in chosen):
        run.say(f"The part has {len({n.pitch for n in notes})} different drum pitches and the one clip plays for all of them: "
                f"--only-pitch N plays just one drum.")
    if v["clip_kind"] == "voice" and any(abs(n.pitch + v["transpose"] - inst.root_midi) > v["resample_max"] for n in notes):
        run.say(audio.engine_note())
    if v["round_robin"] == 1 and run.takes > 1:
        run.warn("the takes will be identical: they differ only through --round-robin (set it to 2 or more)")
    n_out = None
    if v["length"] > 0:
        n_out = int(round(v["length"] * sr))
    elif v["to_song_end"]:
        n_out = int(round(float(song.tm.sec(S_total(sheet))) * sr))
    lock_prev, spans = None, []
    infos = []
    for take in run.take_numbers():
        yo, info = render_notes(inst, notes, tm, sr, v, run.seed, take, n_out)
        if run.lock:
            if lock_prev is None:
                lock_prev = previous_audio(run, sr, len(yo))
                spans = merge_spans([bars_span(song, b, b, 0.0, len(yo), sr) for b in run.lock])
            yo = keep_locked_spans(yo, lock_prev, spans, sr)
            tp = audio.true_peak_db(yo, sr)
            if tp > -1.0:
                yo = (yo * np.float32(10 ** ((-1.0 - tp - 0.02) / 20.0))).astype(np.float32)
                info["true_peak_db"] = float(audio.true_peak_db(yo, sr))
        line = (f"take {take}: {info['notes']} notes, {len(yo) / sr:.3f} s, true peak {info['true_peak_db']:.1f} dBTP"
                + (f" (turned down {-info['turned_down_db']:.1f} dB to stay under -1)" if info["turned_down_db"] else "")
                + (", the last notes were cut by the end of the output with a short fade" if info["truncated"] else ""))
        if info["after_end"]:
            line += (f"\n         {info['after_end']} more note{'s' if info['after_end'] != 1 else ''} start after the end of the "
                     f"output ({len(yo) / sr:.1f} s) and are not played")
        run.say(line)
        if info["silent"]:
            run.warn(f"take {take} is silent: " + (f"no note starts inside the {len(yo) / sr:.1f} s of output (the part runs on "
                     f"to {part_end_sec(notes, tm):.1f} s): lengthen it with --length or --to-song-end" if not info["notes"]
                     else "the notes that start inside the output made no sound"))
        played = [n for n in info["played"]]
        run.write_wav(f"take-{take}.wav", yo, sr, take=take, notes=info["notes"])
        if len(chosen) == 1:                                    # one track: it keeps its name, role and drum flag
            part = N.Part(chosen[0].name or "Sampler part", chosen[0].role or "keys", [n.copy() for n in played], dict(chosen[0].meta))
        else:
            part = N.Part("Sampler part", "keys", [n.copy() for n in played], {})
        run.write_mid(f"take-{take}.mid", [part], tm, take=take, meter=meter)
        infos.append({"take": take, "notes": info["notes"], "seconds": round(len(yo) / sr, 4), "true_peak_db": round(info["true_peak_db"], 2)})
    if run.writing:
        run.write_json("instrument.json", inst.as_json())
    if run.lock:
        run.say(f"Bars kept from the earlier take: {O._ranges(run.lock)} (copied exactly).")
    run.say("Checked by measurement: pitches, times, length, true peak. Nothing here was judged by ear.")
    run.finish({"takes_info": infos, "instrument": inst.as_json(), "sample_rate": sr, "clipped": list(v.clipped)})
    return 0


def part_end_sec(notes, tm):
    """The second the last note of the part ends."""
    return float(tm.sec(max(n.end for n in notes))) if notes else 0.0


def S_total(sheet):
    from hypnomix.create import sheet as S
    return S.total_beats(sheet)


if __name__ == "__main__":
    sys.exit(main())
