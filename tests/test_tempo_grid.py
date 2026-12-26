"""A solved tempo map on a session (hypnomix/session/tempo_grid.py): played through the engine's own arithmetic (bars and
beats counted from bar 1 at 0:00, each tempo until the next), every bar line has to land where the bar was played."""
import math
import unittest

from hypnomix.session import tempo_grid as TG


def played(starts, meter=(4, 4), sure=0.9, **more):
    """A tempo_solve result: bars that follow one another at these seconds (the last number ends the last bar)."""
    num, den = meter
    q = num * 4.0 / den
    bars = [dict(index=i + 1, start=round(a, 4), end=round(b, 4), num=num, den=den, bpm=round(q * 60.0 / (b - a), 2), sure=sure,
                 kind="bar", style="straight", resolution="bar", runner_up=None) for i, (a, b) in enumerate(zip(starts[:-1], starts[1:]))]
    bpms = sorted(b["bpm"] for b in bars)
    return dict(dict(bpm=bpms[len(bpms) // 2], steady=False, resolution="bar", bars=bars, beats=[], free=[],
                     meters=[dict(start=bars[0]["start"], bar=1, num=num, den=den, sure=sure)]), **more)


def engine(points, meters):
    """second_of(bar, beat) as the engine answers it (checked against HypnoDAW's tempo_get_map: bars and beats are musical
    positions, a tempo is quarter notes a minute from its point on)."""
    def quarter(bar, beat=1):
        q, m = 0.0, meters[0]
        for b in range(1, bar + 1):
            m = next((x for x in meters if x["bar"] == b), m)
            if b < bar:
                q += m["divisions_per_bar"] * 4.0 / m["note_value"]
        return q + (beat - 1) * 4.0 / m["note_value"]
    at = [(quarter(p["bar"], p["beat"]), p["bpm"]) for p in points]

    def second_of(bar, beat=1):
        q, t = quarter(bar, beat), 0.0
        for i, (a, bpm) in enumerate(at):
            if a >= q:
                break
            t += (min(q, at[i + 1][0] if i + 1 < len(at) else q) - a) * 60.0 / bpm
        return t
    return second_of


class Lands(unittest.TestCase):
    def check(self, res, within=0.004, skip=0):
        out = TG.build(res)
        pts, meters = out["points"], out["meters"]
        self.assertEqual((pts[0]["bar"], pts[0]["beat"], meters[0]["bar"]), (1, 1, 1))
        size = {}
        for p in pts:
            self.assertTrue(20 <= p["bpm"] <= 400, p)
            self.assertIsInstance(p["beat"], int)
            m = [x for x in meters if x["bar"] <= p["bar"]][-1]
            self.assertTrue(1 <= p["beat"] <= m["divisions_per_bar"], (p, m))
            size[(p["bar"], p["beat"])] = 1
        self.assertEqual(len(size), len(pts), "two points on one beat")
        self.assertEqual(pts, sorted(pts, key=lambda p: (p["bar"], p["beat"])))
        for m in meters:
            self.assertIn(m["note_value"], (1, 2, 4, 8, 16))
        # The engine (0.6.2) puts every tempo point half a beat late once a meter began between two of its own notes, such as
        # 4/4 after one bar of 5/8. No map may ask it for that.
        for m in meters:
            q = sum(x["divisions_per_bar"] * 4.0 / x["note_value"] for n in range(1, m["bar"])
                    for x in [[y for y in meters if y["bar"] <= n][-1]])
            if any((p["bar"], p["beat"]) > (m["bar"], 1) for p in pts):
                self.assertAlmostEqual(q * m["note_value"] / 4.0 % 1.0, 0.0, msg=f"{m} begins {q} quarter notes in, with tempo points after it")
        at = engine(pts, meters)
        for p in pts:
            self.assertAlmostEqual(at(p["bar"], p["beat"]), p["time"], delta=0.0002)
        real = [b for b in res["bars"] if b["kind"] == "bar"]
        self.assertEqual(out["numbers"], sorted(set(out["numbers"])))
        for b, n in list(zip(real, out["numbers"]))[skip:]:
            self.assertAlmostEqual(at(n), b["start"], delta=within, msg=f"bar {b['index']} -> {n}")
        return out

    def test_from_zero(self):
        out = self.check(played([0.0, 2.0, 3.9, 5.95, 7.9]))
        self.assertEqual(out["numbers"], [1, 2, 3, 4])
        self.assertEqual([p["bpm"] for p in out["points"]][:2], [120, 126.316])

    def test_a_hair_after_zero_is_zero(self):
        out = self.check(played([0.008, 2.0, 3.9]), within=0.0085)
        self.assertEqual(out["numbers"], [1, 2])

    def test_pickup_of_two_beats(self):
        out = self.check(played([1.2472, 3.7515, 6.2487, 8.7456]))
        self.assertEqual(out["numbers"], [2, 3, 4])
        self.assertEqual(out["meters"], [dict(bar=1, divisions_per_bar=2, note_value=4, lead_in=True),
                                         dict(bar=2, divisions_per_bar=4, note_value=4)])
        self.assertAlmostEqual(out["points"][0]["bpm"], 96, delta=0.5)

    def test_any_first_downbeat(self):
        """The bar lines land, and the first tempo stays the song's, wherever the first downbeat is."""
        for meter in ((4, 4), (3, 4), (6, 8), (7, 8), (5, 4), (2, 2)):
            q = meter[0] * 4.0 / meter[1]
            bar = q * 60.0 / 104.0
            for k in range(1, 220):
                lead = k * 0.043
                starts = [lead + i * bar + 0.02 * math.sin(i) for i in range(6)]
                starts[0] = lead
                with self.subTest(meter=meter, lead=round(lead, 3)):
                    late = lead * 104 / 60 < (TG.LEAST_PLAYED if meter[1] <= 4 else TG.LEAST)
                    out = self.check(played(starts, meter), skip=1 if late else 0)
                    first = out["points"][0]["bpm"]
                    self.assertAlmostEqual(first, played(starts, meter)["bpm"], delta=0.35 * 104)
                    if lead * 104 / 60 > 0.8:
                        self.assertAlmostEqual(first, played(starts, meter)["bpm"], delta=0.01)
                    self.assertLessEqual(sum(1 for m in out["meters"] if m.get("lead_in")), 1)

    def test_steady_grid_keeps_one_tempo(self):
        res = played([0.004 + i * 2.0 for i in range(9)], steady=True, resolution="steady", bpm=120.0)
        out = self.check(res, within=0.013)
        self.assertEqual(out["points"], [dict(bar=1, beat=1, bpm=120.0, time=0.0)])
        self.assertEqual(out["meters"], [dict(bar=1, divisions_per_bar=4, note_value=4)])

    def test_steady_grid_after_an_intro(self):
        """Two whole bars before the first downbeat: still one tempo. Any other start: the grid is exact from there on."""
        res = played([4.0 + i * 2.0 for i in range(9)], steady=True, resolution="steady", bpm=120.0)
        out = self.check(res, within=0.001)
        self.assertEqual((len(out["points"]), out["numbers"][0]), (1, 3))
        for lead in (0.04, 0.1, 0.25, 0.7, 1.0, 1.23, 1.9, 3.31, 7.77):
            with self.subTest(lead=lead):
                late = lead * 2 < TG.LEAST
                res = played([lead + i * 2.0 for i in range(40)], steady=True, resolution="steady", bpm=120.0)
                out = self.check(res, within=0.003, skip=1 if late else 0)
                self.assertEqual((out["points"][0]["bpm"], out["points"][-1]["bpm"]), (120.0, 120.0))
                self.assertLessEqual(len(out["points"]), 3)

    def test_steady_grid_in_six_eight(self):
        """The solver counts dotted quarters there: 80 of them a minute are 120 quarter notes."""
        res = played([i * 1.5 for i in range(12)], (6, 8), steady=True, resolution="steady", bpm=80.0)
        for b in res["bars"]:
            b["bpm"] = 80.0
        out = self.check(res, within=0.002)
        self.assertEqual([p["bpm"] for p in out["points"]], [120.0])

    def test_steady_with_bars_left_out(self):
        """A breakdown without bar lines, on the same grid."""
        res = played([i * 2.0 for i in range(20)], steady=True, resolution="steady", bpm=120.0)
        res["bars"] = [b for b in res["bars"] if not 6 <= b["index"] <= 9]
        out = self.check(res, within=0.002)
        self.assertEqual(len(out["points"]), 1)
        self.assertEqual(out["numbers"][:6], [1, 2, 3, 4, 5, 10])

    def test_called_steady_but_not_on_its_grid(self):
        res = played([0, 2.0, 4.0, 6.1, 8.2, 10.4, 12.6], steady=True, resolution="steady", bpm=120.0)
        self.assertGreater(len(self.check(res)["points"]), 2)

    def test_free_passage(self):
        a = played([0.0, 2.0, 4.0, 6.0])
        for gap in (0.05, 0.2, 0.31, 0.9, 2.2, 5.0, 11.3, 40.0):
            with self.subTest(gap=gap):
                b = played([6.0 + gap + i * 1.9 for i in range(5)])
                for i, x in enumerate(b["bars"]):
                    x["index"] = 4 + i
                res = dict(a, bars=a["bars"] + [dict(index=0, start=6.0, end=6.0 + gap, num=0, den=0, bpm=0.0, sure=0.9, kind="free")] + b["bars"])
                out = self.check(res)
                if gap > 9:
                    self.assertEqual(len(out["meters"]), 1, "whole bars when the passage is long enough")

    def test_playing_that_stops_inside_a_bar(self):
        """Two beats of a bar, silence, and the next bar line before or after that bar would have been over."""
        a = played([0.0, 2.0, 4.0])
        a["bars"].append(dict(a["bars"][-1], index=3, start=4.0, end=5.0, bpm=120.0))
        for back in (5.5, 5.9, 6.0, 6.7, 9.0):
            with self.subTest(back=back):
                b = played([back, back + 2.0, back + 4.0])
                for i, x in enumerate(b["bars"]):
                    x["index"] = 4 + i
                self.check(dict(a, bars=a["bars"] + b["bars"]))

    def test_a_short_bar_in_the_playing(self):
        res = played([0.0, 2.0, 4.0, 5.5, 7.5, 9.5])
        res["bars"][2]["bpm"] = 120.0                      # three beats, then a new one (a pinned bar line)
        out = self.check(res)
        self.assertEqual([(m["bar"], m["divisions_per_bar"], m["note_value"]) for m in out["meters"]], [(1, 4, 4), (3, 3, 4), (4, 4, 4)])

    def test_meter_changes(self):
        a, b = played([0.7, 2.7, 4.8]), played([4.8, 6.3, 7.9, 9.4], (6, 8))
        for i, x in enumerate(b["bars"]):
            x["index"] = 3 + i
        self.check(dict(a, bars=a["bars"] + b["bars"]))

    def test_silence_before_the_first_bar_is_counted_in_whole_beats(self):
        """1.3 seconds at 108 BPM is 2.3 beats: a bar of 2/4 a little slower, not a bar of 5/8 that throws the engine off."""
        res = played([1.3 + 2.5 * i for i in range(8)] + [21.3 + 2.0 * i for i in range(9)])
        res["bpm"] = 107.78
        out = self.check(res)
        self.assertEqual([(m["bar"], m["divisions_per_bar"], m["note_value"]) for m in out["meters"]], [(1, 2, 4), (2, 4, 4)])

    def test_four_four_after_a_bar_of_seven_eight(self):
        """The bar lines stay on the playing; the bars after the odd one are counted in eighths, which the engine gets right."""
        a, b, c = played([0.0, 2.0, 4.1]), played([4.1, 5.9], (7, 8)), played([5.9, 7.9, 10.0, 12.0, 14.1])
        for i, x in enumerate(b["bars"] + c["bars"]):
            x["index"] = 3 + i
        out = self.check(dict(a, bars=a["bars"] + b["bars"] + c["bars"]))
        self.assertEqual([(m["bar"], m["divisions_per_bar"], m["note_value"]) for m in out["meters"]], [(1, 4, 4), (3, 7, 8), (4, 8, 8)])

    def test_beats_inside_a_bar(self):
        res = played([0.0, 2.0, 4.4, 7.4])
        res["bars"][1]["resolution"] = "beat"
        ts = [2.0, 2.5, 3.1, 3.7]
        res["beats"] = [dict(t=t, bar=2, beat=i + 1, sure=0.9, on_hit=True, pinned=False) for i, t in enumerate(ts)]
        out = self.check(res)
        at = engine(out["points"], out["meters"])
        for i, t in enumerate(ts):
            self.assertAlmostEqual(at(2, i + 1), t, delta=0.004)

    def test_a_long_song_does_not_drift(self):
        t, starts = 0.9, [0.9]
        for i in range(400):
            t += 2.0 + 0.09 * math.sin(i / 7.0) + 0.013 * math.cos(i * 2.1)
            starts.append(round(t, 4))
        self.check(played(starts))

    def test_nothing_to_go_by(self):
        out = TG.build(dict(bpm=0.0, bars=[], beats=[]))
        self.assertEqual((out["points"], out["meters"]), ([dict(bar=1, beat=1, bpm=120.0, time=0.0)], [dict(bar=1, divisions_per_bar=4, note_value=4)]))


def pulse(first, step, n, one, bpb=4, sure=0.66, **more):
    """Beats from `first`, bar lines heard at beat `one` and every bpb after it (what comes before is a pickup)."""
    ts = [round(first + i * step, 4) for i in range(n)]
    bars, beats = [], []
    cuts = sorted({0, *range(one, n, bpb)})
    for i, a in enumerate(cuts):
        z = cuts[i + 1] if i + 1 < len(cuts) else n
        end = ts[z] if z < n else round(ts[-1] + step, 4)
        kind = "pickup" if a < one else "bar"
        bars.append(dict(index=i + 1, start=ts[a], end=end, num=bpb, den=4, bpm=round((z - a) * 60.0 / (end - ts[a]), 2), sure=sure,
                         kind=kind, style="straight", resolution="bar", runner_up=None))
        beats += [dict(t=ts[j], bar=i + 1, beat=j - a + 1 + (bpb - one if kind == "pickup" else 0), sure=0.9, on_hit=True, pinned=False) for j in range(a, z)]
    return dict(dict(bpm=round(60.0 / step, 2), steady=False, resolution="bar", bars=bars, beats=beats, free=[], reasons=[],
                     confidence=dict(beats=0.9, bars=sure, unsure_bars=[]), alternatives=[],
                     meters=[dict(start=ts[one], bar=2 if one else 1, num=bpb, den=4, sure=sure)]), **more)


class StartsOnBarOne(unittest.TestCase):
    def test_half_a_bar_off(self):
        """HypnoDAW's demo drums: the file starts on bar 1, the bar lines were heard on every third beat."""
        for first, one in ((0.6236, 1), (0.0, 2)):
            with self.subTest(first=first):
                res = pulse(first, 0.625, 40, one)
                out = TG.on_bar_one(res)
                self.assertEqual([b["start"] for b in out["bars"]][:2], [0.0, round(first + (4 - (1 if first else 0)) * 0.625, 4)])
                self.assertEqual([b["index"] for b in out["bars"]], list(range(1, len(out["bars"]) + 1)))
                self.assertTrue(all((b["beat"] - 1) % 4 == round(b["t"] / 0.625) % 4 for b in out["beats"]))
                self.assertEqual(len(out["beats"]), 40)
                grid = TG.build(out)
                self.assertEqual((grid["numbers"][0], len(grid["meters"])), (1, 1))

    def test_left_alone(self):
        same = lambda res: self.assertIs(TG.on_bar_one(res), res)
        same(pulse(0.0, 0.625, 40, 0))                                  # already there
        same(pulse(0.25, 0.625, 40, 2))                                 # does not start on a beat
        same(pulse(0.0, 0.625, 40, 2, sure=0.9))                        # sure of its bar lines: a real pickup
        same(pulse(0.0, 0.625, 40, 2, free=[dict(start=3.0, end=5.0)]))
        same(pulse(0.0, 0.625, 6, 2))
        res = pulse(0.0, 0.625, 40, 2)
        res["beats"][2]["pinned"] = True                                # somebody said where the bar line is
        same(res)
        res = pulse(0.0, 0.625, 40, 2)
        del res["beats"][20]                                            # a beat is missing: counting would slip
        same(res)


class OnAClick(unittest.TestCase):
    """Several files of one song: the drums drag for a few bars, another part keeps one tempo all through."""
    def dragging(self, first=0.0, step=0.625, n=64, late=0.05, a=24, z=40, one=0):
        res = pulse(first, step, n, one)
        move = lambda t: round(t + (late if first + a * step - 1e-6 <= t < first + z * step - 1e-6 else 0.0), 4)
        for b in res["beats"]:
            b["t"] = move(b["t"])
        for b in res["bars"]:
            b["start"], b["end"] = move(b["start"]), move(b["end"])
        return res

    def test_the_song_keeps_the_click(self):
        for first, one, told in ((0.0, 0, 96.0), (3.2, 0, 96.0), (0.4, 2, 48.0), (0.0, 0, 192.0), (0.0, 0, 95.8)):
            with self.subTest(first=first, one=one, told=told):
                res = self.dragging(first, one=one)
                out = TG.on_click(res, told, first + 60.0 / told * 3)
                bpm = told if told == 95.8 else 96.0
                if told == 95.8:                                        # 0.2 % off: 64 beats later it is a tenth of a second away
                    self.assertIs(out, res)
                    continue
                self.assertEqual((out["steady"], out["bpm"], out["wander_pct"], len(out["daw_points"]) <= 1), (True, bpm, 0.0, True))
                for i, b in enumerate(out["beats"]):
                    self.assertAlmostEqual(b["t"], first + i * 0.625, delta=0.002)
                for old, new in zip(res["bars"], out["bars"]):
                    self.assertAlmostEqual(new["start"], old["start"], delta=0.052)
                    self.assertAlmostEqual((new["start"] - first) / 0.625, round((new["start"] - first) / 0.625), delta=0.003)
                self.assertEqual({p["bpm"] for p in TG.build(out)["points"]} - {bpm} == set() or first > 0, True)

    def test_people_who_played_without_one_keep_their_map(self):
        same = lambda res, bpm, beat=1.25: self.assertIs(TG.on_click(res, bpm, beat), res)
        same(self.dragging(), 96.0, 1.4)                                # the other part is elsewhere
        same(self.dragging(), 100.0)                                    # another tempo: another song
        same(self.dragging(a=8, z=56), 96.0)                            # most of it is beside the other part
        same(self.dragging(late=0.3), 96.0)                             # half a beat away: counting is not sure
        drift = pulse(0.0, 0.625, 64, 0)
        for i, b in enumerate(drift["beats"]):
            b["t"] = round(b["t"] + 0.15 * math.sin(i / 10.0), 4)
        same(drift, 96.0)
        same(dict(self.dragging(), steady=True), 96.0)
        same(dict(self.dragging(), free=[dict(start=3.0, end=5.0)]), 96.0)
        pinned = self.dragging()
        pinned["beats"][5]["pinned"] = True                             # somebody said where the beat is
        same(pinned, 96.0)


if __name__ == "__main__":
    unittest.main()
