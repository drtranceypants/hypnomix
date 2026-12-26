"""Review's timing check in a song whose bar grid was found in the recording: a player as close to the grid as the grid itself
is sure is no finding; a hit that is really early or late still is, and in a song with one steady tempo nothing changes."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import dawreview as DR
from hypnomix.project import ardour as AR
from hypnomix.workflow import scan_project as SP, timing_project as TP
from tests import played_song as PS

EARLY = {10: -0.022, 12: -0.024, 20: -0.020, 30: 0.025}          # bars of the music (from 0): the bass, this far off beat 1
OFF = {9: -0.060, 26: 0.060}


class Timing(unittest.TestCase):
    def project(self, short=True, steady=False):
        tmp = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(tmp.cleanup)
        p, self.starts = PS.write(Path(tmp.name) / "Song", short=short)
        if steady:
            self.starts = [i * 2.5 for i in range(41)]
            s = p.read_text(encoding="utf-8")
            a, b = s.index("<TempoMap"), s.index("</TempoMap>")
            p.write_text(s[:a] + f'<TempoMap superclocks-per-second="{PS.SC}"><Tempos><Tempo npm="96" enpm="96" note-type="4" '
                         'type="Constant" sclock="0" quarters="0:0"/></Tempos><Meters><Meter note-value="4" divisions-per-bar="4" '
                         'sclock="0" quarters="0:0" bbt="1|1|0"/></Meters>' + s[b:], encoding="utf-8")
        return AR.read(p)

    def found(self, p, moved):
        """The drums play beats 2 and 4, the bass beats 1 and 3 of every bar, off the bar line by `moved`."""
        def onsets(c):
            bass, out = c.name.startswith("Bass"), []
            for bar in range(40):
                at, beat = self.starts[bar], (self.starts[bar + 1] - self.starts[bar]) / 4
                for n in ((0, 2) if bass else (1, 3)):
                    t = at + n * beat + (moved.get(bar, 0.0) if bass and not n else 0.0) + (0.003 if bar % 2 else -0.003)
                    if c.start <= t < c.end:
                        out.append(dict(t=t, src=t - c.start, strength=1.0))
            return out
        with mock.patch.object(TP, "item_onsets", onsets):
            tracks, issues, notes = TP.analyse(p, ["Drums", "Bass"], bass=["Bass"], drums=["Drums"])
            return TP.findings(p, tracks, issues, notes)

    def bars(self, fs):
        return {min(range(40), key=lambda b: abs(self.starts[b] - f["t"])): f["severity"] for f in fs}

    def test_close_to_a_found_grid_is_no_finding_and_far_off_stays_high(self):
        for short in (True, False):                              # both ways the app writes the time before bar 1
            with self.subTest(short_first_bar=short):
                got = self.bars(self.found(self.project(short), {**EARLY, **OFF}))
                self.assertEqual(got, {9: "high", 26: "high"})

    def test_a_steady_song_is_judged_as_before(self):
        fs = self.found(self.project(steady=True), {**EARLY, **OFF})
        self.assertEqual(self.bars(fs), {b: "high" for b in {**EARLY, **OFF}})

    def test_a_few_changes_someone_made_are_an_exact_grid(self):
        p = self.project()
        self.assertIsNotNone(TP.grid_doubt(p))
        p.clock.tempos = p.clock.tempos[:4]
        self.assertIsNone(TP.grid_doubt(p))

    def test_a_new_tempo_map_makes_the_kept_timing_result_old(self):
        p, q = self.project(), self.project()
        self.assertEqual(SP.group_signatures(p)["mix"], SP.group_signatures(q)["mix"])
        q.clock.tempos = [q.clock.tempos[0]] + [(a, b, c + 1, k) for a, b, c, k in q.clock.tempos[1:]]
        self.assertNotEqual(SP.group_signatures(p)["mix"], SP.group_signatures(q)["mix"])


class KeyQuestion(unittest.TestCase):
    def test_the_excerpt_starts_at_the_bar_of_the_tempo_map(self):
        tmp = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(tmp.cleanup)
        p, starts = PS.write(Path(tmp.name) / "Song", audio=False)
        pr = AR.read(p)
        self.assertAlmostEqual(DR._first_bar_sec({"bars": ["18-25"]}, pr.tempo, 4, pr.seconds_at), starts[16], places=2)
        self.assertEqual(DR._first_bar_sec({"bars": ["1-8"]}, pr.tempo, 4, pr.seconds_at), 0.0)
        self.assertEqual(DR._first_bar_sec({"bars": ["17-24"]}, 96.0, 4), 40.0)


if __name__ == "__main__":
    unittest.main()
