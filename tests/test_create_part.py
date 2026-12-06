"""hypnomix part: chords, scales, kick lock, voice leading, vocal gaps, hooks, feel, locks and files, by measurement.

Everything is built in temporary folders from the shared synthetic song (and from small typed sheets); no audio is stored
in the repository. Nothing here judges how a part sounds: it counts notes, positions, pitch classes and ranges. Each
claim is measured from the lead sheet and the notes written, not from the numbers the tool prints about itself.
"""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import CreateError, audio, hear, notes as N, params as P, part as PT, sheet as S, smf   # noqa: E402

_ST = {}


def setUpModule():
    _ST["s16"] = F.song(bars=16)
    _ST["s32"] = F.song(bars=32, vocal=False)
    _ST["feel"] = F.song(bars=16, offsets_ms={"kick": 12.0, "bass": 2.0})
    _ST["swing"] = F.song(bars=16, swing=0.667)
    _ST["keys"] = F.song(bars=16, key_change=(9, "D major", "D A Bm G"))
    _ST["tmp"] = tempfile.TemporaryDirectory()


def tearDownModule():
    _ST["tmp"].cleanup()


def tmp():
    return Path(_ST["tmp"].name)


def vals(**kw):
    return P.from_dict(kw, PT.PARAMS, PT.PRESETS)


def make(sheet, take=1, seed=1, **kw):
    ctx = PT.build(sheet, vals(**kw), seed)
    return ctx, PT.make_take(ctx, take)


def typed(chords="Am F C G", meter="4/4", key="A minor", form="verse 8", bpm=100):
    return S.new_sheet("typed", bpm, meter, key, chords, form)


def save(sheet, name):
    p = tmp() / name
    if p.exists():
        p.unlink()
    S.save(p, sheet)
    return p


def cli(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        PT.main([str(a) for a in args])
    return buf.getvalue()


def run_json(*args):
    return json.loads(cli(*args, "--json"))


def bar_beat(ctx, note):
    bar, bib = ctx.grid.locate(note.start_beat)
    return bar, bib


def chord_pcs_at(sheet, beat):
    c = S.chord_at(sheet, beat)
    return set(c["pcs"]) if c["root_pc"] is not None else set()


def scale_at(sheet, grid, beat):
    return set(S.scale_pcs(S.key_at(sheet, grid.locate(beat)[0])))


# ---------------------------------------------------------------- tables, cells, naming
class TablesTest(unittest.TestCase):
    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(PT.PARAMS, PT.PRESETS), [])

    def test_rhythm_cells_are_sound_and_written_for_the_tool(self):
        raw = json.loads(PT.DATA.read_text(encoding="utf-8"))
        for fam in ("bass", "comp", "melody"):
            ids = [c["id"] for c in raw[fam]]
            self.assertEqual(len(ids), len(set(ids)), fam)
            self.assertGreaterEqual(len(ids), 8, fam)
            for c in raw[fam]:
                last = 0
                for a, b in sorted(map(tuple, c["hits"])):
                    self.assertGreaterEqual(a, last, f"{fam} {c['id']} overlaps")
                    self.assertTrue(0 <= a < 16 and b >= 1 and a + b <= 16, f"{fam} {c['id']}")
                    last = a + b
                self.assertTrue(c["desc"])

    def test_no_names_of_products_artists_or_this_computer(self):
        # the names are fingerprints in tests/create_fixtures.py (F.names_in), never text, split or reversed, in this file
        root = Path(PT.__file__).resolve().parents[2]
        files = [Path(PT.__file__), PT.DATA, Path(__file__), root / "hypnomix" / "app" / "wiki" / "articles" / "30-part.html"]
        for f in files:
            hit = F.names_in(f.read_text(encoding="utf-8"), paths=not f.name.startswith("test_"))
            self.assertIsNone(hit, f"{f.name} names {hit!r}")

    def test_the_cell_list_prints(self):
        text = cli("--cells")
        self.assertIn("quarters", text)
        self.assertIn("backbeat", text)
        self.assertIn("answering-call", text)

    def test_help_is_the_docstring(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit):
            PT.main(["--help"])
        text = buf.getvalue()
        self.assertIn("The roles", text)
        self.assertIn("What it never does", text)
        self.assertIn("--follow-kick", text)


# ---------------------------------------------------------------- the helpers
class ReadersTest(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(PT.parse_range("", "bass"), (28, 55))
        self.assertEqual(PT.parse_range("E1-G3", "bass"), (28, 55))
        self.assertEqual(PT.parse_range("c#3-C#5", "pad"), (49, 73))
        self.assertEqual(PT.parse_range("40-60", "pad"), (40, 60))
        self.assertEqual(PT.parse_range("", "bass", 1), (40, 67))
        self.assertEqual(PT.parse_range("Bb1-F3", "bass"), (34, 53))
        for bad in ("C4", "C4-C4", "C4-A#4", "x-y", "0-300"):
            with self.assertRaises(CreateError, msg=bad):
                PT.parse_range(bad, "pad")
        with self.assertRaises(CreateError):
            PT.parse_range("", "bass", -3)                      # below MIDI note 0

    def test_bars(self):
        self.assertEqual(PT.parse_bars("9-12, 20", 32), [9, 10, 11, 12, 20])
        for bad in ("0-3", "5-3", "33", "a"):
            with self.assertRaises(CreateError, msg=bad):
                PT.parse_bars(bad, 32)

    def test_strong_beats_and_snapping(self):
        self.assertEqual(PT.strong_beats(4.0), [0.0, 2.0])
        self.assertEqual(PT.strong_beats(3.0), [0.0])
        self.assertEqual(PT.strong_beats(3.5), [0.0])
        self.assertEqual(PT.strong_beats(6.0), [0.0, 2.0, 4.0])
        self.assertEqual({PT.snap(s, "8t") % 4 for s in range(48)}, {0})
        self.assertEqual({PT.snap(s, "16t") % 2 for s in range(48)}, {0})
        self.assertEqual([PT.snap(s, "16") for s in (0, 3, 6)], [0, 3, 6])

    def test_rates(self):
        self.assertEqual(PT.parse_rate("1/8")[:2], (6, False))
        self.assertEqual(PT.parse_rate("1/16")[:2], (3, False))
        self.assertEqual(PT.parse_rate("1/8t")[:2], (4, True))
        self.assertEqual(PT.parse_rate("1/16t")[:2], (2, True))
        with self.assertRaises(CreateError):
            PT.parse_rate("1/7")


# ---------------------------------------------------------------- bass
class BassTest(unittest.TestCase):
    def test_chords_and_scales_and_range(self):
        sh = _ST["s16"].sheet
        for take in (1, 2, 3, 4):
            ctx, tk = make(sh, take)
            notes = tk.grid_part.notes
            self.assertGreater(len(notes), 30)
            strong = 0
            for n in notes:
                bar, bib = bar_beat(ctx, n)
                self.assertIn(n.pitch % 12, scale_at(sh, ctx.grid, n.start_beat), f"take {take} bar {bar}")
                self.assertTrue(28 <= n.pitch <= 55)
                if any(abs(bib - s) < 1e-9 for s in PT.strong_beats(ctx.grid.length(bar))):
                    strong += 1
                    self.assertIn(n.pitch % 12, chord_pcs_at(sh, n.start_beat), f"strong beat, bar {bar} beat {bib + 1}, take {take}")
            self.assertGreater(strong, 10)

    def test_the_first_note_of_each_chord_is_its_root_and_nothing_is_missed(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1)
        notes = tk.grid_part.notes
        for b in range(1, 17):
            a0 = ctx.grid.start(b)
            first = min((n for n in notes if a0 - 1e-9 <= n.start_beat < a0 + 4), key=lambda n: n.start_beat)
            self.assertLessEqual(first.start_beat - a0, 1.0 / 12 + 1e-9, f"bar {b}: no note on the chord change")
            self.assertEqual(first.pitch % 12, sh["bars"][b - 1]["chords"][0]["root_pc"], f"bar {b}")

    def test_mono_and_legato(self):
        _, tk = make(_ST["s16"].sheet, 1)
        ns = tk.part.notes
        for a, b in zip(ns, ns[1:]):
            self.assertLessEqual(a.end, b.start_beat + 1e-6)
        _, tk2 = make(_ST["s16"].sheet, 1, legato=0.4)
        self.assertLess(sum(n.length_beat for n in tk2.grid_part.notes), sum(n.length_beat for n in tk.grid_part.notes))

    def test_the_kick_share_follows_the_setting(self):
        sh = _ST["s32"].sheet
        kicks = {round(h["beat"], 6) for h in S.hits(sh, "kick")}
        kick_bars = {int(h["beat"] // 4) + 1 for h in S.hits(sh, "kick")}
        for f in (1.0, 0.85, 0.6):
            on = tot = 0
            for take in (1, 2, 3):
                ctx, tk = make(sh, take, follow_kick=f, density=0.8)
                for n in tk.grid_part.notes:
                    if ctx.grid.locate(n.start_beat)[0] in kick_bars:
                        tot += 1
                        on += round(n.start_beat, 6) in kicks
            share = on / float(tot)
            self.assertGreater(tot, 100)
            self.assertAlmostEqual(share, f, delta=0.12, msg=f"asked {f}, measured {share:.2f}")
            if f == 1.0:
                self.assertEqual(on, tot)

    def test_after_the_feel_the_bass_is_within_20_ms_of_the_kick_as_played(self):
        s = _ST["s16"]
        ctx, tk = make(s.sheet, 1, follow_kick=1.0)
        hits = np.array([s.timemap.sec(b) + o / 1000.0 for b, o in ((h["beat"], h["offset_ms"]) for h in S.hits(s.sheet, "kick"))])
        near = tot = 0
        for n in tk.part.notes:
            if ctx.grid.locate(n.start_beat)[0] < 5:
                continue
            tot += 1
            t = float(s.timemap.sec(n.start_beat))
            near += float(np.min(np.abs(hits - t))) * 1000.0 <= 20.0
        self.assertGreater(tot, 20)
        self.assertGreaterEqual(near / float(tot), 0.9)

    def test_a_kick_note_takes_the_kicks_timing_and_the_rest_the_basss_own(self):
        s = _ST["feel"]
        ctx = PT.build(s.sheet, vals(), 1)
        tk = PT.make_take(ctx, 1)
        raw = {round(n.start_beat, 4): n for n in tk.grid_part.notes}
        on_kick, other = [], []
        for n in tk.part.notes:
            beat = min(raw, key=lambda b: abs(b - n.start_beat))
            ms = float(s.timemap.sec(n.start_beat) - s.timemap.sec(beat)) * 1000.0
            (on_kick if raw[beat].tag.startswith("kick") else other).append(ms)
        self.assertGreater(len(on_kick), 10)
        self.assertGreater(len(other), 3)
        self.assertAlmostEqual(float(np.mean(on_kick)), 12.0, delta=0.6)       # the kick sat 12 ms late
        self.assertAlmostEqual(float(np.mean(other)), 2.0, delta=0.6)          # the bass's own habit

    def test_swung_kicks_are_met_where_the_kick_played(self):
        s = _ST["swing"]
        ctx, tk = make(s.sheet, 1, follow_kick=1.0)
        hits = np.array([s.timemap.sec(h["beat"]) + h["offset_ms"] / 1000.0 for h in S.hits(s.sheet, "kick")])
        late = [n for n in tk.part.notes if ctx.grid.locate(n.start_beat)[0] >= 11 and abs((n.start_beat % 4) - 2.667) < 0.2]
        self.assertGreater(len(late), 3)                                       # the swung off-beat kick of the chorus
        for n in late:
            self.assertLessEqual(float(np.min(np.abs(hits - float(s.timemap.sec(n.start_beat))))) * 1000.0, 3.0)

    def test_a_slash_chord_gives_its_own_bass_note(self):
        sh = typed("Am F/A C G")
        ctx, tk = make(sh, 1, follow_energy=0.0, density=1.0)
        a0 = ctx.grid.start(2)
        first = min((n for n in tk.grid_part.notes if a0 - 1e-9 <= n.start_beat < a0 + 4), key=lambda n: n.start_beat)
        self.assertEqual(first.pitch % 12, 9)                                  # F/A: the A

    def test_without_drums_a_cell_sets_the_rhythm(self):
        sh = typed("Am F C G")
        ctx, tk = make(sh, 1, cell="quarters", follow_energy=0.0)
        for b in range(1, 5):
            starts = sorted(round(n.start_beat - ctx.grid.start(b), 3) for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == b)
            self.assertEqual(starts, [0.0, 1.0, 2.0, 3.0], f"bar {b}")
        for bad in ("nope",):
            with self.assertRaises(CreateError):
                make(sh, 1, cell=bad)
        with self.assertRaisesRegex(CreateError, "no rhythm cell"):
            cli("--sheet", save(sh, "t.json"), "--cell", "nope")

    def test_the_kick_is_ignored_below_a_fifth(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1, follow_kick=0.1)
        self.assertEqual(tk.measure.get("kick_bar_notes"), 0)

    def test_the_register_can_be_asked_for_and_moved(self):
        sh = _ST["s16"].sheet
        for kw, lo, hi in ((dict(range="C2-C3"), 36, 48), (dict(octave=1), 40, 67), (dict(range="E1-G3", octave=-0), 28, 55)):
            ctx, tk = make(sh, 1, **kw)
            ps = [n.pitch for n in tk.grid_part.notes]
            self.assertTrue(ps and min(ps) >= lo and max(ps) <= hi, kw)
            self.assertTrue(tk.measure["in_range"])

    def test_steps_into_the_next_chord_are_scale_steps(self):
        sh = _ST["s32"].sheet
        seen = 0
        for take in range(1, 6):
            ctx, tk = make(sh, take, complexity=1.0, density=0.9)
            ns = tk.grid_part.notes
            for i, n in enumerate(ns[:-1]):
                if "approach" not in n.tag:
                    continue
                seen += 1
                self.assertIn(n.pitch % 12, scale_at(sh, ctx.grid, n.start_beat))
                nxt = ns[i + 1]
                self.assertLessEqual(abs(nxt.pitch - n.pitch), 3)
                bib = ctx.grid.locate(n.start_beat)[1]
                self.assertFalse(any(abs(bib - s) < 1e-9 for s in PT.strong_beats(4.0)), "an approach note is never on a strong beat")
        self.assertGreater(seen, 3)

    def test_a_half_step_approach_only_when_asked(self):
        sh = _ST["s32"].sheet
        outside = 0
        for take in range(1, 6):
            ctx, tk = make(sh, take, complexity=1.0, density=0.9, chromatic=True)
            outside += sum(1 for n in tk.grid_part.notes if n.pitch % 12 not in scale_at(sh, ctx.grid, n.start_beat))
        self.assertGreater(outside, 0)


# ---------------------------------------------------------------- pad and comp
def sounding(notes, t):
    return sorted(n.pitch for n in notes if n.start_beat <= t < n.end)


def notes_near_singer(sheet, notes, near=3):
    """(notes inside the singer's range +-near while they sound during a phrase, notes sounding during a phrase), counted from the
    lead sheet's own phrases, not from the tool's report."""
    inside = sounding_n = 0
    for n in notes:
        ph = [p for p in sheet["vocal"]["phrases"] if p["beat1"] > n.start_beat and p["beat0"] < n.end and p.get("pitch_lo") is not None]
        if ph:
            sounding_n += 1
            inside += min(p["pitch_lo"] for p in ph) - near <= n.pitch <= max(p["pitch_hi"] for p in ph) + near
    return inside, sounding_n


def naive_stack(root, pcs, n, lo=48):
    p = lo
    while p % 12 != root:
        p += 1
    stack = [p]
    tones = [root] + [x for x in pcs if x != root]
    k = 1
    while len(stack) < n:
        q = stack[-1] + 1
        while q % 12 != tones[k % len(tones)]:
            q += 1
        stack.append(q)
        k += 1
    return stack


class PadTest(unittest.TestCase):
    def test_the_voices_move_less_than_root_position_chords(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1, role="pad")
        ns = tk.grid_part.notes
        chosen, naive = [], []
        prev_c = prev_n = None
        for b in range(1, 17):
            t = ctx.grid.start(b) + 0.25
            have = sounding(ns, t)
            c = sh["bars"][b - 1]["chords"][0]
            self.assertTrue({c["root_pc"], (c["root_pc"] + (3 if c["quality"] == "min" else 4)) % 12} <= {p % 12 for p in have}, f"bar {b}")
            self.assertEqual(len(have), 4)
            nv = naive_stack(c["root_pc"], c["pcs"], 4)
            if prev_c is not None:
                chosen.append(sum(abs(x - y) for x, y in zip(prev_c, have)))
                naive.append(sum(abs(x - y) for x, y in zip(prev_n, nv)))
            prev_c, prev_n = have, nv
        self.assertLess(np.mean(chosen), np.mean(naive))
        self.assertLessEqual(np.mean(chosen), 6.0)
        self.assertGreaterEqual(np.mean(naive), 10.0)
        # the tool's own figure agrees with the measurement
        self.assertAlmostEqual(tk.measure["motion_chosen"], float(np.mean(chosen)), delta=0.8)

    def test_every_note_is_a_chord_tone_in_the_key_and_in_range(self):
        sh = _ST["s16"].sheet
        for kind in ("close", "open", "drop2"):
            ctx, tk = make(sh, 1, role="pad", voicing=kind)
            for n in tk.grid_part.notes:
                self.assertIn(n.pitch % 12, chord_pcs_at(sh, n.start_beat + 0.01))
                self.assertIn(n.pitch % 12, scale_at(sh, ctx.grid, n.start_beat))
                self.assertTrue(48 <= n.pitch <= 72, kind)

    def test_open_and_drop2_spread_the_chord(self):
        sh = _ST["s16"].sheet
        spans = {}
        for kind in ("close", "open", "drop2"):
            ctx, tk = make(sh, 1, role="pad", voicing=kind, avoid_vocal=0.0)
            spans[kind] = np.mean([max(v) - min(v) for v in (sounding(tk.grid_part.notes, ctx.grid.start(b) + 0.25) for b in range(1, 17))])
        self.assertLessEqual(spans["close"], 12.0)
        self.assertGreater(spans["open"], spans["close"] + 3)
        self.assertGreater(spans["drop2"], spans["close"])
        for a in ("open", "drop2"):
            self.assertNotEqual(a, "close")

    def test_struck_only_when_the_chord_changes_unless_asked(self):
        sh = typed("Am Am F F", form="verse 8")
        ctx, tk = make(sh, 1, role="pad", follow_energy=0.0, density=1.0)
        starts = sorted({round(n.start_beat, 3) for n in tk.grid_part.notes})
        self.assertEqual(starts, [0.0, 8.0, 16.0, 24.0])
        ctx, tk = make(sh, 1, role="pad", follow_energy=0.0, density=1.0, strike="bar")
        self.assertEqual(sorted({round(n.start_beat, 3) for n in tk.grid_part.notes}), [4.0 * b for b in range(8)])
        ctx, tk = make(sh, 1, role="pad", follow_energy=0.0, density=1.0, strike="beat")
        self.assertEqual(len({round(n.start_beat, 3) for n in tk.grid_part.notes}), 32)

    def test_strike_on_the_kick(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1, role="pad", strike="kick", follow_kick=1.0)
        kicks = {round(h["beat"], 3) for h in S.hits(sh, "kick")}
        starts = {round(n.start_beat, 3) for n in tk.grid_part.notes}
        later = {s for s in starts if s >= 16.0 and s % 4 != 0}
        self.assertTrue(later and later <= kicks)

    def test_notes_that_stay_are_held_not_struck_again(self):
        sh = typed("Am F C G")
        ctx, tk = make(sh, 1, role="pad", follow_energy=0.0, density=1.0)
        ns = tk.grid_part.notes
        self.assertGreater(tk.info["held"], 4)
        self.assertLess(len(ns), 4 * 8)
        for n in ns:
            self.assertGreaterEqual(n.length_beat, 3.9)

    def test_the_voices_keep_off_the_singer_when_asked(self):
        sh = _ST["s16"].sheet
        inside = {}
        for av in (0.0, 1.0):
            ctx, tk = make(sh, 1, role="pad", avoid_vocal=av)
            inside[av] = notes_near_singer(sh, tk.grid_part.notes)
        self.assertGreater(inside[0.0][1], 10)
        self.assertLess(inside[1.0][0], inside[0.0][0], inside)                  # strictly fewer notes near the singer
        self.assertLess(inside[1.0][0] / float(inside[1.0][1]), inside[0.0][0] / float(inside[0.0][1]))   # and a smaller share

    def test_more_voices_and_a_wide_enough_register(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1, role="pad", voices=3)
        self.assertEqual({len(sounding(tk.grid_part.notes, ctx.grid.start(b) + 0.25)) for b in range(1, 17)}, {3})
        ctx, tk = make(sh, 1, role="pad", voices=5)
        self.assertEqual({len(sounding(tk.grid_part.notes, ctx.grid.start(b) + 0.25)) for b in range(1, 17)}, {5})


class CompTest(unittest.TestCase):
    def test_chord_tones_in_range_and_busier_where_louder(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1, role="comp")
        for n in tk.grid_part.notes:
            self.assertIn(n.pitch % 12, chord_pcs_at(sh, n.start_beat + 0.01))
            self.assertTrue(52 <= n.pitch <= 76)
        per_bar = lambda b0, b1: np.mean([len({round(n.start_beat, 3) for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == b}) for b in range(b0, b1 + 1)])
        self.assertGreater(per_bar(11, 16), per_bar(1, 4))

    def test_a_chosen_cell_sets_the_rhythm(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1, role="comp", cell="backbeat")
        for b in range(1, 17):
            starts = sorted({round(n.start_beat - ctx.grid.start(b), 3) for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == b})
            self.assertEqual(starts, [1.0, 3.0])

    def test_the_voice_leading_is_smooth_here_too(self):
        _, tk = make(_ST["s16"].sheet, 1, role="comp")
        self.assertLess(tk.measure["motion_chosen"], tk.measure["motion_naive"])


# ---------------------------------------------------------------- arp
class ArpTest(unittest.TestCase):
    def sheet(self):
        return typed("Am F C G", form="verse 8")

    def notes(self, **kw):
        kw.setdefault("follow_energy", 0.0)
        kw.setdefault("density", 1.0)
        ctx, tk = make(self.sheet(), 1, role="arp", **kw)
        return ctx, tk.grid_part.notes

    def test_the_rate_sets_the_spacing(self):
        for rate, gap in (("1/8", 0.5), ("1/16", 0.25), ("1/4", 1.0), ("1/8t", 1.0 / 3), ("1/16t", 1.0 / 6)):
            ctx, ns = self.notes(rate=rate)
            ts = [n.start_beat for n in ns if n.start_beat < 4.0]
            self.assertTrue(all(abs((b - a) - gap) < 1e-6 for a, b in zip(ts, ts[1:])), rate)
            self.assertAlmostEqual(len(ts), round(4.0 / gap), delta=0, msg=rate)

    def test_patterns(self):
        sh = self.sheet()
        ctx, ns = self.notes(pattern="up", octaves=1, rate="1/8")
        first = [n.pitch for n in ns if n.start_beat < 4.0]
        self.assertEqual(first[:4], sorted(first[:4]))
        self.assertEqual(first[0] % 12, 9)                                     # Am: starts on the root
        self.assertEqual(first[:3], [first[0], first[0] + 3, first[0] + 7])    # A C E
        self.assertEqual(first[3], first[0] + 12)                              # one octave up and then back round
        self.assertEqual(first[4], first[0])
        ctx, ns = self.notes(pattern="down", octaves=1)
        d = [n.pitch for n in ns if n.start_beat < 4.0]
        self.assertGreater(d[0], d[1])
        self.assertGreater(d[1], d[2])
        ctx, ns = self.notes(pattern="updown", octaves=1)
        u = [n.pitch for n in ns if n.start_beat < 4.0]
        self.assertTrue(u[0] < u[1] < u[2] < u[3] and u[3] > u[4] > u[5])
        ctx, ns = self.notes(pattern="random")
        r = [n.pitch for n in ns]
        self.assertGreater(len(set(r)), 2)
        for n in ns:
            self.assertIn(n.pitch % 12, chord_pcs_at(sh, n.start_beat + 0.01))
            self.assertTrue(60 <= n.pitch <= 84)

    def test_octaves_set_the_climb(self):
        for o in (1, 2, 3):
            ctx, ns = self.notes(octaves=o, rate="1/16", range="C3-C7")
            run = [n.pitch for n in ns if n.start_beat < 4.0]
            self.assertEqual(max(run) - min(run), 12 * o, o)

    def test_gate(self):
        for g in (0.3, 0.8, 1.0):
            ctx, ns = self.notes(gate=g)
            for n in ns:
                self.assertAlmostEqual(n.length_beat, g * 0.5, places=6)

    def test_a_triplet_bar_gets_triplet_steps_never_straight_ones(self):
        sh = self.sheet()
        for b in sh["bars"][2:4]:
            b["grid"] = "8t"
        for rate, gap in (("1/8", 1.0 / 3.0), ("1/16", 1.0 / 6.0)):
            ctx, tk = make(sh, 1, role="arp", rate=rate, density=1.0, follow_energy=0.0)
            for b in (3, 4):
                ts = sorted(n.start_beat - ctx.grid.start(b) for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == b)
                self.assertTrue(all(abs((y - x) - gap) < 1e-6 for x, y in zip(ts, ts[1:])), (rate, b))
            ts1 = sorted(n.start_beat for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == 1)
            self.assertAlmostEqual(ts1[1] - ts1[0], 0.5 if rate == "1/8" else 0.25)       # a straight bar stays straight
            self.assertEqual(tk.info["triplet_bars"], 2)

    def test_density_thins_the_steps(self):
        a = len(self.notes(density=1.0)[1])
        b = len(self.notes(density=0.1)[1])
        self.assertLess(b, a)


# ---------------------------------------------------------------- the vocal
class CounterTest(unittest.TestCase):
    def test_notes_sit_in_the_gaps_and_keep_clear_of_the_singer(self):
        s = _ST["s16"]
        sh = s.sheet
        phrases = sh["vocal"]["phrases"]
        for take in (1, 2, 3):
            ctx, tk = make(sh, take, role="counter")
            self.assertGreater(len(tk.grid_part.notes), 8)
            for n in tk.grid_part.notes:
                for p in phrases:
                    self.assertTrue(n.end <= p["beat0"] - 0.5 + 1e-6 or n.start_beat >= p["beat1"] + 0.5 - 1e-6,
                                    f"a note at {n.start_beat:g} to {n.end:g} is near the phrase {p['beat0']:g} to {p['beat1']:g}")
            self.assertEqual(tk.measure["in_gaps"], tk.measure["notes"])

    def test_the_share_in_the_gaps_follows_the_setting(self):
        sh = _ST["s16"].sheet
        share = {}
        for av in (0.0, 0.5, 1.0):
            inside = tot = 0
            for take in range(1, 7):
                ctx, tk = make(sh, take, role="counter", avoid_vocal=av, density=0.8)
                inside += tk.measure["in_gaps"]
                tot += tk.measure["notes"]
            share[av] = inside / float(tot)
        self.assertEqual(share[1.0], 1.0)
        self.assertLess(share[0.5], share[1.0])
        self.assertLess(share[0.0], share[0.5])
        self.assertLess(share[0.0], 0.7)

    def test_strong_beats_are_chord_tones_and_the_line_moves_by_step(self):
        sh = _ST["s32"].sheet
        tot_steps = tot_moves = 0
        for take in (1, 2, 3):
            ctx, tk = make(sh, take, role="counter")
            ns = tk.grid_part.notes
            for n in ns:
                bar, bib = bar_beat(ctx, n)
                self.assertIn(n.pitch % 12, scale_at(sh, ctx.grid, n.start_beat) | chord_pcs_at(sh, n.start_beat))
                self.assertTrue(60 <= n.pitch <= 76)
                if any(abs(bib - s) < 1e-9 for s in PT.strong_beats(4.0)):
                    self.assertIn(n.pitch % 12, chord_pcs_at(sh, n.start_beat), f"bar {bar} beat {bib + 1}")
            self.assertEqual(tk.measure["strong_chord_tones"], tk.measure["strong_notes"])
            moves = [b.pitch - a.pitch for a, b in zip(ns, ns[1:]) if b.pitch != a.pitch and b.start_beat - a.end < 3.0]
            tot_moves += len(moves)
            tot_steps += sum(1 for x in moves if abs(x) <= 2)
            self.assertLessEqual(tk.measure["span"], 16)                      # at most a tenth
        self.assertGreater(tot_steps / float(tot_moves), 0.6)

    def test_a_leap_over_a_fourth_is_followed_by_a_step_back(self):
        sh = _ST["s32"].sheet
        leaps = back = 0
        for take in range(1, 6):
            for cx in (0.3, 0.9):
                ctx, tk = make(sh, take, role="counter", complexity=cx)
                leaps += tk.measure["leaps"]
                back += tk.measure["leaps_recovered"]
        self.assertGreaterEqual(back, leaps - max(1, leaps // 5))

    def test_a_phrase_ends_on_a_chord_tone(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1, role="counter")
        ns = tk.grid_part.notes
        ends = [a for a, b in zip(ns, ns[1:]) if b.start_beat - a.end > 3.0] + [ns[-1]]
        self.assertTrue(ends)
        for n in ends:
            self.assertIn(n.pitch % 12, chord_pcs_at(sh, n.start_beat))

    def test_without_a_vocal_map_it_says_so(self):
        text = cli("--sheet", save(_ST["s32"].sheet, "novocal.json"), "--role", "counter", "--takes", "1")
        self.assertIn("no vocal map", text)

    def test_contour_changes_the_shape(self):
        sh = _ST["s32"].sheet
        a = [n.pitch for n in make(sh, 1, role="counter", contour="rise")[1].grid_part.notes]
        b = [n.pitch for n in make(sh, 1, role="counter", contour="fall")[1].grid_part.notes]
        self.assertNotEqual(a, b)


class HookTest(unittest.TestCase):
    def first_in(self, ctx, tk, bar0, bar1):
        return [(round(n.start_beat - ctx.grid.start(bar0), 4), n.pitch, round(n.length_beat, 4))
                for n in tk.grid_part.notes if ctx.grid.start(bar0) <= n.start_beat < ctx.grid.start(bar0 + 1)]

    def test_the_same_motif_returns_at_the_start_of_each_chorus(self):
        sh = _ST["s32"].sheet
        secs = [s for s in sh["sections"] if s["name"] == "chorus"]
        self.assertEqual(len(secs), 2)
        for take in (1, 2, 3):
            ctx, tk = make(sh, take, role="hook")
            a = self.first_in(ctx, tk, secs[0]["bar0"], secs[0]["bar0"])
            b = self.first_in(ctx, tk, secs[1]["bar0"], secs[1]["bar0"])
            self.assertTrue(a, "the first chorus has the motif")
            self.assertEqual(a, b, f"take {take}: the motif must come back as it was where the chord is the same")

    def test_the_motif_is_short_and_varied_across_a_section(self):
        sh = _ST["s32"].sheet
        for nb in (1, 2):
            ctx, tk = make(sh, 1, role="hook", motif_bars=nb)
            self.assertEqual(tk.info["motif"]["bars"], nb)
            self.assertLessEqual(len(tk.info["motif"]["intervals"]) + 1, 16 * nb)
            self.assertGreater(tk.info["placements"], 5)
            self.assertGreaterEqual(len(tk.info["variations"]), 2)
            first = [n for n in tk.grid_part.notes if n.tag == "motif"]
            self.assertTrue(first)

    def test_chord_tones_on_strong_beats_scale_and_pentatonic(self):
        sh = _ST["s32"].sheet
        for take in (1, 2, 3):
            ctx, tk = make(sh, take, role="hook")
            for n in tk.grid_part.notes:
                bar, bib = bar_beat(ctx, n)
                pcs = chord_pcs_at(sh, n.start_beat + 0.01)
                self.assertIn(n.pitch % 12, scale_at(sh, ctx.grid, n.start_beat) | pcs)
                if any(abs(bib - s) < 1e-9 for s in PT.strong_beats(4.0)):
                    self.assertIn(n.pitch % 12, pcs, f"bar {bar} beat {bib + 1}")
                self.assertTrue(67 <= n.pitch <= 83)
            self.assertLessEqual(tk.measure["span"], 16)

    def test_a_motif_seed_keeps_the_motif_and_rerolls_the_variation(self):
        sh = _ST["s32"].sheet
        a = make(sh, 1, seed=1, role="hook", motif_seed=7)[1]
        b = make(sh, 2, seed=5, role="hook", motif_seed=7)[1]
        self.assertEqual(a.info["motif"], b.info["motif"])
        self.assertNotEqual([(n.start_beat, n.pitch) for n in a.grid_part.notes], [(n.start_beat, n.pitch) for n in b.grid_part.notes])
        c = make(sh, 1, seed=1, role="hook")[1]
        d = make(sh, 2, seed=1, role="hook")[1]
        self.assertNotEqual(c.info["motif"], d.info["motif"])
        e = make(sh, 1, seed=1, role="hook", motif_seed=8)[1]
        self.assertNotEqual(a.info["motif"], e.info["motif"])

    def test_it_plays_only_in_the_gaps_and_only_if_it_fits(self):
        sh = _ST["s16"].sheet
        ctx, tk = make(sh, 1, role="hook")
        self.assertTrue(tk.grid_part.notes)
        self.assertEqual(tk.measure["in_gaps"], tk.measure["notes"])
        for n in tk.grid_part.notes:
            for p in sh["vocal"]["phrases"]:
                self.assertTrue(n.end <= p["beat0"] - 0.5 + 1e-6 or n.start_beat >= p["beat1"] + 0.5 - 1e-6)


# ---------------------------------------------------------------- keys, meters, doubtful chords
class KeysTest(unittest.TestCase):
    def test_every_role_follows_a_change_of_key(self):
        s = _ST["keys"]
        sh = s.sheet
        self.assertNotEqual(sh["bars"][0]["key"]["name"], sh["bars"][12]["key"]["name"])
        for role in PT.ROLES:
            seen_new = False
            for take in (1, 2):
                ctx, tk = make(sh, take, role=role, avoid_vocal=0.0)
                for n in tk.grid_part.notes:
                    bar = ctx.grid.locate(n.start_beat)[0]
                    scale = set(S.scale_pcs(S.key_at(sh, bar)))
                    self.assertIn(n.pitch % 12, scale, f"{role} bar {bar} pitch {n.pitch}")
                    if bar >= 9 and n.pitch % 12 in (6, 1):                       # F# or C#: only D major has them
                        seen_new = True
            if role in ("pad", "comp", "arp"):
                self.assertTrue(seen_new, f"{role} never used a note of the new key")


class MetersTest(unittest.TestCase):
    def test_odd_bar_lengths(self):
        for meter, beats in (("3/4", 3.0), ("5/4", 5.0), ("7/8", 3.5), ("6/8", 3.0)):
            sh = typed("Am F C G", meter=meter)
            for role in PT.ROLES:
                ctx, tk = make(sh, 1, role=role, density=0.9, follow_energy=0.0, avoid_vocal=0.0)
                self.assertAlmostEqual(ctx.grid.length(1), beats)
                self.assertGreater(len(tk.grid_part.notes), 2, f"{meter} {role}")
                for n in tk.grid_part.notes:
                    bar, bib = ctx.grid.locate(n.start_beat)
                    self.assertTrue(0 <= bib < beats - 1e-9, f"{meter} {role}: a note at beat {bib} of a {beats}-beat bar")
                    self.assertLessEqual(n.end, ctx.grid.start(bar + 1) + 1e-9 if role != "pad" else 1e9)

    def test_a_longer_bar_repeats_the_cell_and_a_shorter_one_cuts_it(self):
        c = {"id": "x", "desc": "", "hits": [(0, 4), (8, 8)]}
        self.assertEqual(PT.cell_hits(c, 12), [(0, 4), (8, 4)])
        self.assertEqual(PT.cell_hits(c, 20), [(0, 4), (8, 8), (16, 4)])


class DoubtfulChordsTest(unittest.TestCase):
    def doubtful(self, conf=0.2, approved=False):
        sh = copy.deepcopy(_ST["s16"].sheet)
        sh["approved"] = approved
        sh["bars"][2]["chords"][0]["conf"] = conf                     # bar 3: C
        return sh

    def test_an_unapproved_sheet_with_doubtful_chords_is_refused_unless_draft(self):
        path = save(self.doubtful(), "doubt.json")
        with self.assertRaisesRegex(CreateError, "not approved"):
            cli("--sheet", path)
        text = cli("--sheet", path, "--draft", "--takes", "1")
        self.assertIn("play safe", text)

    def test_a_doubtful_chord_plays_roots_and_fifths_only(self):
        sh = self.doubtful()
        ctx, tk = make(sh, 1)
        pcs = {n.pitch % 12 for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == 3}
        self.assertTrue(pcs and pcs <= {0, 7}, pcs)                   # C and G
        ctx, tk = make(sh, 1, role="pad")
        pcs = {n.pitch % 12 for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == 3}
        self.assertTrue(pcs <= {0, 7}, pcs)
        self.assertEqual(ctx.n_unsure, 1)

    def test_rest_and_trust(self):
        sh = self.doubtful()
        ctx, tk = make(sh, 1, unsure="rest")
        self.assertFalse([n for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == 3])
        self.assertIn("a doubtful chord (resting)", ctx.rests)
        ctx, tk = make(sh, 1, unsure="trust", role="pad")
        pcs = {n.pitch % 12 for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == 3}
        self.assertIn(4, pcs)                                          # the third of C

    def test_an_approved_sheet_goes_ahead(self):
        text = cli("--sheet", save(self.doubtful(approved=True), "ok.json"), "--takes", "1")
        self.assertIn("take", text.lower())

    def test_no_chords_at_all_is_refused(self):
        sh = copy.deepcopy(_ST["s16"].sheet)
        for b in sh["bars"]:
            b["chords"] = []
        with self.assertRaisesRegex(CreateError, "no chords"):
            cli("--sheet", save(sh, "nochords.json"), "--draft")


# ---------------------------------------------------------------- selection, notes, files
class SelectionTest(unittest.TestCase):
    def test_bars_and_sections(self):
        sh = _ST["s16"].sheet
        for role in PT.ROLES:
            ctx, tk = make(sh, 1, role=role, bars="3-4,13", avoid_vocal=0.0)
            for n in tk.grid_part.notes:
                self.assertIn(ctx.grid.locate(n.start_beat)[0], (3, 4, 13), role)
            ctx, tk = make(sh, 1, role=role, sections="chorus", avoid_vocal=0.0)
            self.assertTrue(tk.grid_part.notes, role)
            for n in tk.grid_part.notes:
                self.assertTrue(11 <= ctx.grid.locate(n.start_beat)[0] <= 16, role)

    def test_both_options_meet_in_the_middle_and_bad_ones_end_in_a_sentence(self):
        sh = _ST["s16"].sheet
        ctx = PT.build(sh, vals(bars="9-14", sections="chorus"), 1)
        self.assertEqual(ctx.bars, [11, 12, 13, 14])
        with self.assertRaisesRegex(CreateError, "no section called"):
            PT.build(sh, vals(sections="bridge"), 1)
        with self.assertRaisesRegex(CreateError, "in common"):
            PT.build(sh, vals(bars="1-3", sections="chorus"), 1)
        with self.assertRaisesRegex(CreateError, "song has 16"):
            PT.build(sh, vals(bars="17"), 1)

    def test_an_option_a_role_does_not_use_is_named(self):
        path = save(_ST["s16"].sheet, "u.json")
        text = cli("--sheet", path, "--role", "arp", "--follow-kick", "0.5", "--takes", "1")
        self.assertIn("not used by arp: --follow-kick", text)
        text = cli("--sheet", path, "--role", "bass", "--takes", "1")
        self.assertNotIn("not used by", text)

    def test_the_existing_part_is_named_and_never_replaced(self):
        text = cli("--sheet", save(_ST["s16"].sheet, "e.json"), "--takes", "1")
        self.assertIn("already has bass", text)
        self.assertIn("never in place of it", text)

    def test_the_feel_is_said(self):
        text = cli("--sheet", save(_ST["s16"].sheet, "f.json"), "--takes", "1")
        self.assertIn("Feel: measured on the song's own players: bass", text)
        self.assertIn("kick", text)
        text = cli("--sheet", save(typed(), "g.json"), "--takes", "1")
        self.assertIn("no measurement for bass, kick: the stated defaults", text)

    def test_no_feel_still_gives_small_white_moves(self):
        sh = typed()
        ctx, tk = make(sh, 1)
        ms = [float(ctx.tm.sec(a.start_beat) - ctx.tm.sec(b.start_beat)) * 1000.0 for a, b in zip(tk.part.notes, tk.grid_part.notes)]
        self.assertEqual(len(ms), len(tk.grid_part.notes))
        self.assertLessEqual(max(abs(x) for x in ms), 3 * 3.0 * 0.6 + 0.01)       # white jitter: 3 ms times 0.6, at most 3 sd
        self.assertGreater(max(abs(x) for x in ms), 0.1)

    def test_a_song_looser_than_the_ceiling_is_capped(self):
        sh = copy.deepcopy(_ST["s16"].sheet)
        for r in ("kick", "bass"):
            sh["feel"]["roles"][r]["jitter_ms"] = 30.0
            sh["feel"]["roles"][r]["slot_offset_ms"] = [0.0] * 12
        ctx, tk = make(sh, 1, jitter=1.0)
        ms = [abs(float(ctx.tm.sec(a.start_beat) - ctx.tm.sec(b.start_beat))) * 1000.0 for a, b in zip(tk.part.notes, tk.grid_part.notes)]
        self.assertLessEqual(max(ms), 3 * PT.SD_CAP_MS + 0.5)


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.path = save(_ST["s16"].sheet, "files.json")
        self.out = Path(tempfile.mkdtemp(dir=tmp()))

    def test_report_only_writes_nothing(self):
        cwd = os.getcwd()
        os.chdir(self.out)
        try:
            text = cli("--sheet", self.path, "--takes", "2")
        finally:
            os.chdir(cwd)
        self.assertIn("Report only: nothing was written", text)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_out_writes_new_files_with_their_provenance_and_never_over_one(self):
        cli("--sheet", self.path, "--takes", "2", "--out", self.out)
        d = self.out / "part-1"
        names = sorted(p.name for p in d.iterdir())
        for want in ("take-1.mid", "take-1-sketch.wav", "take-2.mid", "take-2-sketch.wav", "manifest.json", "take-1.mid.prov.json"):
            self.assertIn(want, names)
        prov = json.loads((d / "take-1.mid.prov.json").read_text(encoding="utf-8"))
        self.assertEqual(prov["made_by"], "made by rule, no AI model")
        self.assertEqual(prov["params"]["role"], "bass")
        cli("--sheet", self.path, "--takes", "1", "--out", self.out)
        self.assertTrue((self.out / "part-2").is_dir())                          # a new folder, the first untouched
        self.assertEqual(sorted(p.name for p in d.iterdir()), names)

    def test_the_midi_reads_back_and_the_sketch_is_safe_and_exactly_the_songs_length(self):
        s = _ST["s16"]
        cli("--sheet", self.path, "--takes", "1", "--out", self.out)
        d = self.out / "part-1"
        parts, tm, meter = smf.read_smf(d / "take-1.mid")
        self.assertEqual(len(parts), 1)
        ctx, tk = make(s.sheet, 1)
        self.assertEqual(len(parts[0].notes), len(tk.part.notes))
        self.assertEqual(sorted(n.pitch for n in parts[0].notes), sorted(n.pitch for n in tk.part.notes))
        self.assertEqual(parts[0].role, "bass")
        y, sr = sf.read(str(d / "take-1-sketch.wav"), dtype="float32")
        self.assertEqual(sr, 44100)
        self.assertEqual(len(y), int(round(float(s.timemap.sec(16 * 4.0)) * 44100)))
        self.assertLessEqual(audio.true_peak_db(y.reshape(len(y), -1), sr), -1.0 + 0.05)
        self.assertGreater(float(np.max(np.abs(y))), 0.01)

    def test_each_role_writes_a_sound_take(self):
        for role in PT.ROLES:
            out = Path(tempfile.mkdtemp(dir=tmp()))
            res = run_json("--sheet", self.path, "--role", role, "--takes", "1", "--out", out)
            self.assertEqual(res["takes_made"][0]["notes"] > 0, True, role)
            self.assertTrue((out / "part-1" / "take-1.mid").is_file(), role)

    def test_hear_can_audition_the_takes(self):
        cli("--sheet", self.path, "--takes", "3", "--out", self.out)
        entries, folder, notes = hear.collect_takes(self.out / "part-1")
        self.assertEqual([e.take for e in entries], [1, 2, 3])
        self.assertTrue(all(e.kind == "mid" and e.sketch for e in entries))

    def test_same_seed_same_bytes_and_other_seeds_differ(self):
        outs = []
        for seed in (3, 3, 4):
            o = Path(tempfile.mkdtemp(dir=tmp()))
            cli("--sheet", self.path, "--takes", "2", "--seed", seed, "--out", o)
            outs.append(o / "part-1")
        a, b, c = ((d / "take-1.mid").read_bytes() for d in outs)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual((outs[0] / "take-2.mid").read_bytes(), (outs[1] / "take-2.mid").read_bytes())
        self.assertNotEqual((outs[0] / "take-1.mid").read_bytes(), (outs[0] / "take-2.mid").read_bytes())

    def test_every_role_is_deterministic(self):
        for role in PT.ROLES:
            runs = [make(_ST["s16"].sheet, 2, seed=6, role=role)[1] for _ in range(2)]
            self.assertEqual(N.notes_hash(runs[0].part), N.notes_hash(runs[1].part), role)
            other = make(_ST["s16"].sheet, 2, seed=7, role=role)[1]
            self.assertNotEqual(N.notes_hash(runs[0].part), N.notes_hash(other.part), role)

    def test_the_lock_keeps_the_bars_and_remakes_the_rest(self):
        for role in ("bass", "pad", "counter", "hook"):
            out = Path(tempfile.mkdtemp(dir=tmp()))
            cli("--sheet", self.path, "--role", role, "--takes", "1", "--seed", 1, "--out", out)
            cli("--sheet", self.path, "--role", role, "--takes", "1", "--seed", 9, "--lock", "1-4,9", "--out", out)
            old = smf.read_smf(out / "part-1" / "take-1.mid")[0][0].notes
            new = smf.read_smf(out / "part-2" / "take-1.mid")[0][0].notes
            g = S.grid(_ST["s16"].sheet)
            key = lambda ns, bars: sorted((round(n.start_beat, 4), n.pitch, round(n.length_beat, 3)) for n in ns if g.locate(n.start_beat)[0] in bars)
            self.assertEqual(key(old, {1, 2, 3, 4, 9}), key(new, {1, 2, 3, 4, 9}), role)
            if role in ("bass", "pad"):
                self.assertNotEqual(key(old, set(range(5, 17)) - {9}), key(new, set(range(5, 17)) - {9}), role)

    def test_a_lock_needs_an_earlier_take(self):
        with self.assertRaisesRegex(CreateError, "--out"):
            cli("--sheet", self.path, "--lock", "1-2")
        with self.assertRaisesRegex(CreateError, "no earlier hypnomix part run"):
            cli("--sheet", self.path, "--lock", "1-2", "--out", self.out)
        with self.assertRaisesRegex(CreateError, "bar 40"):
            cli("--sheet", self.path, "--lock", "40", "--out", self.out)

    def test_json_output(self):
        res = run_json("--sheet", self.path, "--takes", "2")
        self.assertEqual(res["command"], "hypnomix part")
        self.assertTrue(res["report_only"])
        self.assertEqual(len(res["takes_made"]), 2)
        m = res["takes_made"][0]["measure"]
        self.assertEqual(m["strong_chord_tones"], m["strong_notes"])

    def test_it_is_quick(self):
        sh = _ST["s32"].sheet
        t = time.time()
        for role in PT.ROLES:
            make(sh, 1, role=role)
        self.assertLess(time.time() - t, 6.0)


class MeasurementTest(unittest.TestCase):
    def test_the_report_names_what_it_measured(self):
        text = cli("--sheet", save(_ST["s16"].sheet, "m.json"), "--takes", "1")
        self.assertIn("strong beats:", text)
        self.assertIn("locked to the kick:", text)
        self.assertIn("register:", text)
        self.assertIn("nothing here was judged by ear", text)
        text = cli("--sheet", save(_ST["s16"].sheet, "m.json"), "--takes", "1", "--role", "pad")
        self.assertIn("voice leading:", text)
        text = cli("--sheet", save(_ST["s16"].sheet, "m.json"), "--takes", "1", "--role", "counter")
        self.assertIn("vocal gaps:", text)
        self.assertIn("melody:", text)

class RepairTest(unittest.TestCase):
    """The problems an independent check found, one test each."""

    # ---- --lock only keeps what belongs to the same role and the bars played
    def fresh(self):
        return Path(tempfile.mkdtemp(dir=tmp()))

    def test_a_lock_is_refused_across_roles_and_writes_nothing(self):
        path = save(_ST["s16"].sheet, "lock-role.json")
        out = self.fresh()
        cli("--sheet", path, "--role", "bass", "--takes", 1, "--out", out)
        with self.assertRaisesRegex(CreateError, "no earlier pad run.*holds only part-1 \\(bass\\)"):
            cli("--sheet", path, "--role", "pad", "--takes", 1, "--lock", "1-4", "--out", out)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["part-1"])      # nothing was written
        # the same role still works
        cli("--sheet", path, "--role", "bass", "--takes", 1, "--lock", "1-4", "--out", out)
        self.assertTrue((out / "part-2" / "take-1.mid").is_file())

    def test_a_lock_finds_the_newest_run_of_its_own_role_among_others(self):
        path = save(_ST["s16"].sheet, "lock-mixed.json")
        out = self.fresh()
        cli("--sheet", path, "--role", "bass", "--takes", 1, "--seed", 3, "--out", out)          # part-1
        cli("--sheet", path, "--role", "pad", "--takes", 1, "--out", out)                        # part-2
        cli("--sheet", path, "--role", "bass", "--takes", 1, "--seed", 9, "--lock", "1-4", "--out", out)   # part-3 keeps part-1's bars
        old = smf.read_smf(out / "part-1" / "take-1.mid")[0][0].notes
        new = smf.read_smf(out / "part-3" / "take-1.mid")[0][0].notes
        pad = smf.read_smf(out / "part-2" / "take-1.mid")[0][0].notes
        g = S.grid(_ST["s16"].sheet)
        key = lambda ns: sorted((round(n.start_beat, 4), n.pitch) for n in ns if g.locate(n.start_beat)[0] <= 4)
        self.assertEqual(key(old), key(new))
        self.assertNotEqual(key(pad), key(new))
        self.assertTrue(all(n.pitch <= 55 for n in new))                           # no pad note came in

    def test_a_locked_bar_outside_the_bars_played_or_never_played_is_named(self):
        path = save(_ST["s16"].sheet, "lock-bars.json")
        out = self.fresh()
        cli("--sheet", path, "--role", "bass", "--bars", "5-12", "--takes", 1, "--out", out)
        text = cli("--sheet", path, "--role", "bass", "--bars", "5-8", "--takes", 1, "--lock", "10", "--out", out)
        self.assertIn("outside the bars played now", text)
        self.assertNotIn("did not play", text)                               # the earlier take did play bar 10
        out2 = self.fresh()
        cli("--sheet", path, "--role", "bass", "--bars", "5-12", "--takes", 1, "--out", out2)
        text = cli("--sheet", path, "--role", "bass", "--bars", "3-12", "--takes", 1, "--lock", "3", "--out", out2)
        self.assertIn("did not play bar 3", text)
        self.assertNotIn("outside the bars played now", text)
        # a lock inside both runs says neither
        text = cli("--sheet", path, "--role", "bass", "--bars", "5-12", "--takes", 1, "--lock", "6", "--out", out2)
        self.assertNotIn("outside the bars played now", text)
        self.assertNotIn("did not play", text)

    def test_another_sheet_is_said(self):
        out = self.fresh()
        cli("--sheet", save(_ST["s16"].sheet, "lock-a.json"), "--role", "bass", "--takes", 1, "--out", out)
        text = cli("--sheet", save(_ST["keys"].sheet, "lock-b.json"), "--role", "bass", "--takes", 1, "--lock", "2", "--out", out)
        self.assertIn("is not the one", text)

    # ---- a register too narrow for the voicing never clamps or doubles a note
    def chord_ok(self, sh, notes):
        for n in notes:
            self.assertIn(n.pitch % 12, chord_pcs_at(sh, n.start_beat + 0.01), f"{N.pitch_name(n.pitch)} at beat {n.start_beat}")
        seen = set()
        for n in notes:
            self.assertNotIn((round(n.start_beat, 4), n.pitch), seen, "a pitch doubled at one instant")
            seen.add((round(n.start_beat, 4), n.pitch))

    def test_a_narrow_register_gives_fewer_voices_never_a_wrong_or_doubled_note(self):
        sh = _ST["s32"].sheet
        ctx, tk = make(sh, 1, role="pad", range="C3-C4", strike="bar")
        self.chord_ok(sh, tk.part.notes)
        self.chord_ok(sh, tk.grid_part.notes)
        self.assertEqual(tk.measure["strong_chord_tones"], tk.measure["strong_notes"])
        self.assertEqual(tk.measure["chord_tones"], tk.measure["notes"])
        sp = tk.info["simplified"]
        self.assertGreater(sp["chords"], 0)
        self.assertEqual(sp["fewest"], 3)                                     # only three distinct tones fit in 13 semitones
        self.assertTrue(all(48 <= n.pitch <= 60 for n in tk.part.notes))
        text = cli("--sheet", save(sh, "narrow.json"), "--role", "pad", "--range", "C3-C4", "--strike", "bar", "--takes", 1)
        self.assertIn("has no room for 4 voices", text)
        self.assertIn("fewer voices", text)

    def test_the_no_room_case_is_not_a_clamp(self):
        ctx = PT.build(_ST["s32"].sheet, vals(role="pad", range="C3-C4"), 1)
        g = next(c for _, _, c in ctx.cspans if c and c["label"] == "G")
        self.assertEqual(PT.voicing_candidates(g, 4, 48, 60, "close"), [])      # nothing is made up
        got, used, how = PT.voicings_for(g, 4, 48, 60, "close")
        self.assertEqual(used, 3)
        for v in got:
            self.assertEqual(len(set(v)), 3)
            self.assertTrue(all(p % 12 in g["core"] for p in v))

    def test_open_and_five_voices_over_sus_and_aug_chords_stay_in_the_chord(self):
        sh = typed("Ebmaj7 Bbsus4 Abmaj7 Gaug Cm7 Fsus2 Bb7 Eb", key="Eb major")
        for role in ("pad", "comp"):
            for voicing in ("open", "drop2"):
                for voices in (4, 5):
                    ctx, tk = make(sh, 1, role=role, voicing=voicing, voices=voices)
                    self.chord_ok(sh, tk.grid_part.notes)
                    self.assertEqual(tk.measure["chord_tones"], tk.measure["notes"], f"{role} {voicing} {voices}")
                    self.assertTrue(all(ctx.lo <= n.pitch <= ctx.hi for n in tk.grid_part.notes))
        ctx, tk = make(sh, 1, role="pad", voicing="open", voices=5)
        self.assertGreater(tk.info["simplified"]["chords"], 0)
        self.assertIn("no room for 5 voices", cli("--sheet", save(sh, "sus.json"), "--role", "pad", "--voicing", "open", "--voices", 5,
                                                  "--takes", 1, "--draft"))

    def test_a_roomy_register_is_never_called_simplified(self):
        ctx, tk = make(_ST["s32"].sheet, 1, role="pad")
        self.assertEqual(tk.info["simplified"]["chords"], 0)
        self.assertNotIn("no room for", cli("--sheet", save(_ST["s32"].sheet, "roomy.json"), "--role", "pad", "--takes", 1))

    # ---- --avoid-vocal: counted, and it moves notes
    def test_the_report_counts_the_notes_near_the_singer_for_pad_comp_and_arp(self):
        path = save(_ST["s16"].sheet, "avoid-text.json")
        for role in ("pad", "comp", "arp"):
            text = cli("--sheet", path, "--role", role, "--takes", 1)
            self.assertIn("the singer's range:", text, role)
            self.assertIn("within 3 semitones of it", text, role)

    def test_the_arp_keeps_off_the_singer_when_asked(self):
        sh = _ST["s16"].sheet
        inside = {}
        for av in (0.0, 1.0):
            ctx, tk = make(sh, 1, role="arp", avoid_vocal=av, density=1.0, follow_energy=0.0)
            inside[av] = notes_near_singer(sh, tk.grid_part.notes)
        self.assertGreater(inside[0.0][0], 10)
        self.assertLess(inside[1.0][0], inside[0.0][0], inside)
        self.assertLess(inside[1.0][0] / float(inside[1.0][1]), inside[0.0][0] / float(inside[0.0][1]))

    def test_chords_that_cannot_keep_clear_say_so_and_name_the_octave_that_can(self):
        sh = _ST["s16"].sheet
        text = cli("--sheet", save(sh, "comp-room.json"), "--role", "comp", "--takes", 1)
        self.assertIn("overlaps the singer's range", text)
        self.assertIn("--octave -1 would leave more room", text)
        base = notes_near_singer(sh, make(sh, 1, role="comp")[1].grid_part.notes)
        low = notes_near_singer(sh, make(sh, 1, role="comp", octave=-1)[1].grid_part.notes)
        self.assertGreater(base[0] / float(base[1]), 0.8)                       # nearly all of them near the singer
        self.assertLess(low[0] / float(low[1]), 0.5 * base[0] / float(base[1]))  # the named octave does leave room

    def test_without_a_singer_there_is_nothing_to_count(self):
        text = cli("--sheet", save(_ST["s32"].sheet, "nosinger.json"), "--role", "comp", "--takes", 1)
        self.assertNotIn("the singer's range:", text)

    # ---- the sketch ends quietly
    def test_fade_end_is_exact_in_length_quiet_at_the_end_and_never_louder(self):
        for shape in ((44100,), (44100, 2)):
            y = np.ones(shape, np.float32) * 0.5
            z = PT.fade_end(y, 44100)
            self.assertEqual(z.shape, y.shape)
            self.assertLess(abs(float(np.ravel(z[-1])[0])), 1e-4)
            self.assertEqual(float(np.ravel(z[0])[0]), 0.5)
            self.assertLessEqual(float(np.abs(z).max()), 0.5)
            n = int(round(44100 * PT.FADE_END_MS / 1000.0))
            self.assertTrue(np.array_equal(z[:-n], y[:-n]))                      # only the tail is touched
        self.assertEqual(PT.fade_end(np.ones(3, np.float32), 44100).shape, (3,))   # shorter than the fade

    def test_sustained_sketches_do_not_end_in_a_click(self):
        path = save(_ST["s16"].sheet, "fade.json")
        for role in ("pad", "comp", "arp"):
            out = self.fresh()
            cli("--sheet", path, "--role", role, "--takes", 1, "--out", out)
            y, sr = sf.read(out / "part-1" / "take-1-sketch.wav")
            tm = S.timemap(_ST["s16"].sheet)
            self.assertEqual(len(y), int(round(float(tm.sec(S.grid(_ST["s16"].sheet).end)) * sr)), role)
            self.assertLess(float(np.abs(y[-1]).max()), 1e-3, role)
            self.assertLess(audio.true_peak_db(y, sr), -1.0 + 1e-6, role)

    # ---- the hook's promise, as measured
    def test_a_hook_comes_back_with_its_rhythm_fitted_to_the_chord_it_finds(self):
        sh = S.new_sheet("typed", 100, "4/4", "D minor", "Dm Am F", "chorus 4, verse 4, chorus 4")
        secs = [s for s in sh["sections"] if s["name"] == "chorus"]
        self.assertEqual(len(secs), 2)
        c0 = S.chord_at(sh, S.grid(sh).start(secs[0]["bar0"]))["label"]
        c1 = S.chord_at(sh, S.grid(sh).start(secs[1]["bar0"]))["label"]
        self.assertNotEqual(c0, c1)                                              # the two choruses open on different chords
        for take in (1, 2, 3):
            ctx, tk = make(sh, take, role="hook", motif_seed=7)
            got = []
            for sec in secs:
                a = ctx.grid.start(sec["bar0"])
                got.append([n for n in tk.grid_part.notes if a <= n.start_beat < a + 4.0])
            self.assertTrue(got[0] and got[1])
            rhythm = [[(round(n.start_beat - ctx.grid.start(sec["bar0"]), 4), round(n.length_beat, 4)) for n in ns] for sec, ns in zip(secs, got)]
            self.assertEqual(rhythm[0], rhythm[1], f"take {take}: same rhythm")
            for sec, ns in zip(secs, got):
                for n in ns:
                    if any(abs(n.start_beat - ctx.grid.start(sec["bar0"]) - x) < 1e-9 for x in PT.strong_beats(4.0)):
                        self.assertIn(n.pitch % 12, chord_pcs_at(sh, n.start_beat + 0.01))

    def test_the_words_do_not_promise_an_unchanged_motif(self):
        root = Path(PT.__file__).resolve().parents[2]
        text = PT.__doc__ + (root / "hypnomix" / "app" / "wiki" / "articles" / "30-part.html").read_text(encoding="utf-8")
        self.assertNotIn("unchanged", text)
        self.assertIn("fitted to the chord", text)

    # ---- a melody's leaps are followed by a step back (forced cases, not luck)
    def test_a_forced_leap_is_followed_by_a_step_the_other_way(self):
        scale = [0, 2, 4, 5, 7, 9, 11]
        def item(strong, tones, t, end=False):
            return {"strong": strong, "end": end, "tones": tones, "pool": scale, "run": 0, "t": t}
        # C then G within C4..G4: the only way from one to the other is a leap of a fifth
        up = PT.melody_dp([item(True, [0], 0.0), item(True, [7], 0.5), item(False, [], 1.0)], 60, 67, 0.3, "free")
        self.assertEqual(up[:2], [60, 67])
        self.assertTrue(-2 <= up[2] - up[1] <= -1, up)
        down = PT.melody_dp([item(True, [7], 0.0), item(True, [0], 0.5), item(False, [], 1.0)], 60, 67, 0.3, "free")
        self.assertEqual(down[:2], [67, 60])
        self.assertTrue(1 <= down[2] - down[1] <= 2, down)

    def test_the_leap_count_sees_a_leap_that_is_not_recovered(self):
        ctx = PT.build(_ST["s16"].sheet, vals(role="counter"), 1)
        def mk(pitches):
            return [N.Note(4.0 + i * 0.5, 0.4, p, 80, 0, "") for i, p in enumerate(pitches)]
        for pitches, leaps, back in (([60, 67, 65], 1, 1), ([60, 67, 69], 1, 0), ([67, 60, 62], 1, 1), ([60, 67, 60], 2, 0),
                                     ([60, 62, 64], 0, 0)):
            m = PT.measure(ctx, mk(pitches), mk(pitches), {})
            self.assertEqual((m["leaps"], m["leaps_recovered"]), (leaps, back), pitches)

    # ---- --follow-kick low: the floor is said
    def test_a_low_follow_kick_says_how_low_it_could_go(self):
        path = save(_ST["s16"].sheet, "floor.json")
        low = cli("--sheet", path, "--role", "bass", "--follow-kick", 0.2, "--takes", 1)
        self.assertIn("is lower than this song lets it go", low)
        j = run_json("--sheet", path, "--role", "bass", "--follow-kick", 0.2, "--takes", 1)
        m = j["takes_made"][0]["measure"]
        share = m["on_kick_slot"] / float(m["kick_bar_notes"])
        self.assertGreater(share, 0.23)                                            # it really is above what was asked
        self.assertIn("%s%%" % int(round(share * 100)), low)                        # and the report names the share reached
        for f in (0.6, 0.85, 1.0):
            text = cli("--sheet", path, "--role", "bass", "--follow-kick", f, "--takes", 1)
            self.assertNotIn("lets it go", text, f)



if __name__ == "__main__":
    unittest.main()
