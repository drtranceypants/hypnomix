"""hypnomix drums: styles as data, density, backbeat, fills, odd meters, around a song, determinism, lock, files.

Everything is built in temporary folders from the shared synthetic song; no audio is stored in the repository.
"""
import contextlib
import copy
import io
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import CreateError, audio, drums, notes as N, params as P, sheet as S, smf   # noqa: E402

_SONG = {}


def song():
    if "s" not in _SONG:
        _SONG["s"] = F.song(bars=16)
    return _SONG["s"]


def vals(**kw):
    return P.from_dict(kw, drums.PARAMS, drums.PRESETS)


def plain(style="straight rock", bars=8, form="", meter="", **kw):
    """A from-nothing sheet, its style, and the context for it."""
    v = vals(style=style, bars=bars, form=form, meter=meter, **kw)
    sheet, st, _ = drums.sheet_from_options(v)
    v["style"] = st["id"] if v["style"] == "auto" else v["style"]
    return sheet, drums.build(sheet, v, 1)


def cli(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        drums.main([str(a) for a in args])
    return buf.getvalue()


def slot_of(ctx, note):
    bar = drums.note_bar(note, ctx.grid, ctx.tm)
    return bar, int(round((note.start_beat - ctx.grid.start(bar)) * 12))


def make(ctx, take=1, **kw):
    return drums.make_take(ctx, take, **kw)


class StylesTest(unittest.TestCase):
    def test_at_least_twelve_styles_with_sound_patterns(self):
        st = drums.styles()
        self.assertGreaterEqual(len(st), 12)
        for name, s in st.items():
            num, den = s["meter"]
            n_slots = int(round(num * 48 / den))
            self.assertEqual(n_slots % s["step"], 0, name)
            for piece, pat in s["patterns"].items():
                self.assertIn(piece, drums.PATTERN_ORDER, f"{name}: {piece}")
                chars = drums.clean_pattern(pat)
                self.assertEqual(len(chars) * s["step"], n_slots, f"{name} {piece}: {len(chars)} characters")
                self.assertTrue(re.match(r"^[.1-9]+$", chars), f"{name} {piece}")
            if drums.clean_pattern(s.get("ghost")):
                self.assertEqual(len(drums.clean_pattern(s["ghost"])) * s["step"], n_slots, name)
            self.assertIn(s["backbeat"], s["patterns"], name)
            self.assertIn("9", drums.clean_pattern(s["patterns"][s["backbeat"]]), f"{name}: the backbeat needs an anchor")
            self.assertTrue(set(s["kit"]) <= set(drums.PIECES), name)
            self.assertTrue(s["desc"] and len(s["tempo"]) == 2)

    def test_the_required_feels_are_there(self):
        names = set(drums.styles())
        for want in ("straight rock", "half-time", "four on the floor", "boom bap", "shuffle", "funk sixteenths", "train beat",
                     "ballad", "waltz", "six-eight", "five-four", "seven-eight", "brushes-style sparse"):
            self.assertIn(want, names)

    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(drums.PARAMS, drums.PRESETS), [])

    def test_every_style_makes_a_take_in_its_own_meter(self):
        for name, s in drums.styles().items():
            sheet, ctx = plain(name, bars=4)
            tk = make(ctx)
            self.assertGreater(len(tk.part.notes), 4, name)
            self.assertEqual(sheet["meter"], list(s["meter"]))
            self.assertAlmostEqual(ctx.grid.length(1), drums.bar_beats(s), places=9, msg=name)

    def test_the_list_prints(self):
        text = cli("--styles")
        self.assertIn("boom bap", text)
        self.assertIn("7/8", text)


class DensityAndShapeTest(unittest.TestCase):
    def count(self, d, seed):
        v = vals(style="straight rock", bars=16, form="verse 16@0.5", density=d, fills="none", ghosts=0.0, vary=0)
        sheet, st, _ = drums.sheet_from_options(v)
        ctx = drums.build(sheet, v, seed)
        return len(make(ctx).part.notes)

    def test_note_counts_follow_density(self):
        for seed in (1, 2, 3):
            a, b, c = (self.count(d, seed) for d in (0.1, 0.5, 0.9))
            self.assertLessEqual(a, b)
            self.assertLessEqual(b, c)
        low = sum(self.count(0.1, s) for s in (1, 2, 3))
        mid = sum(self.count(0.5, s) for s in (1, 2, 3))
        high = sum(self.count(0.9, s) for s in (1, 2, 3))
        self.assertLess(low, mid)
        self.assertLess(mid, high)

    def test_backbone_stays_at_zero_density(self):
        v = vals(style="straight rock", bars=8, form="verse 8@0.6", density=0.0, fills="none", ghosts=0.0, vary=0, follow=0.0)
        sheet, st, _ = drums.sheet_from_options(v)
        ctx = drums.build(sheet, v, 1)
        tk = make(ctx)
        kicks = [n for n in tk.part.notes if n.pitch == 36]
        snares = [n for n in tk.part.notes if n.pitch == 38]
        self.assertEqual(len(snares), 16)              # the 9s of the snare pattern: two a bar
        self.assertGreaterEqual(len(kicks), 8)

    def test_backbeat_present_where_the_style_says(self):
        for name, s in drums.styles().items():
            v = vals(style=name, bars=4, form="verse 4@0.7", fills="none", ghosts=0.0, vary=0)
            sheet, st, _ = drums.sheet_from_options(v)
            ctx = drums.build(sheet, v, 1)
            tk = make(ctx)
            n_slots = drums.bar_slots_of(s)
            digits = drums.pattern_digits(s["patterns"][s["backbeat"]], s["step"], n_slots)
            want = [int(i) for i in np.nonzero(digits >= 9)[0]]
            pitch = drums.PITCH[s["backbeat"]]
            for bar in range(1, 5):
                got = {int(round((n.start_beat - ctx.grid.start(bar)) * 12))
                       for n in tk.grid_part.notes if n.pitch == pitch and ctx.grid.locate(n.start_beat)[0] == bar}
                for slot in want:
                    self.assertIn(slot, got, f"{name}: bar {bar} backbeat slot {slot}")

    def test_energy_drops_a_quiet_section_to_hats_and_opens_a_loud_one(self):
        s = song()
        ctx = drums.build(s.sheet, vals(fills="none"), 1)
        tk = make(ctx)
        for bar in (1, 2, 3, 4):                                           # intro, energy 0.3
            pitches = {n.pitch for n in tk.part.notes if drums.note_bar(n, ctx.grid, ctx.tm) == bar}
            self.assertEqual(pitches, {42}, f"bar {bar}")
        per_bar = {b: sum(1 for n in tk.part.notes if drums.note_bar(n, ctx.grid, ctx.tm) == b) for b in range(1, 17)}
        self.assertGreater(per_bar[13], per_bar[2] * 2)
        loud = {n.pitch for n in tk.part.notes if drums.note_bar(n, ctx.grid, ctx.tm) >= 11}
        self.assertTrue({36, 38, 42} <= loud)
        flat = drums.build(s.sheet, vals(fills="none", follow=0.0), 1)
        tf = make(flat)
        self.assertTrue({36, 38} <= {n.pitch for n in tf.part.notes if drums.note_bar(n, flat.grid, flat.tm) == 2})

    def test_syncopation_pushes_notes_off_the_beat(self):
        def off_share(sync):
            v = vals(style="straight rock", bars=64, form="verse 64@0.6", syncopation=sync, fills="none", ghosts=0.0, vary=1,
                     density=0.7)
            sheet, st, _ = drums.sheet_from_options(v)
            ctx = drums.build(sheet, v, 1)
            tk = make(ctx)
            ks = [slot_of(ctx, n)[1] for n in tk.part.notes if n.pitch == 36]
            return sum(1 for s in ks if s % 12 != 0) / float(len(ks))
        self.assertLess(off_share(0.0), off_share(0.5))
        self.assertLess(off_share(0.5), off_share(1.0))

    def test_ghosts_only_when_asked(self):
        def ghost_count(g):
            v = vals(style="funk sixteenths", bars=8, form="verse 8@0.6", ghosts=g, fills="none")
            sheet, st, _ = drums.sheet_from_options(v)
            ctx = drums.build(sheet, v, 1)
            return sum(1 for n in make(ctx).part.notes if n.tag == "ghost")
        self.assertEqual(ghost_count(0.0), 0)
        self.assertGreater(ghost_count(0.6), 0)
        self.assertGreater(ghost_count(1.0), ghost_count(0.3))

    def test_ghosts_are_quiet_and_never_on_a_played_snare(self):
        v = vals(style="funk sixteenths", bars=8, form="verse 8@0.6", ghosts=1.0, fills="none", vary=0)
        sheet, st, _ = drums.sheet_from_options(v)
        ctx = drums.build(sheet, v, 1)
        tk = make(ctx)
        slots = {}
        for n in tk.grid_part.notes:
            if n.pitch == 38:
                slots.setdefault((ctx.grid.locate(n.start_beat)[0], round((n.start_beat - ctx.grid.start(ctx.grid.locate(n.start_beat)[0])) * 12)), []).append(n)
        for key, group in slots.items():
            self.assertEqual(len(group), 1, key)
        ghosts = [n for n in tk.part.notes if n.tag == "ghost"]
        self.assertTrue(ghosts)
        self.assertLess(max(n.vel for n in ghosts), 50)

    def test_variation_breathes_but_vary_zero_loops(self):
        def bars_of(vary):
            v = vals(style="straight rock", bars=8, form="verse 8@0.6", vary=vary, ghosts=0.0, fills="none", density=0.5)
            sheet, st, _ = drums.sheet_from_options(v)
            ctx = drums.build(sheet, v, 1)
            tk = make(ctx)
            out = {}
            for n in tk.grid_part.notes:
                bar = ctx.grid.locate(n.start_beat)[0]
                out.setdefault(bar, set()).add((n.pitch, round((n.start_beat - ctx.grid.start(bar)) * 12)))
            return out
        loop = bars_of(0)
        self.assertTrue(all(loop[b] == loop[1] for b in range(1, 9)))
        vary = bars_of(4)
        self.assertEqual(vary[1], vary[2])
        self.assertEqual(vary[1], vary[3])
        self.assertEqual(vary[5], vary[1])
        self.assertNotEqual(vary[4], vary[1])

    def test_kit_limits_the_pieces(self):
        v = vals(style="straight rock", bars=8, form="intro 2, verse 6@0.7", kit="kick,snare")
        sheet, st, _ = drums.sheet_from_options(v)
        ctx = drums.build(sheet, v, 1)
        pitches = {n.pitch for n in make(ctx).part.notes}
        self.assertTrue(pitches <= {36, 38}, pitches)
        with self.assertRaises(CreateError):
            drums.parse_kit("kick,banjo")

    def test_a_piece_the_style_lacks_can_be_asked_for(self):
        v = vals(style="straight rock", bars=8, form="verse 8@0.7", kit="kick,clap,shaker,hat", fills="none")
        sheet, st, _ = drums.sheet_from_options(v)
        ctx = drums.build(sheet, v, 1)
        pitches = {n.pitch for n in make(ctx).part.notes}
        self.assertTrue({36, 39, 70, 42} <= pitches, pitches)

    def test_swing_moves_the_offbeat_eighth(self):
        def mean_frac(swing):
            v = vals(style="boom bap", bars=8, form="verse 8@0.6", swing=swing, fills="none", vary=0)
            sheet, st, _ = drums.sheet_from_options(v)
            ctx = drums.build(sheet, v, 1)
            tk = make(ctx)
            fr = [(n.start_beat - ctx.grid.start(1)) % 1.0 for n in tk.part.notes if n.pitch == 42]
            off = [f for f in fr if 0.3 < f < 0.9]
            return float(np.mean(off)), ctx
        straight, _ = mean_frac("0.5")
        hard, ctx = mean_frac("0.667")
        self.assertAlmostEqual(straight, 0.5, delta=0.03)
        self.assertAlmostEqual(hard, 0.667, delta=0.03)
        self.assertEqual(ctx.swing_src, "you set")
        sheet, ctx2 = plain("boom bap", bars=4)
        self.assertEqual(ctx2.swing, 0.58)                                  # the style's own
        with self.assertRaises(CreateError):
            drums.swing_for(None, drums.styles()["boom bap"], "1.2")
        self.assertEqual(drums.swing_for(None, drums.styles()["shuffle"], "0.6")[0], 0.5)       # triplet styles carry their own
        self.assertIn("not used", drums.swing_for(None, drums.styles()["six-eight"], "auto")[1])

    def test_swing_is_taken_from_the_songs_own_feel(self):
        s = F.song(bars=8, swing=0.6, form="verse 8")
        ctx = drums.build(s.sheet, vals(style="straight rock"), 1)
        self.assertAlmostEqual(ctx.swing, 0.6, places=6)
        self.assertIn("measured", ctx.swing_src)


class EuclidTest(unittest.TestCase):
    def test_even_spread(self):
        self.assertEqual(drums.euclid_slots(3, 8, 0, 48), [0, 18, 36])
        self.assertEqual(len(drums.euclid_slots(5, 8, 0, 48)), 5)
        self.assertEqual(drums.euclid_slots(0, 8, 0, 48), [])
        self.assertEqual(drums.euclid_slots(4, 4, 0, 48), [0, 12, 24, 36])
        a = drums.euclid_slots(3, 8, 0, 48)
        b = drums.euclid_slots(3, 8, 1, 48)
        self.assertNotEqual(a, b)

    def test_euclid_replaces_the_style_for_chosen_pieces(self):
        v = vals(style="straight rock", bars=6, form="verse 6@0.7", euclid="kick=3,8; hat=7,16,2", fills="none", ghosts=0.0, vary=0)
        sheet, st, _ = drums.sheet_from_options(v)
        ctx = drums.build(sheet, v, 1)
        tk = make(ctx)
        for bar in range(1, 7):
            inb = [n for n in tk.part.notes if drums.note_bar(n, ctx.grid, ctx.tm) == bar]
            self.assertEqual(sum(1 for n in inb if n.pitch == 36), 3)
            self.assertEqual(sum(1 for n in inb if n.pitch == 42), 7)
            self.assertEqual(sum(1 for n in inb if n.pitch == 38), 2)         # the snare is still the style's

    def test_euclid_for_odd_meters_and_bad_text(self):
        v = vals(style="seven-eight", bars=4, form="verse 4@0.7", euclid="kick=3,7", fills="none", vary=0)
        sheet, st, _ = drums.sheet_from_options(v)
        ctx = drums.build(sheet, v, 1)
        tk = make(ctx)
        self.assertEqual(sum(1 for n in tk.part.notes if n.pitch == 36), 12)
        for bad in ("kick", "kick=9,8", "banjo=1,4", "kick=1,100"):
            with self.assertRaises(CreateError, msg=bad):
                drums.parse_euclid(bad)


class FillsTest(unittest.TestCase):
    def test_fills_land_before_section_changes(self):
        s = song()
        ctx = drums.build(s.sheet, vals(fills="sections", fill_length=2.0), 1)
        self.assertEqual(ctx.fill_bars, [4, 10])
        tk = make(ctx)
        fills = [n for n in tk.part.notes if n.tag == "fill"]
        self.assertTrue(fills)
        self.assertEqual({drums.note_bar(n, ctx.grid, ctx.tm) for n in fills}, {4, 10})
        for n in fills:
            bar = drums.note_bar(n, ctx.grid, ctx.tm)
            self.assertGreaterEqual(n.start_beat, ctx.grid.start(bar) + 2.0 - 0.1)         # the last two beats
            self.assertLess(n.start_beat, ctx.grid.start(bar + 1))
        # and the song's section starts are bars 5 and 11
        self.assertEqual([sec["bar0"] for sec in s.sheet["sections"]][1:], [5, 11])
        # a crash opens the loud section
        crashes = [n for n in tk.part.notes if n.pitch == 49]
        self.assertEqual([drums.note_bar(n, ctx.grid, ctx.tm) for n in crashes], [11])

    def test_no_fills_means_none_and_every_n_bars(self):
        s = song()
        none = make(drums.build(s.sheet, vals(fills="none"), 1))
        self.assertFalse([n for n in none.part.notes if n.tag == "fill"])
        ctx4 = drums.build(s.sheet, vals(fills="every4"), 1)
        self.assertEqual(ctx4.fill_bars, [4, 8, 12])                       # not the last bar: nothing follows it
        tk4 = make(ctx4)
        self.assertEqual({drums.note_bar(n, ctx4.grid, ctx4.tm) for n in tk4.part.notes if n.tag == "fill"}, {4, 8, 12})
        ctx8 = drums.build(s.sheet, vals(fills="every8"), 1)
        self.assertEqual(ctx8.fill_bars, [8])

    def test_fill_length_and_the_fill_replaces_the_groove(self):
        s = song()
        for beats in (1.0, 2.0, 4.0):
            ctx = drums.build(s.sheet, vals(fills="sections", fill_length=beats), 1)
            tk = make(ctx)
            fills = [n for n in tk.part.notes if n.tag == "fill" and drums.note_bar(n, ctx.grid, ctx.tm) == 10]
            first = min(n.start_beat for n in fills) - ctx.grid.start(10)
            self.assertGreaterEqual(first, 4.0 - beats - 0.1, beats)
            self.assertLess(first, 4.0 - beats + 0.5, beats)
            late = [n for n in tk.part.notes if drums.note_bar(n, ctx.grid, ctx.tm) == 10 and n.tag != "fill"
                    and n.start_beat - ctx.grid.start(10) >= 4.0 - beats + 0.1]
            self.assertEqual(late, [], f"the groove still plays under a {beats}-beat fill")

    def test_a_kit_with_nothing_to_fill_with_says_so(self):
        s = song()
        ctx = drums.build(s.sheet, vals(fills="sections", kit="kick,hat"), 1)
        tk = make(ctx)
        self.assertFalse([n for n in tk.part.notes if n.tag == "fill"])
        self.assertTrue(any("nothing" in x or "no snare" in x for x in ctx.notes))


class MetersTest(unittest.TestCase):
    def test_odd_meters_have_the_right_bar_length(self):
        for name, beats, meter in (("waltz", 3.0, [3, 4]), ("six-eight", 3.0, [6, 8]), ("five-four", 5.0, [5, 4]),
                                   ("seven-eight", 3.5, [7, 8]), ("slow twelve-eight", 6.0, [12, 8])):
            v = vals(style=name, bars=8, form="verse 4@0.6, chorus 4@0.8", fills="sections")
            sheet, st, _ = drums.sheet_from_options(v)
            ctx = drums.build(sheet, v, 1)
            self.assertEqual(sheet["meter"], meter, name)
            self.assertEqual([b["beats"] for b in sheet["bars"]], [beats] * 8, name)
            self.assertAlmostEqual(ctx.grid.end, 8 * beats, places=9)
            tk = make(ctx)
            for n in tk.grid_part.notes:                                        # every note is on the grid inside its own bar
                bar, pos = ctx.grid.locate(n.start_beat)
                self.assertLess(pos, beats - 1e-9, f"{name}: {n}")
                self.assertAlmostEqual(pos * 12, round(pos * 12), places=6)
            for n in tk.part.notes:
                self.assertLess(n.start_beat, ctx.grid.end + 0.1)
                self.assertGreaterEqual(n.start_beat, 0.0)
            ks = [n for n in tk.grid_part.notes if n.pitch == 36 and ctx.grid.locate(n.start_beat)[1] == 0.0]
            self.assertEqual(len(ks), 8, f"{name}: a kick on every downbeat")      # the 9 on beat one of each bar

    def test_the_midi_file_carries_the_meter_and_the_length(self):
        for name, meter in (("seven-eight", (7, 8)), ("six-eight", (6, 8)), ("waltz", (3, 4)), ("five-four", (5, 4))):
            sheet, ctx = plain(name, bars=4)
            tk = make(ctx)
            with tempfile.TemporaryDirectory() as td:
                path = Path(td) / "x.mid"
                smf.write_smf(path, [tk.part], ctx.tm, meter=ctx.meter)
                parts, tm, got = smf.read_smf(path)
            self.assertEqual(tuple(got), meter, name)
            self.assertEqual(len(parts[0].notes), len(tk.part.notes), name)

    def test_a_style_that_does_not_fit_the_song_is_refused(self):
        s = song()
        with self.assertRaises(CreateError) as cm:
            drums.build(s.sheet, vals(style="waltz"), 1)
        self.assertIn("3/4", str(cm.exception))
        sheet, st, _ = drums.sheet_from_options(vals(style="waltz", meter="7/8"))
        with self.assertRaises(CreateError):
            drums.build(sheet, vals(style="waltz"), 1)

    def test_auto_picks_a_style_for_the_meter(self):
        sheet, st, _ = drums.sheet_from_options(vals(meter="7/8", bars=4))
        self.assertEqual(st["id"], "seven-eight")
        sheet, st, _ = drums.sheet_from_options(vals(meter="6/8", bars=4))
        self.assertEqual(st["id"], "six-eight")
        ctx = drums.build(song().sheet, vals(), 1)
        self.assertEqual(ctx.style["id"], "straight rock")

    def test_auto_follows_the_sheets_meter_not_just_its_bar_length(self):
        sheet, st, _ = drums.sheet_from_options(vals(style="six-eight", bars=4))
        ctx = drums.build(sheet, vals(), 1)                              # style auto, a 6/8 sheet
        self.assertEqual(ctx.style["id"], "six-eight")
        sheet3, st3, _ = drums.sheet_from_options(vals(style="waltz", bars=4))
        self.assertEqual(drums.build(sheet3, vals(), 1).style["id"], "waltz")

    def test_a_lock_past_the_end_is_refused_without_a_sheet_too(self):
        with tempfile.TemporaryDirectory() as td, self.assertRaises(CreateError):
            cli("--bars", 4, "--lock", "9", "--out", td)

    def test_a_meter_change_in_the_song_cuts_the_pattern(self):
        s = F.song(bars=8)
        sheet = json.loads(json.dumps(s.sheet))
        # make bar 5 a 3-beat bar and shift the rest
        beat = 0.0
        for b in sheet["bars"]:
            b["beats"] = 3.0 if b["n"] == 5 else 4.0
            b["beat0"] = beat
            beat += b["beats"]
            for c in b["chords"]:
                c["len_tw"] = min(c["len_tw"], int(b["beats"] * 12) - c["tw"])
        ctx = drums.build(sheet, vals(fills="none"), 1)
        self.assertTrue(any("not 4 beats" in x for x in ctx.notes))
        tk = make(ctx)
        inb = [n for n in tk.grid_part.notes if ctx.grid.locate(n.start_beat)[0] == 5]
        self.assertTrue(inb)
        for n in inb:
            self.assertLess(ctx.grid.locate(n.start_beat)[1], 3.0)


class FeelTest(unittest.TestCase):
    def test_the_songs_own_habits_are_used(self):
        s = song()
        ctx = drums.build(s.sheet, vals(fills="none"), 1)
        offsets = {"kick": [], "snare": [], "hat": []}
        for bp in ctx.plan:
            recs = drums.gen_bar(ctx, bp, 1)
            for note, slot in drums.humanise_bar(ctx, bp, recs, 1):
                piece = {36: "kick", 38: "snare", 42: "hat"}.get(note.pitch)
                if piece and slot % 12 == 0:
                    b0 = drums.beat_of(ctx, bp, slot)
                    offsets[piece].append(float(ctx.tm.beats_to_ms(note.start_beat - b0, b0)))
        self.assertAlmostEqual(float(np.mean(offsets["snare"])), 8.0, delta=0.2)           # the fixture's snare sits 8 ms late
        self.assertAlmostEqual(float(np.mean(offsets["kick"])), 0.0, delta=0.2)
        self.assertAlmostEqual(float(np.mean(offsets["hat"])), -4.0, delta=0.2)
        self.assertLess(float(np.std(offsets["snare"])), 0.2)                              # a tight song gets no extra looseness

    def test_defaults_are_small_white_and_said(self):
        sheet, ctx = plain("straight rock", bars=64, form="verse 64@0.6", fills="none", ghosts=0.0)
        got = []
        for bp in ctx.plan:
            recs = [r for r in drums.gen_bar(ctx, bp, 1) if r["piece"] == "hat" and r["slot"] == 0]
            for note, slot in drums.humanise_bar(ctx, bp, recs, 1):
                got.append(float(ctx.tm.beats_to_ms(note.start_beat - drums.beat_of(ctx, bp, slot), drums.beat_of(ctx, bp, slot))))
        g = np.array(got)
        self.assertLessEqual(float(np.max(np.abs(g))), 9.001)                              # 3 standard deviations of 3 ms
        self.assertAlmostEqual(float(np.mean(g)), 0.0, delta=1.5)
        r1 = float(np.corrcoef(g[:-1], g[1:])[0, 1])
        self.assertLess(abs(r1), 0.35)                                                       # white: no drift from one bar to the next
        self.assertTrue(any("no measurement" in x for x in ctx.feel.describe()))

    # ---- the checker's repair round: the jitter ceiling and the shared feel layer
    def _loose_sheet(self, jitter):
        sheet = copy.deepcopy(song().sheet)
        for role in ("kick", "snare", "hat"):
            sheet["feel"]["roles"][role]["jitter_ms"] = float(jitter)
        return sheet

    def _hat_offsets(self, ctx, take=1):
        got = []
        for bp in ctx.plan:
            recs = [r for r in drums.gen_bar(ctx, bp, take) if r["piece"] == "hat" and r["slot"] % 12 == 0]
            for note, slot in drums.humanise_bar(ctx, bp, recs, take):
                b0 = drums.beat_of(ctx, bp, slot)
                got.append(float(ctx.tm.beats_to_ms(note.start_beat - b0, b0)))
        return np.array(got)

    def test_white_jitter_is_capped_at_the_shared_ceiling_however_loose_the_song(self):
        ceiling = drums.SD_CAP_MS
        self.assertEqual(ceiling, 8.0)
        for shared in (drums.SHARED, None):                       # with the shared layer, and with the local copy of its rules
            with mock.patch.object(drums, "SHARED", shared):
                ctx = drums.build(self._loose_sheet(20.0), vals(fills="none", density=1.0, follow=0.0), 1)
                got = np.concatenate([self._hat_offsets(ctx, t) for t in range(1, 5)]) - (-4.0)     # the fixture's hat habit is -4 ms
                self.assertGreater(len(got), 100)
                self.assertLessEqual(float(np.std(got)), ceiling * ctx.jitter_share * 1.15, shared)
                self.assertLessEqual(float(np.max(np.abs(got))), 3.0 * ceiling * ctx.jitter_share + 0.01, shared)
                self.assertGreater(float(np.std(got)), 1.0, "some jitter is still added")
                self.assertTrue(any("20 ms" in x and "at most 8 ms" in x for x in ctx.feel.describe()), ctx.feel.describe())

    def test_a_song_looser_than_the_ceiling_is_said_in_the_report(self):
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "loose.json"
            S.save(sp, self._loose_sheet(20.0))
            text = cli("--sheet", sp, "--takes", 1)
        self.assertIn("at most 8 ms of it is ever added", text)

    def test_the_shared_feel_layer_is_used_and_agrees_with_the_local_rules(self):
        self.assertIsNotNone(drums.SHARED, "hypnomix.create.humanise is part of the package")
        sheet = self._loose_sheet(6.0)
        calls = []
        real = drums.SHARED.apply

        def spy(*a, **k):
            calls.append(1)
            return real(*a, **k)

        with mock.patch.object(drums.SHARED, "apply", spy):
            ctx = drums.build(sheet, vals(fills="none"), 1)
            with_shared = make(ctx).part.notes
        self.assertGreater(len(calls), 20)
        with mock.patch.object(drums, "SHARED", None):
            ctx2 = drums.build(sheet, vals(fills="none"), 1)
            local = make(ctx2).part.notes
        self.assertEqual(len(with_shared), len(local))
        for a, b in zip(with_shared, local):
            self.assertEqual((a.pitch, a.vel), (b.pitch, b.vel))
            self.assertAlmostEqual(a.start_beat, b.start_beat, places=3)

    def test_without_the_shared_layer_the_tool_still_works_and_stays_white(self):
        with mock.patch.object(drums, "SHARED", None):
            sheet, ctx = plain("straight rock", bars=64, form="verse 64@0.6", fills="none", ghosts=0.0)
            self.assertIsNone(ctx.profile)
            g = self._hat_offsets(ctx)
            self.assertGreater(float(np.std(g)), 0.5)
            self.assertLessEqual(float(np.max(np.abs(g))), 3.0 * 3.0 + 0.001)
            self.assertLess(abs(float(np.corrcoef(g[:-1], g[1:])[0, 1])), 0.35)

    def test_a_shared_layer_that_answers_wrongly_falls_back_and_says_so(self):
        broken = mock.Mock()
        broken.apply = mock.Mock(side_effect=TypeError("changed"))
        broken.profile_of = drums.SHARED.profile_of
        broken.DEFAULT_AMOUNTS = drums.SHARED.DEFAULT_AMOUNTS
        with mock.patch.object(drums, "SHARED", broken):
            ctx = drums.build(song().sheet, vals(fills="none"), 1)
            tk = make(ctx)
        self.assertGreater(len(tk.part.notes), 100)
        self.assertTrue(any("shared feel layer did not answer" in x for x in ctx.notes))

    def test_velocities_stay_in_midi_range(self):
        s = song()
        ctx = drums.build(s.sheet, vals(density=1.0, fills="every4"), 1)
        for n in make(ctx).part.notes:
            self.assertTrue(1 <= n.vel <= 127)
            self.assertGreaterEqual(n.start_beat, 0.0)


class AroundTest(unittest.TestCase):
    def setUp(self):
        self.s = song()
        self.ctx = drums.build(self.s.sheet, vals(around=True, ghosts=0.6), 1)
        self.info = drums.song_hits(self.ctx)

    def test_never_within_30_ms_of_a_hit_the_song_has(self):
        times = self.info[0]
        self.assertGreater(len(times), 200)
        for take in (1, 2, 3):
            tk = make(self.ctx, take, around_info=self.info)
            self.assertGreater(len(tk.part.notes), 30)
            secs = self.ctx.tm.sec(np.array([n.start_beat for n in tk.part.notes]))
            for t in secs:
                self.assertGreater(float(np.min(np.abs(times - t))), 0.030, f"take {take}")

    def test_adds_layers_without_touching_what_is_there(self):
        tk = make(self.ctx, 1, around_info=self.info)
        pitches = {n.pitch for n in tk.part.notes}
        self.assertIn(70, pitches)                                  # a shaker layer
        self.assertNotIn(36, pitches)                               # it never plays a kick of its own
        self.assertTrue([n for n in tk.part.notes if n.tag == "ghost"])
        self.assertGreater(tk.dropped, 0)                           # many of the grid's places were already taken
        self.assertEqual(sum(tk.dropped_by.values()), tk.dropped)

    def test_ghosts_sit_only_in_bars_where_the_song_has_a_snare(self):
        tk = make(self.ctx, 1, around_info=self.info)
        sn_bars = self.info[1]
        for n in tk.part.notes:
            if n.tag == "ghost":
                self.assertIn(drums.note_bar(n, self.ctx.grid, self.ctx.tm), sn_bars)

    def test_fills_go_into_the_section_changes(self):
        tk = make(self.ctx, 1, around_info=self.info)
        bars = {drums.note_bar(n, self.ctx.grid, self.ctx.tm) for n in tk.part.notes if n.tag == "fill"}
        self.assertEqual(bars, {4, 10})

    def test_layers_can_be_chosen(self):
        ctx = drums.build(self.s.sheet, vals(around=True, layers="tambourine"), 1)
        tk = make(ctx, 1, around_info=drums.song_hits(ctx))
        self.assertEqual({n.pitch for n in tk.part.notes}, {54})
        with self.assertRaises(CreateError):
            drums.parse_layers("shaker,banjo")

    def test_claps_only_where_the_backbeat_is_free(self):
        # a song with a kick and nothing else on the backbeat: the claps fit
        sheet = json.loads(json.dumps(self.s.sheet))
        sheet["hits"]["snare"] = []
        sheet["hits"]["hat"] = []
        ctx = drums.build(sheet, vals(around=True, layers="clap", fills="none"), 1)
        tk = make(ctx, 1, around_info=drums.song_hits(ctx))
        claps = [n for n in tk.part.notes if n.pitch == 39]
        self.assertGreater(len(claps), 10)
        for n in claps:
            self.assertIn(round((n.start_beat - ctx.grid.start(drums.note_bar(n, ctx.grid, ctx.tm))) * 12) % 48, (12, 36))

    def test_a_song_with_no_hits_gets_the_layers_on_the_grid(self):
        sheet = json.loads(json.dumps(self.s.sheet))
        sheet["hits"] = {"kick": [], "snare": [], "hat": [], "other": []}
        ctx = drums.build(sheet, vals(around=True), 1)
        info = drums.song_hits(ctx)
        self.assertEqual(info[2], 0)
        tk = make(ctx, 1, around_info=info)
        self.assertEqual(tk.dropped, 0)
        self.assertGreater(len(tk.part.notes), 20)

    def test_around_needs_the_sheet_and_ignores_euclid(self):
        with self.assertRaises(CreateError) as cm:
            cli("--around")
        self.assertIn("--sheet", str(cm.exception))
        ctx = drums.build(self.s.sheet, vals(around=True, euclid="kick=3,8"), 1)
        self.assertTrue(any("euclid" in x for x in ctx.notes))


class FilesTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self.sheet_path = self.root / "sheet.json"
        S.save(self.sheet_path, song().sheet)

    def tearDown(self):
        self._td.cleanup()

    def test_report_only_writes_nothing(self):
        out = self.root / "nothing"
        text = cli("--sheet", self.sheet_path, "--takes", 2)
        self.assertIn("Report only: nothing was written", text)
        self.assertIn("take-1.mid", text)
        self.assertIn("kick", text)                                   # the bar-by-bar grid
        self.assertFalse(out.exists())
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["sheet.json"])

    def test_out_writes_new_files_and_never_over_a_file(self):
        out = self.root / "o"
        cli("--sheet", self.sheet_path, "--takes", 2, "--out", out)
        cli("--sheet", self.sheet_path, "--takes", 2, "--out", out)
        a, b = out / "drums-1", out / "drums-2"
        for d in (a, b):
            names = sorted(p.name for p in d.iterdir())
            for want in ("take-1.mid", "take-2.mid", "take-1-sketch.wav", "take-2-sketch.wav", "manifest.json",
                         "take-1.mid.prov.json", "take-1-sketch.wav.prov.json"):
                self.assertIn(want, names)
        man = json.loads((a / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["made_by"], "made by rule, no AI model")
        self.assertEqual(len(man["takes"]), 2)
        prov = json.loads((a / "take-1.mid.prov.json").read_text(encoding="utf-8"))
        self.assertEqual(prov["seed"], 1)
        self.assertEqual(prov["command"], "hypnomix drums")
        # the midi reads back with the notes, on the drum channel
        parts, tm, meter = smf.read_smf(a / "take-1.mid")
        self.assertTrue(parts[0].is_drum)
        self.assertGreater(len(parts[0].notes), 50)
        self.assertEqual(tuple(meter), (4, 4))

    def test_a_kit_with_nothing_to_fill_with_says_so_at_the_command_line(self):
        text = cli("--sheet", self.sheet_path, "--kit", "kick,hat", "--takes", 1)
        self.assertIn("no snare, clap, rim or toms to fill with", text)
        self.assertNotIn("Fills: the last", text)
        d = json.loads(cli("--sheet", self.sheet_path, "--kit", "kick,hat", "--takes", 1, "--json"))
        self.assertEqual(d["fill_bars"], [])
        self.assertEqual(d["takes_made"][0]["fills"], [])
        self.assertTrue(any("to fill with" in w for w in d["warnings"]), d["warnings"])
        # a kit that can fill still plans them, and a snare alone is enough
        d = json.loads(cli("--sheet", self.sheet_path, "--kit", "kick,snare,hat", "--takes", 1, "--json"))
        self.assertEqual(d["fill_bars"], [4, 10])
        self.assertFalse(any("to fill with" in w for w in d["warnings"]))

    def test_the_help_says_what_it_reads(self):
        self.assertNotIn("It reads only the sheet", drums.__doc__)
        self.assertIn("with --lock the previous take's MIDI in --out", drums.__doc__)

    def _track_ticks(self, path):
        """The length in ticks of each track chunk of a MIDI file, from the delta times up to the end-of-track event."""
        data = Path(path).read_bytes()
        pos, out = 14, []
        while pos < len(data):
            size = int.from_bytes(data[pos + 4:pos + 8], "big")
            body, i, t, status = data[pos + 8:pos + 8 + size], 0, 0, 0
            while i < len(body):
                d = 0
                while True:
                    c = body[i]
                    i += 1
                    d = (d << 7) | (c & 0x7F)
                    if not c & 0x80:
                        break
                t += d
                if body[i] == 0xFF:
                    ln = body[i + 2]
                    i += 3 + ln
                else:
                    status = body[i] if body[i] & 0x80 else status
                    i += 3 if body[i] & 0x80 else 2
            out.append(t)
            pos += 8 + size
        return out

    def test_the_midi_file_is_as_long_as_the_song_even_when_the_last_bars_are_empty(self):
        out = self.root / "e"
        cli("--sheet", self.sheet_path, "--kit", "kick", "--euclid", "kick=1,4", "--takes", 1, "--out", out)
        path = out / "drums-1" / "take-1.mid"
        parts, tm, meter = smf.read_smf(path)
        ends = max(n.end for n in parts[0].notes)
        self.assertLess(ends, 62.0, "the last note ends well before the song does")
        self.assertEqual(max(self._track_ticks(path)), int(round(64.0 * 480)))

    def test_the_sketch_is_safe_and_exactly_as_long_as_the_song(self):
        out = self.root / "o"
        cli("--sheet", self.sheet_path, "--takes", 1, "--out", out, "--density", 1.0)
        y, sr = audio.load(out / "drums-1" / "take-1-sketch.wav")
        tm = S.timemap(song().sheet)
        want = int(round(float(tm.sec(64.0)) * 44100))
        self.assertLessEqual(abs(len(y) - want), 1)
        self.assertLessEqual(audio.true_peak_db(y, sr), -0.99)
        self.assertGreater(float(np.max(np.abs(y))), 0.05)

    def test_same_seed_same_bytes_and_other_seeds_differ(self):
        outs = []
        for i, seed in enumerate((3, 3, 4)):
            o = self.root / f"s{i}"
            cli("--sheet", self.sheet_path, "--takes", 2, "--seed", seed, "--out", o)
            outs.append(o / "drums-1")
        for name in ("take-1.mid", "take-2.mid", "take-1-sketch.wav"):
            self.assertEqual((outs[0] / name).read_bytes(), (outs[1] / name).read_bytes(), name)
        self.assertNotEqual((outs[0] / "take-1.mid").read_bytes(), (outs[2] / "take-1.mid").read_bytes())
        self.assertNotEqual((outs[0] / "take-1.mid").read_bytes(), (outs[0] / "take-2.mid").read_bytes())

    def test_lock_keeps_the_locked_bars_identical_across_takes(self):
        out = self.root / "o"
        cli("--sheet", self.sheet_path, "--takes", 1, "--seed", 1, "--out", out)
        cli("--sheet", self.sheet_path, "--takes", 2, "--seed", 9, "--lock", "3-4,11", "--out", out)
        first = smf.read_smf(out / "drums-1" / "take-1.mid")[0][0].notes
        ctx = drums.build(song().sheet, vals(), 1)
        locked = {3, 4, 11}

        def key(n):
            return (round(n.start_beat, 6), n.pitch, n.vel, round(n.length_beat, 6))

        def bar_notes(notes, bars):
            return sorted(key(n) for n in notes if drums.note_bar(n, ctx.grid, ctx.tm) in bars)
        for t in (1, 2):
            got = smf.read_smf(out / "drums-2" / f"take-{t}.mid")[0][0].notes
            self.assertEqual(bar_notes(got, locked), bar_notes(first, locked), f"take {t}")
            self.assertNotEqual(bar_notes(got, {5, 6, 7, 8}), bar_notes(first, {5, 6, 7, 8}), f"take {t}: the rest was made again")
        # without a previous run, a lock is one plain sentence
        with self.assertRaises(CreateError):
            cli("--sheet", self.sheet_path, "--lock", "2", "--out", self.root / "fresh")
        with self.assertRaises(CreateError):
            cli("--sheet", self.sheet_path, "--lock", "2")
        with self.assertRaises(CreateError):
            cli("--sheet", self.sheet_path, "--lock", "99", "--out", out)

    def test_lock_works_around_a_song_too(self):
        out = self.root / "o"
        cli("--sheet", self.sheet_path, "--around", "--takes", 1, "--out", out)
        cli("--sheet", self.sheet_path, "--around", "--takes", 1, "--seed", 5, "--lock", "5-6", "--out", out)
        a = smf.read_smf(out / "drums-1" / "take-1.mid")[0][0].notes
        b = smf.read_smf(out / "drums-2" / "take-1.mid")[0][0].notes
        ctx = drums.build(song().sheet, vals(), 1)
        sel = lambda ns: sorted((round(n.start_beat, 6), n.pitch, n.vel) for n in ns if drums.note_bar(n, ctx.grid, ctx.tm) in (5, 6))
        self.assertEqual(sel(a), sel(b))
        self.assertTrue(sel(a))

    def test_json_output(self):
        text = cli("--sheet", self.sheet_path, "--takes", 2, "--json")
        d = json.loads(text)
        self.assertEqual(d["command"], "hypnomix drums")
        self.assertEqual(d["style"], "straight rock")
        self.assertEqual(len(d["takes_made"]), 2)
        self.assertTrue(d["report_only"])
        self.assertEqual(d["fill_bars"], [4, 10])

    def test_without_a_sheet_the_options_make_one(self):
        text = cli("--style", "waltz", "--bars", 6, "--bpm", 90, "--takes", 1)
        self.assertIn("6 bars of 3/4", text)
        self.assertIn("no lead sheet", text)
        text = cli("--meter", "7/8", "--form", "verse 4, chorus 4", "--takes", 1)
        self.assertIn("8 bars of 7/8", text)
        self.assertIn("seven-eight", text)

    def test_options_are_ignored_with_a_sheet_and_said(self):
        text = cli("--sheet", self.sheet_path, "--bars", 3, "--takes", 1)
        self.assertIn("--bars was ignored", text)

    def test_help_is_the_docstring(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            with self.assertRaises(SystemExit) as cm:
                drums.main(["-h"])
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("FROM NOTHING", buf.getvalue())
        self.assertIn("--around", buf.getvalue())

    def test_presets_resolve(self):
        for name in drums.PRESETS:
            v = P.resolve({}, drums.PARAMS, drums.PRESETS, preset=name)
            self.assertEqual(v.preset, name)
        text = cli("--sheet", self.sheet_path, "--preset", "sparse", "--takes", 1, "--json")
        self.assertEqual(json.loads(text)["params"]["density"], 0.2)


class SpeedTest(unittest.TestCase):
    def test_thirty_two_bars_four_takes_is_quick(self):
        v = vals(style="funk sixteenths", bars=32, form="intro 4, verse 8, chorus 8, verse 4, chorus 8", fills="sections")
        sheet, st, _ = drums.sheet_from_options(v)
        t0 = time.time()
        ctx = drums.build(sheet, v, 1)
        for t in range(1, 5):
            make(ctx, t)
        dt = time.time() - t0
        print(f"\n  drums: 4 takes of 32 bars made in {dt:.2f} s")
        self.assertLess(dt, 5.0)


if __name__ == "__main__":
    unittest.main()
