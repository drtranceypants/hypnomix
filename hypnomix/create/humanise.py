"""hypnomix humanise: give a part made by rule the feel measured from your own song.

    hypnomix humanise part.mid --sheet sheet.json                    # print what would change, write nothing
    hypnomix humanise part.mid --sheet sheet.json --out takes        # write takes/humanise-1/take-1.mid and a change log
    hypnomix humanise drums.mid --profile feel.json --feel 1 --takes 4 --seed 3
    hypnomix humanise bass.mid --sheet sheet.json --role keys        # use the keys' feel for this bass part

WHAT IT DOES. For every note it adds, to the start, three small things taken from how YOUR players sat in the recording
(`hypnomix feel` measures them and writes them into the sheet, or into a feel.json that --profile reads):
  1. swing: the notes are pulled onto the song's swing (where its off-beat eighth falls), by the amount you ask. An instrument
     with a measured swing of its own keeps it; one nobody measured takes the SONG's swing (the one the sheet's feel holds, so a part
     for a song whose drums swing is not left straight), and its habit and jitter stay at the stated defaults;
  2. the habit: the measured offset of that instrument at that slot of the beat (the snare 8 ms behind, the hats 4 ms
     ahead...), times the amount you ask;
  3. a little white jitter: independent random draws (never a smooth wander, never drift), with a standard deviation that is
     a share of the song's own looseness for that instrument, and never more than 8 ms. The notes of a chord (notes that start
     together) get ONE draw and move together: a chord is not smeared into a strum.
Velocities keep your part's own level and accents. Each note is scaled by the measured accent of its slot (the instrument's
velocity there over its own average: 1.3 is an accent, 0.6 a ghost) and by how hard the section plays (the sheet's energy, taken
against the average of the part itself), with a little spread. So a ghost note stays a ghost note and a backbeat stays a
backbeat. Where a slot was never measured (too few hits) the note keeps its own velocity there, and a loudness read from audio
is only ever used for its shape, never as a velocity. Note lengths are kept; a pitched note that now overlaps the next of its
pitch is cut where that one starts. A drum part is split by the drum note (kick, snare, hat, other); a pitched part uses its
own role (bass, keys, pad, lead, voice) or --role.

OPTIONS (the same numbers in the app and the Assistant)
  --feel X      the master amount, 0 to 1.5 (default 0.7): 0 changes nothing at all, 1 gives the measured feel. Above 1 the swing
                and the habit are exaggerated further; the jitter and the velocity change stop growing at 1.
  --swing X     how much of the song's swing to apply on top of that (0 to 1.5, default 1): 0 leaves the notes straight, 1 puts the
                off-beat eighth where the song's does (times --feel), more exaggerates it (never past a swing of 0.8)
  --jitter X    the share of the song's own scatter to add as jitter (0 to 1, default 0.6; it can never exceed the song's own)
  --velocity X  how far velocities move to the measured pattern (0 to 1, default 1)
  --role NAME   use this instrument's feel for every note of the file
  --verbose     print every note's move in the report too (the same list --out writes to take-N-changes.txt)

THE INPUT is taken as sitting on the straight grid (the way the Workshop tools make parts); give --swing 0 for a part that is
already swung. WHERE NOTHING WAS MEASURED for an instrument, small stated defaults are used (every offset 0, the song's swing,
3 ms of jitter, a velocity spread of 8: straight when the song's swing is not known) and the report says so.

READS a MIDI file, --sheet (the song's tempo, bars, energies and measured feel) or --profile (a feel.json from `feel`). Notes
past the sheet's last bar are applied with the last bar's energy and the report says how many there are.
WRITES (only with --out DIR, as NEW files in DIR/humanise-N/): take-N.mid for each take and take-N-changes.txt (what moved by how
much, note by note), each with a .prov.json, and manifest.json. --lock 3,4 keeps those bars from the previous take. Same seed,
same notes; a different take or seed gives different jitter. NEVER quantises, never touches your own recorded parts or the input
file, never makes correlated drift, and makes no judgement of how it sounds: the change log is arithmetic, the listening is yours.
"""
import json
import math
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, feel as FEEL, out as O, params as P, rng as R, sheet as S, smf
from hypnomix.create.notes import BarGrid, Note, Part, deoverlap, sort_notes, keep_locked_bars

PARAMS = {
    "feel": P.Param(0.7, 0.0, 1.5, 0.05, "float", "the master amount: 0 changes nothing, 1 is the song's measured feel, more exaggerates the swing and the habit (jitter and velocity stop growing at 1)"),
    "swing": P.Param(1.0, 0.0, 1.5, 0.05, "float", "how much of the song's swing to apply (times --feel)"),
    "jitter": P.Param(0.6, 0.0, 1.0, 0.05, "float", "the share of the song's own scatter to add as white jitter (never more than its own, at most 8 ms)"),
    "velocity": P.Param(1.0, 0.0, 1.0, 0.05, "float", "how far velocities move to the measured accent pattern (times --feel, up to 1)"),
    "role": P.Param("", kind="str", help="use this instrument's measured feel for every note (kick, snare, hat, bass, keys, ...); "
                                          "empty finds it from each note"),
}
PRESETS = {
    "gentle": {"feel": 0.5, "jitter": 0.3, "velocity": 0.5, "_desc": "half the measured feel, little jitter, a light touch on velocity"},
    "measured": {"feel": 1.0, "jitter": 0.6, "velocity": 1.0, "_desc": "the song's feel as measured, with some jitter"},
    "loose": {"feel": 1.2, "jitter": 1.0, "velocity": 1.0, "_desc": "a looser player than the song: the feel a little exaggerated, the song's full jitter"},
}
DEFAULT_AMOUNTS = {"feel": 0.7, "swing": 1.0, "jitter": 0.6, "velocity": 1.0, "role": ""}
SD_CAP_MS = FEEL.SD_CAP_MS
DEFAULT_ENERGY_SLOPE = 0.5          # velocity change per 1.0 of section energy, as a share of the velocity, where none was measured


# ================================================================ reading the profile
class Profile:
    """The feel a tool applies: roles' feel dicts, how hard each bar plays, and where it came from."""

    def __init__(self, roles, source, energies=None, mean_energy=0.5, kinds=None, swing=0.5):
        self.roles, self.source = roles or {}, source
        self.energies = energies
        self.mean_energy = mean_energy
        self.kinds = kinds
        self.swing = float(swing)                  # the song's own swing: what an instrument nobody measured is played with

    def role(self, name):
        """(role_feel, measured). Unmeasured roles get the stated defaults."""
        r = self.roles.get(name)
        if r and r.get("n", 0) > 0:
            return r, True
        d = FEEL.defaults(name)
        return d, False

    def role_swing(self, name):
        """Where this instrument's off-beat eighth falls: its own measured swing, else the song's (an unmeasured instrument in a
        song that swings still swings; its offsets and jitter stay at the stated defaults)."""
        r, measured = self.role(name)
        return float(r.get("swing", 0.5)) if measured else self.swing

    def jitter_cap_ms(self, name):
        r, measured = self.role(name)
        return float(r.get("jitter_ms", S.DEFAULT_JITTER_MS)) if measured else S.DEFAULT_JITTER_MS

    def kind(self, bar):
        """The sheet's grid kind of a bar ("16", "8t", "16t", "mixed"); "16" when there is no sheet."""
        if not self.kinds:
            return "16"
        return self.kinds[min(max(bar, 1), len(self.kinds)) - 1]

    def energy(self, bar):
        if not self.energies:
            return None
        return float(self.energies[min(max(bar, 1), len(self.energies)) - 1])


def profile_of(source):
    """A Profile from a lead sheet (dict with bars), a feel.json (dict with "feel"), a feel dict (with "roles"), or None
    (every instrument then uses the stated defaults)."""
    if source is None:
        return Profile({}, "the stated defaults")
    if isinstance(source, Profile):
        return source
    if not isinstance(source, dict):
        raise CreateError("the feel profile must be a lead sheet, a feel.json or a feel dictionary")
    if isinstance(source.get("bars"), list):
        en = [float(b.get("energy", 0.5)) for b in source["bars"]]
        kinds = [b.get("grid", "16") for b in source["bars"]]
        return Profile((source.get("feel") or {}).get("roles") or {}, "the lead sheet", en, float(np.mean(en)) if en else 0.5, kinds,
                       FEEL.song_swing(source.get("feel")))
    block = source.get("feel") if isinstance(source.get("feel"), dict) else source
    if "roles" not in block:
        raise CreateError("that file has no measured feel in it (run `hypnomix feel` first)")
    return Profile(block["roles"], "the feel profile", swing=FEEL.song_swing(block))


def _grid_and_map(sheet_or_profile, amounts, part):
    from hypnomix.create.timemap import TimeMap
    src = sheet_or_profile
    tm = amounts.get("timemap")
    grid = amounts.get("grid")
    if isinstance(src, dict) and isinstance(src.get("bars"), list):
        tm = tm or S.timemap(src)
        grid = grid or S.grid(src)
    if tm is None:
        tm = TimeMap.constant(float(amounts.get("bpm", 120.0)))
    if grid is None:
        bpb = amounts.get("beats_per_bar") or tm.beats_per_bar
        lens = [float(x) for x in bpb] if isinstance(bpb, (list, tuple, np.ndarray)) else None
        last = max([n.start_beat for n in part.notes] + [1.0])
        if lens:
            grid = BarGrid(lens, n_bars=int(math.ceil(last / min(lens))) + 2).follow_tempo(tm)
        else:
            grid = BarGrid(float(bpb), n_bars=int(math.ceil(last / float(bpb))) + 2).follow_tempo(tm)
    return tm, grid


def _amounts(amounts):
    a = dict(DEFAULT_AMOUNTS)
    for k, v in (amounts or {}).items():
        if k in DEFAULT_AMOUNTS or k in ("timemap", "grid", "bpm", "beats_per_bar", "take"):
            a[k] = v
    for k, lo, hi in (("feel", 0.0, 1.5), ("swing", 0.0, 1.5), ("jitter", 0.0, 1.0), ("velocity", 0.0, 1.0)):
        a[k] = float(min(hi, max(lo, float(a[k]))))
    a["role"] = str(a.get("role") or "")
    return a


# ================================================================ applying it
def _measured_slots(rf, tmpl):
    """Which slots of a role's velocity template were really measured (not filled in): those with at least `slot_min` hits where
    the feel says how many each slot had, else those holding a positive number."""
    n = len(tmpl)
    counts = rf.get("slot_n")
    if counts and len(counts) == n:
        need = max(1, int(rf.get("slot_min", 3)))
        return [counts[k] >= need and tmpl[k] > 0 for k in range(n)]
    return [tmpl[k] > 0 for k in range(n)]


def vel_ratio(rf, pos_in_bar):
    """(ratio, measured): the role's measured velocity at a position over the role's own mean velocity, so 1.0 is an average hit,
    1.4 an accent and 0.6 a ghost. A slot that was never measured gives 1.0 and measured False: the note keeps its own velocity there.
    Only the SHAPE of the habit is used, never its level (a template read from loudness is not a MIDI velocity)."""
    tmpl = rf.get("vel_template")
    if not tmpl:
        return 1.0, False
    n = len(tmpl)
    good = _measured_slots(rf, tmpl)
    if not any(good):
        return 1.0, False
    mean = float(rf.get("vel_mean") or 0.0)
    if mean <= 0:
        counts = rf.get("slot_n")
        if counts and len(counts) == n:
            w = np.array([counts[k] if good[k] else 0 for k in range(n)], float)
            mean = float(np.sum(w * np.array(tmpl, float)) / w.sum()) if w.sum() > 0 else 0.0
        if mean <= 0:
            mean = float(np.mean([tmpl[k] for k in range(n) if good[k]]))
    x = (float(pos_in_bar) % 1.0) * 12.0 if n == 12 else (float(pos_in_bar) * 4.0) % 16.0
    k = int(round(x)) % n
    if not good[k]:
        return 1.0, False
    return float(tmpl[k]) / mean, True


def _swingable(kind, p):
    """Swing is for notes on straight sixteenths. A bar the sheet marks as triplet already has its notes on triplet slots, and in a
    mixed bar only a note nearer a sixteenth than a triplet is swung."""
    if kind in ("8t", "16t"):
        return False
    if kind == "mixed":
        return abs(p - round(p * 4.0) / 4.0) <= abs(p - round(p * 3.0) / 3.0)
    return True


def _note_role(part, note, forced):
    if forced:
        return forced
    return FEEL.drum_role(note.pitch) if part.is_drum else FEEL.role_of_part(part)


def apply(part, sheet_or_profile=None, amounts=None, seed=1):
    """Give `part` (a notes.Part) the measured feel. Returns (new Part, log); the part given is not changed.

    sheet_or_profile  a lead sheet, a feel.json dict, a feel dict, or None (the stated defaults)
    amounts           {"feel": 0.7, "swing": 1.0, "jitter": 0.6, "velocity": 1.0, "role": ""} (any left out take the defaults above)
                      and optionally "take" (1), "timemap" (a TimeMap) and "grid" (a BarGrid) when the first argument is not a
                      sheet; without a tempo map 120 BPM is assumed ("bpm" changes it)
    seed              same seed, same notes. The jitter of each bar and instrument comes from its own stream (rng.rng(seed, take,
                      bar, role)), so changing one bar's stream never moves another's.

    log: {"role_feel": {role: "measured" | "default"}, "changes": [one dict per note: index, bar, beat_in_bar, pitch, role, ms,
         swing_ms, habit_ms, jitter_ms, vel_from, vel_to], "summary": {role: {...}}, "lines": [plain text], "amounts": {...}}"""
    a = _amounts(amounts)
    prof = profile_of(sheet_or_profile)
    take = int(a.get("take", 1) or 1)
    tm, grid = _grid_and_map(sheet_or_profile, a, part)
    master = a["feel"]
    sw_amt = master * a["swing"]
    jit_share = min(master, 1.0) * a["jitter"]
    vel_amt = min(master, 1.0) * a["velocity"]
    forced = a["role"].strip().lower()
    order = sorted(range(len(part.notes)), key=lambda i: (part.notes[i].start_beat, part.notes[i].pitch, i))
    roles = [_note_role(part, part.notes[i], forced) for i in range(len(part.notes))]
    bars = {}
    for i in order:
        n = part.notes[i]
        bar, bib = grid.locate(n.start_beat)
        bars.setdefault((bar, roles[i]), []).append((i, bib))
    jit = {}
    vjit = {}
    for (bar, role), items in bars.items():
        rf, measured = prof.role(role)
        sd = min(prof.jitter_cap_ms(role), SD_CAP_MS) * jit_share
        # one timing draw per distinct start: the notes of a chord (or a double hit) start together and move together
        keys = [int(round(part.notes[i].start_beat * 480)) for i, _ in items]
        distinct = sorted(set(keys))
        g = R.rng(seed, take, bar, role)
        draws = R.jitter_ms(g, len(distinct), sd, cap_ms=prof.jitter_cap_ms(role))
        by_key = {k: float(d) for k, d in zip(distinct, draws)}
        gv = R.rng(seed, take, bar, role + ":velocity")
        vsd = min(float(rf.get("vel_spread", 8.0)), 12.0) * 0.5 * vel_amt
        vd = gv.normal(0.0, 1.0, len(items)) * vsd if vsd > 0 else np.zeros(len(items))
        for (i, _), k, v in zip(items, keys, vd):
            jit[i], vjit[i] = by_key[k], float(v)
    # how hard each note's bar plays, relative to the average of the part's own notes of that instrument: the part keeps its overall
    # level and takes the section-to-section shape
    raw_e = {}
    for i, n in enumerate(part.notes):
        rf, measured = prof.role(roles[i])
        e = prof.energy(grid.locate(n.start_beat)[0])
        if measured and rf.get("vel_template") and e is not None:
            slope = float(rf.get("energy_slope", DEFAULT_ENERGY_SLOPE))
            ref = float(rf.get("energy_ref", prof.mean_energy))
            raw_e[i] = min(1.5, max(0.5, 1.0 + slope * (e - ref)))
    mean_e = {}
    for r in set(roles[i] for i in raw_e):
        mean_e[r] = float(np.mean([raw_e[i] for i in raw_e if roles[i] == r]))
    new_notes, changes = [], []
    for i, n in enumerate(part.notes):
        role = roles[i]
        rf, measured = prof.role(role)
        bar, bib = grid.locate(n.start_beat)
        p = bib - math.floor(bib)
        swing_beats = 0.0
        s_role = prof.role_swing(role)
        s_eff = min(0.8, max(0.45, 0.5 + sw_amt * (s_role - 0.5)))
        if abs(s_eff - 0.5) > 1e-9 and _swingable(prof.kind(bar), p):
            swing_beats = S.swung(p, s_eff) - p
        habit_ms = master * S.feel_offset_ms(rf, bib) if measured else 0.0
        jitter_ms = jit.get(i, 0.0)
        total_ms_part = habit_ms + jitter_ms
        dbeats = swing_beats + float(tm.ms_to_beats(total_ms_part, n.start_beat))
        start = n.start_beat + dbeats
        clamped = False
        if start < 0.0 and start < n.start_beat:                       # never earlier than bar 1 beat 1 (or than it already was)
            start, clamped = max(0.0, n.start_beat) if n.start_beat >= 0.0 else n.start_beat, True
        swing_ms = float(tm.beats_to_ms(swing_beats, n.start_beat)) if swing_beats else 0.0
        v_old = n.vel
        v_new = v_old
        if vel_amt > 0:
            ratio, has_slot = vel_ratio(rf, bib) if measured else (1.0, False)
            factor = raw_e[i] / mean_e[role] if i in raw_e else 1.0
            # the note's own velocity is scaled by the measured accent (a ratio to the role's average) and the section's energy:
            # the part's own accents and ghost notes survive, and a slot that was never measured is left alone
            v_new = v_old * (1.0 + vel_amt * (ratio * factor - 1.0)) + vjit.get(i, 0.0)
            v_new = int(min(127, max(1, round(v_new))))
        new_notes.append(Note(start, n.length_beat, n.pitch, v_new, n.chan, n.tag, n.at))      # n.at: the slot it was made for, kept for bar questions
        changes.append({"index": i, "bar": bar, "beat_in_bar": round(bib, 4), "pitch": n.pitch, "role": role,
                        "ms": round(swing_ms + habit_ms + jitter_ms, 3) if not clamped else round(float(tm.beats_to_ms(start - n.start_beat, n.start_beat)), 3),
                        "swing_ms": round(swing_ms, 3), "habit_ms": round(habit_ms, 3), "jitter_ms": round(jitter_ms, 3),
                        "vel_from": v_old, "vel_to": v_new, "clamped": clamped})
    if not part.is_drum:
        new_notes = deoverlap(new_notes, "same_pitch")
    else:
        new_notes = sort_notes(new_notes)
    out_part = Part(part.name, part.role, new_notes, dict(part.meta))
    out_part.meta["humanised"] = {"feel": a["feel"], "swing": a["swing"], "jitter": a["jitter"], "velocity": a["velocity"],
                                  "role": a["role"], "seed": int(seed), "take": take}
    log = _log(part, roles, changes, prof, a, seed, take)
    limit = len(prof.energies) if prof.energies else 0
    past = [c["bar"] for c in changes if limit and c["bar"] > limit]
    log["past_sheet"] = {"notes": len(past), "first_bar": min(past) if past else None, "last_bar": max(past) if past else None,
                         "sheet_bars": limit}
    if past:
        log["lines"].append(f"  {len(past)} note{'s' if len(past) != 1 else ''} fall past the end of the sheet (bars {min(past)} to {max(past)}, "
                            f"the sheet has {limit}): they get the last bar's energy and grid kind")
    return out_part, log


def _log(part, roles, changes, prof, a, seed, take):
    used = sorted(set(roles))
    kinds = {r: ("measured" if prof.role(r)[1] else "default") for r in used}
    summary = {}
    for r in used:
        cs = [c for c in changes if c["role"] == r]
        ms = np.array([c["ms"] for c in cs]) if cs else np.zeros(0)
        dv = np.array([c["vel_to"] - c["vel_from"] for c in cs]) if cs else np.zeros(0)
        summary[r] = {"notes": len(cs), "feel": kinds[r], "mean_ms": float(ms.mean()) if len(ms) else 0.0,
                      "mean_abs_ms": float(np.abs(ms).mean()) if len(ms) else 0.0, "max_abs_ms": float(np.abs(ms).max()) if len(ms) else 0.0,
                      "habit_ms": float(np.mean([c["habit_ms"] for c in cs])) if cs else 0.0,
                      "jitter_sd_ms": float(np.std([c["jitter_ms"] for c in cs])) if len(cs) > 1 else 0.0,
                      "mean_vel_change": float(dv.mean()) if len(dv) else 0.0, "max_abs_vel_change": float(np.abs(dv).max()) if len(dv) else 0.0}
    lines = [f"{part.name}: {len(changes)} notes, feel {a['feel']:g}, swing {a['swing']:g}, jitter {a['jitter']:g}, velocity {a['velocity']:g}, "
             f"seed {seed}, take {take}; feel from {prof.source}"]
    for r in used:
        s = summary[r]
        if s["feel"] == "default":
            sw = prof.swing if abs(prof.swing - 0.5) > 1e-9 and a["swing"] * a["feel"] > 0 else None
            lines.append(f"  {r}: no measured feel: the stated defaults were used (every offset 0, "
                         + (f"the song's swing {sw:g}" if sw is not None else "straight") + f", {S.DEFAULT_JITTER_MS:g} ms of jitter)")
        lines.append(f"  {r}: {s['notes']} notes moved {s['mean_ms']:+.1f} ms on average (habit {s['habit_ms']:+.1f}, jitter sd "
                     f"{s['jitter_sd_ms']:.1f}), by at most {s['max_abs_ms']:.1f} ms; velocity {s['mean_vel_change']:+.1f} on average "
                     f"(at most {s['max_abs_vel_change']:.0f})")
    clamp = [c for c in changes if c["clamped"]]
    if clamp:
        lines.append(f"  {len(clamp)} note(s) at the very start could not move earlier than bar 1 beat 1 and were put there")
    return {"role_feel": kinds, "changes": changes, "summary": summary, "lines": lines, "amounts": a}


def change_text(part_logs, summary=True):
    """The full change log as text: a summary per part (unless summary is False) and every note's move."""
    out = []
    for name, log in part_logs:
        out += log["lines"] if summary else [name]
        out.append("   note  bar  beat    pitch  role    moved ms   (swing, habit, jitter)   velocity")
        for c in log["changes"]:
            out.append(f"  {c['index'] + 1:5d} {c['bar']:4d} {c['beat_in_bar'] + 1:6.3f}  {c['pitch']:4d}  {c['role']:<6} {c['ms']:+8.2f}   "
                       f"({c['swing_ms']:+.2f}, {c['habit_ms']:+.2f}, {c['jitter_ms']:+.2f})   {c['vel_from']} -> {c['vel_to']}")
        out.append("")
    return "\n".join(out)


# ================================================================ the command
def _load_profile_file(path):
    p = Path(path).expanduser()
    if not p.is_file():
        raise CreateError(f"can't find the feel profile '{p.name}'")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CreateError(f"can't read '{p.name}' as a feel profile: {e}")
    return profile_of(data)


def main(argv=None):
    ap = O.parser("humanise", __doc__, PARAMS, PRESETS, takes=1)
    ap.add_argument("midi", help="the MIDI file whose parts get the feel")
    ap.add_argument("--profile", metavar="PATH", default=None, help="a feel.json from `hypnomix feel` (when you have no --sheet)")
    ap.add_argument("--verbose", action="store_true", help="also print every note's move here (the same list --out writes to take-N-changes.txt)")
    a = ap.parse_args(argv)
    values = P.resolve(a, PARAMS, PRESETS)
    run = O.Run.from_args("humanise", a, values)
    sheet = run.load_sheet(required=False, need_chords=False)
    parts, ftm, meter = smf.read_smf(a.midi)
    if not parts:
        raise CreateError(f"'{Path(a.midi).name}' has no notes to humanise")
    for w in getattr(ftm, "notes", []) or []:
        run.warn(w)
    if sheet is not None:
        src = sheet
        tm = S.timemap(sheet)
        grid = S.grid(sheet)
        if a.profile:
            run.warn("--sheet and --profile were both given: the sheet's own feel is used")
    elif a.profile:
        src = _load_profile_file(a.profile)
        tm, grid = ftm, None
    else:
        src = None
        tm, grid = ftm, None
        run.warn("no measured feel was given (--sheet or --profile): every instrument uses the stated defaults")
    prev = run.need_lock_source() if run.lock else None
    if run.lock and grid is None:
        grid = BarGrid(float(meter[0]) * 4.0 / float(meter[1]), n_bars=int(math.ceil(max(p.span()[1] for p in parts) / 4.0)) + 2).follow_tempo(tm)
    run.title(f"{Path(a.midi).name}, {sum(len(p.notes) for p in parts)} notes in {len(parts)} part{'s' if len(parts) != 1 else ''}")
    for take in run.take_numbers():
        outs, logs = [], []
        for part in parts:
            amts = {k: values[k] for k in DEFAULT_AMOUNTS}
            amts.update({"take": take, "timemap": tm})
            if grid is not None:
                amts["grid"] = grid
            newp, log = apply(part, src, amts, run.seed)
            if prev is not None:
                old = next((q for q in prev if q.name == part.name), None)
                if old is not None:
                    g = grid
                    newp = Part(newp.name, newp.role, keep_locked_bars(newp.notes, old.notes, run.lock, g), newp.meta)
            outs.append(newp)
            logs.append((part.name, log))
        run.say(f"Take {take}")
        for name, log in logs:
            for l in log["lines"]:
                run.say("  " + l)
            big = sorted(log["changes"], key=lambda c: -abs(c["ms"]))[:3]
            if big:
                run.say("    largest moves: " + "; ".join(f"bar {c['bar']} beat {c['beat_in_bar'] + 1:.2f} {c['role']} {c['ms']:+.1f} ms" for c in big))
        if a.verbose:
            for l in change_text(logs, summary=False).splitlines():
                run.say(l)
        run.write_mid(f"take-{take}.mid", outs, tm, take=take, meter=meter)
        run.write_text(f"take-{take}-changes.txt", change_text(logs), take=take, encoding="utf-8")
    return run.finish()


if __name__ == "__main__":
    main()
