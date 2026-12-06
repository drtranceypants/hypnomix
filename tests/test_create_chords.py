"""hypnomix chords: reading the chords of a recording, a Live set, a MIDI file or a typed chart, and correcting a lead sheet.

Everything is synthesised in temporary folders by the foundation's fixture song or by the small song maker below, whose chords
are known; no audio is stored in the repository. Nothing here judges how a chord sounds: it measures how many of the known chords
the reader gets back, how sure it says it is, and that the files and reports behave.
"""
import gzip
import io
import itertools
import json
import math
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix import cli                                       # noqa: E402
from hypnomix.create import CreateError, audio, chords as CH, params as P, sheet as S, smf, synth  # noqa: E402
from hypnomix.create.notes import Note, Part                   # noqa: E402
from hypnomix.create.timemap import TimeMap                    # noqa: E402

READ_SR = CH.AUDIO_SR
_CACHE = {}


def measured(line):
    sys.stderr.write("chords measured: " + line + "\n")


class Tmp(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()


def run(argv):
    """Run `hypnomix chords ...` and return what it printed. A CreateError is returned as its sentence in .err."""
    buf = io.StringIO()
    res = {"err": None, "summary": None}
    with redirect_stdout(buf):
        try:
            res["summary"] = CH.main([str(a) for a in argv])
        except CreateError as e:
            res["err"] = str(e)
    res["text"] = buf.getvalue()
    return res


# ================================================================ a small song maker with known chords
def voicing(label, octave=4):
    """Pitches of a chord in root position around middle C."""
    c = S.parse_chord(label)
    base = 12 * octave + 12 + c["root_pc"]
    if base > 12 * octave + 18:
        base -= 12
    return [base + iv for iv in sorted(set(S.QUALITIES[c["quality"]]))]


def make_song(labels, per_bar=2, bpm=100.0, timbre="pad", bass=True, drums=False, noise_db=None, detune=0, tempo_ramp=None, voicings=None,
              seed=1, melody=False):
    """A mono float32 signal at READ_SR and a lead sheet with the bars (no chords) for chords given per half bar (or per bar).
    Returns (y, sheet, truth) where truth is [(root_pc, quality)] per chord."""
    bars = len(labels) // per_bar
    total = bars * 4.0
    tm = TimeMap.from_points([(0.0, tempo_ramp[0]), (total, tempo_ramp[1])], 0.0, 4) if tempo_ramp else TimeMap.constant(bpm, 0.0, 4)
    step = 4.0 / per_bar
    pad, bs, dr = [], [], []
    for i, lab in enumerate(labels):
        b0 = i * step
        c = S.parse_chord(lab)
        for pit in (voicings[i] if voicings else voicing(lab)):
            pad.append(Note(b0, step - 0.05, pit, 90))
        if bass:
            bs.append(Note(b0, step - 0.1, 36 + (c["bass_pc"] - 36) % 12, 100))
    if drums:
        for k in range(bars * 4):
            dr.append(Note(k, 0.1, 36 if k % 2 == 0 else 38, 100))
            dr.append(Note(k, 0.1, 42, 70))
            dr.append(Note(k + 0.5, 0.1, 42, 60))
    parts = [Part("pad", "pad" if timbre == "pad" else "keys", pad, {"timbre": timbre})]
    if melody:                                    # a line over the chords: two notes of the scale per span, whether or not they fit the chord
        rng = np.random.default_rng(seed)
        line = [Note(i * step + k * step / 2.0 + 0.1, step / 2.0 - 0.2, 60 + int(rng.choice([0, 2, 4, 5, 7, 9, 11])), 90)
                for i in range(len(labels)) for k in range(2)]
        parts.append(Part("lead", "lead", line))
    if bass:
        parts.append(Part("bass", "bass", bs))
    if drums:
        parts.append(Part("drums", "drums", dr, {"drum": True}))
    length = float(tm.sec(total)) + 0.5
    mix = sum(synth.render_part(p, tm, 44100, 1.0, length, guard=False) for p in parts[1:]) + synth.render_part(parts[0], tm, 44100, 1.0, length, guard=False)
    mono = mix.mean(1).astype(np.float64)
    if noise_db is not None:
        mono = mono + np.random.default_rng(seed).standard_normal(len(mono)) * np.sqrt(np.mean(mono ** 2)) * 10 ** (noise_db / 20.0)
    import librosa
    y = librosa.resample(mono.astype(np.float32), orig_sr=44100, target_sr=READ_SR)
    bpm_eff, ramp = bpm, tempo_ramp
    if detune:                                    # play it faster by the ratio: the pitch goes up by that many cents, and so does the tempo
        f = 2 ** (detune / 1200.0)
        y = librosa.resample(y, orig_sr=READ_SR, target_sr=READ_SR / f)
        bpm_eff = bpm * f
        ramp = (tempo_ramp[0] * f, tempo_ramp[1] * f) if tempo_ramp else None
    sh = S.new_sheet("test", list(zip([0.0, total], ramp)) if ramp else bpm_eff, "4/4", "C", "N.C.", f"song {bars}")
    for b in sh["bars"]:
        b["chords"] = []
        b["key"]["conf"] = 0.0
    sh["approved"] = False
    truth = [(S.parse_chord(l)["root_pc"], S.parse_chord(l)["quality"]) for l in labels]
    return y.astype(np.float32), sh, truth


def twice(prog):
    out_ = []
    for c in prog:
        out_ += [c, c]
    return out_


def read(y, sheet, **kw):
    return CH.read_chords(sheet, P.resolve(kw, CH.PARAMS, CH.PRESETS), y, None, kw.get("key_text", ""))


def accuracy(rd, truth):
    ok = sum(1 for i in range(rd.units.n) if int(rd.path[i]) != rd.voc.NC and rd.voc.states[int(rd.path[i])] == truth[i])
    return ok / float(rd.units.n)


def fixture_reading(s, **kw):
    import librosa
    sh = json.loads(json.dumps(s.sheet))
    for b in sh["bars"]:
        b["chords"] = []
        b["key"]["conf"] = 0.0
    sh["approved"] = False
    y = librosa.resample(s.mix.mean(1), orig_sr=s.sr, target_sr=READ_SR)
    return read(y, sh, **kw)


def fixture_accuracy(s, **kw):
    rd = fixture_reading(s, **kw)
    ok = 0
    for i in range(rd.units.n):
        bar_chords = s.truth["chord_entries"][rd.units.bar[i] - 1]
        tr = S.parse_chord(bar_chords[0 if rd.units.tw0[i] < 24 or len(bar_chords) == 1 else -1])
        ok += int(rd.path[i]) != rd.voc.NC and rd.voc.states[int(rd.path[i])] == (tr["root_pc"], tr["quality"])
    return ok / float(rd.units.n)


def fixture(**kw):
    key = json.dumps(kw, sort_keys=True)
    if key not in _CACHE:
        _CACHE[key] = F.song(**kw)
    return _CACHE[key]


PROGS = {
    "triads": ["C", "Am", "F", "G", "Dm", "G", "C", "C", "Em", "Am", "Dm", "G", "F", "C", "G", "C"],
    "sevenths": ["Cmaj7", "Am7", "Dm7", "G7", "Em7", "Am7", "Fmaj7", "G7", "Cmaj7", "Em7", "Am7", "D7", "Dm7", "G7", "Cmaj7", "Cmaj7"],
    "minor": ["Dm", "Bb", "F", "C", "Dm", "Gm", "A", "Dm", "Dm", "Bb", "F", "C", "Gm", "A", "Dm", "Dm"],
}


# ================================================================ tables and syntax
class TablesTest(unittest.TestCase):
    def test_parameter_tables_are_sound(self):
        self.assertEqual(P.check_tables(CH.PARAMS, CH.PRESETS), [])

    def test_presets_resolve(self):
        for name in CH.PRESETS:
            v = P.resolve({}, CH.PARAMS, CH.PRESETS, name)
            self.assertEqual(v.preset, name)

    def test_the_help_is_the_module_docstring_and_names_its_limits(self):
        ap = CH.build_parser()
        self.assertIs(ap.description, CH.__doc__)
        d = CH.__doc__
        for word in ("80 percent", "NOT been measured", "never writes in place", "--set", "--typed", "--out"):
            self.assertIn(word, d)

    def test_no_forbidden_names_in_the_module(self):
        text = Path(CH.__file__).read_text(encoding="utf-8")
        self.assertIsNone(F.names_in(text))                    # the names are fingerprints in create_fixtures, never text here


class SetSyntaxTest(unittest.TestCase):
    def test_parse_set(self):
        self.assertEqual(CH.parse_set("5: Am"), (5, 5, None, ["Am"]))
        self.assertEqual(CH.parse_set("6.3: F/C"), (6, 6, 2.0, ["F/C"]))
        self.assertEqual(CH.parse_set("17.1 = F#m7"), (17, 17, 0.0, ["F#m7"]))
        self.assertEqual(CH.parse_set("5-8: Am"), (5, 8, None, ["Am"]))
        self.assertEqual(CH.parse_set("5: Am F"), (5, 5, None, ["Am", "F"]))
        self.assertEqual(CH.parse_set("5: Am . F"), (5, 5, None, ["Am", "Am", "F"]))
        self.assertEqual(CH.parse_set("6.2.5: G"), (6, 6, 1.5, ["G"]))
        self.assertEqual(CH.parse_set("3: N.C.")[3], ["N.C."])
        self.assertEqual(CH.parse_set("4: Bb")[3], ["Bb"])

    def test_bad_sets_are_one_plain_sentence(self):
        for bad in ("Am", "5 Am", "x: Am", "5:", "5: Hm", "0: Am", "8-5: Am", "5.0: Am", "5.2-6: Am", "5: Am Zz"):
            with self.assertRaises(CreateError, msg=bad) as cm:
                CH.parse_set(bad)
            self.assertNotIn("Traceback", str(cm.exception))

    def sheet(self):
        return S.new_sheet("t", 100.0, "4/4", "A minor", "Am F C G", "song 8")

    def test_whole_bar_and_range(self):
        sh = self.sheet()
        self.assertEqual(CH.apply_sets(sh, ["2: Dm7", "5-6: G"]), [2, 5, 6])
        self.assertEqual([c["label"] for c in sh["bars"][1]["chords"]], ["Dm7"])
        self.assertEqual([b["chords"][0]["label"] for b in sh["bars"][4:6]], ["G", "G"])
        self.assertEqual(sh["bars"][1]["chords"][0]["conf"], 1.0)
        self.assertEqual(sh["bars"][1]["chords"][0]["source"], "edited")
        self.assertEqual(S.validate(sh), [])

    def test_from_a_beat_keeps_what_came_before(self):
        sh = self.sheet()
        CH.apply_sets(sh, ["2.3: F/C"])
        c = sh["bars"][1]["chords"]
        self.assertEqual([(x["tw"], x["len_tw"], x["label"]) for x in c], [(0, 24, "F"), (24, 24, "F/C")])
        self.assertEqual(c[1]["bass_pc"], 0)
        self.assertEqual(S.validate(sh), [])

    def test_a_bar_shared_between_chords(self):
        sh = self.sheet()
        CH.apply_sets(sh, ["3: Am F"])
        self.assertEqual([(x["tw"], x["label"]) for x in sh["bars"][2]["chords"]], [(0, "Am"), (24, "F")])
        CH.apply_sets(sh, ["4: Am . F ."])
        self.assertEqual([(x["tw"], x["len_tw"], x["label"]) for x in sh["bars"][3]["chords"]], [(0, 24, "Am"), (24, 24, "F")])
        self.assertEqual(S.validate(sh), [])

    def test_no_chord_and_errors(self):
        sh = self.sheet()
        CH.apply_sets(sh, ["2: N.C."])
        self.assertIsNone(sh["bars"][1]["chords"][0]["root_pc"])
        with self.assertRaises(CreateError) as cm:
            CH.apply_sets(sh, ["9: Am"])
        self.assertIn("8 bars", str(cm.exception))
        with self.assertRaises(CreateError) as cm:
            CH.apply_sets(sh, ["2.5: Am"])
        self.assertIn("beat", str(cm.exception))
        self.assertEqual(S.validate(sh), [])


class UnitsTest(unittest.TestCase):
    def test_resolutions(self):
        sh = S.new_sheet("t", 100.0, "4/4", "C", "C", "song 2")
        self.assertEqual(CH.Units(sh, "bar").n, 2)
        u = CH.Units(sh, "half")
        self.assertEqual((u.n, u.tw0, u.kind[:3]), (4, [0, 24, 0, 24], ["bar", "half", "bar"]))
        u = CH.Units(sh, "beat")
        self.assertEqual((u.n, u.kind[:5]), (8, ["bar", "beat", "half", "beat", "bar"]))
        self.assertEqual(sum(u.twlen), 2 * 48)

    def test_odd_bars(self):
        sh = S.new_sheet("t", 120.0, "3/4", "C", "C", "song 2")
        u = CH.Units(sh, "half")
        self.assertEqual((u.tw0, u.twlen), ([0, 18, 0, 18], [18, 18, 18, 18]))
        sh = S.new_sheet("t", 120.0, "7/8", "C", "C", "song 1")
        self.assertEqual(sum(CH.Units(sh, "half").twlen), 42)

    def test_a_change_costs_least_on_a_bar_line(self):
        sh = S.new_sheet("t", 100.0, "4/4", "C", "C", "song 3")
        cost = CH.Units(sh, "beat").change_cost(0.8, 0.35)
        bar, half, beat = cost[4], cost[2], cost[1]
        self.assertEqual(cost[0], 0.0)
        self.assertLess(bar, half)
        self.assertLess(half, beat)
        self.assertAlmostEqual(bar, math.log(0.8 / 0.2), places=6)


# ================================================================ the decoder
class DecodeTest(unittest.TestCase):
    def test_viterbi_matches_an_exhaustive_search(self):
        rng = np.random.default_rng(3)
        for trial in range(30):
            T, K = rng.integers(2, 6), rng.integers(2, 5)
            sc = rng.normal(0, 0.4, (T, K))
            beta = np.full(T, 8.0)
            cost = np.concatenate([[0.0], rng.uniform(0.2, 3.0, T - 1)])
            path, post = CH.decode(sc, beta, cost)
            lg = sc * beta[:, None]
            lg = lg - lg.max(axis=1, keepdims=True)
            em = np.exp(lg)
            le = np.log(em / em.sum(axis=1, keepdims=True))
            best, best_p = -1e18, None
            for cand in itertools.product(range(K), repeat=T):
                v = sum(le[t, cand[t]] for t in range(T)) - sum(cost[t] for t in range(1, T) if cand[t] != cand[t - 1])
                if v > best + 1e-12:
                    best, best_p = v, cand
            v_path = sum(le[t, path[t]] for t in range(T)) - sum(cost[t] for t in range(1, T) if path[t] != path[t - 1])
            self.assertAlmostEqual(v_path, best, places=6, msg=str(trial))
            self.assertTrue(np.allclose(post.sum(axis=1), 1.0))

    def test_a_change_costs_something(self):
        sc = np.zeros((6, 3))
        sc[:, 0] = 0.01
        sc[3, 1] = 0.05
        path, _ = CH.decode(sc, np.full(6, 8.0), np.array([0.0] + [2.0] * 5))
        self.assertEqual(list(path), [0] * 6)
        path, _ = CH.decode(sc, np.full(6, 8.0), np.array([0.0] + [0.01] * 5))
        self.assertEqual(path[3], 1)

    def test_margin_confidence(self):
        self.assertAlmostEqual(CH.margin_conf(np.array([0.5, 0.5, 0.0]), 0)[0], 0.0)
        self.assertGreater(CH.margin_conf(np.array([0.95, 0.03, 0.02]), 0)[0], 0.9)
        conf, alts = CH.margin_conf(np.array([0.6, 0.3, 0.1]), 0)
        self.assertEqual([a[0] for a in alts], [1, 2])
        self.assertAlmostEqual(alts[0][1], 0.5)


# ================================================================ reading the fixture song and the small songs
class FixtureAccuracyTest(unittest.TestCase):
    def test_clean_progression(self):
        a = fixture_accuracy(fixture(bars=16, bpm=100.0, key="A minor", chords="Am F C G"))
        measured(f"fixture Am F C G, 16 bars, half-bar chords: {a:.1%}")
        self.assertGreaterEqual(a, 0.9)

    def test_other_progressions(self):
        for kw in (dict(bars=16, bpm=84.0, key="C major", chords="C G Am F"), dict(bars=16, bpm=110.0, key="D minor", chords="Dm Bb F C")):
            a = fixture_accuracy(fixture(**kw))
            measured(f"fixture {kw['chords']}: {a:.1%}")
            self.assertGreaterEqual(a, 0.9, kw["chords"])

    def test_with_a_key_change(self):
        s = fixture(bars=16, key_change=(9, "D minor", "Dm Bb F C"))
        a = fixture_accuracy(s)
        rd = fixture_reading(s)
        names = [k["name"] for k in rd.keys]
        measured(f"fixture with a key change at bar 9: {a:.1%}; keys read {names[0]} then {names[-1]}")
        self.assertGreaterEqual(a, 0.9)
        self.assertNotEqual(names[0], names[-1])                          # the key moved and the reader noticed

    def test_with_a_tempo_ramp(self):
        a = fixture_accuracy(fixture(bars=16, tempo_ramp=(90.0, 112.0)))
        measured(f"fixture with a tempo ramp 90 to 112 BPM: {a:.1%}")
        self.assertGreaterEqual(a, 0.9)

    def test_per_beat_and_per_bar_resolution(self):
        s = fixture(bars=16, bpm=100.0, key="A minor", chords="Am F C G")
        for res in ("bar", "beat"):
            rd = fixture_reading(s, resolution=res)
            ok = sum(1 for i in range(rd.units.n) if int(rd.path[i]) != rd.voc.NC
                     and rd.voc.states[int(rd.path[i])] == (S.parse_chord(s.truth["chords"][rd.units.bar[i] - 1])["root_pc"],
                                                              S.parse_chord(s.truth["chords"][rd.units.bar[i] - 1])["quality"]))
            a = ok / float(rd.units.n)
            measured(f"fixture, one chord per {res}: {a:.1%} of {rd.units.n} spans")
            self.assertGreaterEqual(a, 0.9, res)

    def test_thirty_two_bars_is_fast(self):
        import time
        s = fixture(bars=32, bpm=120.0, chords="Am F C G")
        t = time.time()
        fixture_reading(s)
        dt = time.time() - t
        measured(f"32 bars ({len(s.mix) / s.sr:.0f} s of audio): {dt:.2f} s to read")
        self.assertLess(dt, 15.0)


class SmallSongAccuracyTest(unittest.TestCase):
    def acc(self, prog, **kw):
        y, sh, tr = make_song(twice(PROGS[prog]), **kw)
        return accuracy(read(y, sh), tr)

    def test_clean_triads_sevenths_and_minor(self):
        for prog in PROGS:
            a = self.acc(prog)
            measured(f"small song '{prog}', clean pad with bass: {a:.1%}")
            self.assertGreaterEqual(a, 0.9, prog)

    def test_a_flat_recording(self):
        for prog in ("triads", "sevenths"):
            a = self.acc(prog, detune=30)
            measured(f"small song '{prog}', recorded 30 cents sharp: {a:.1%}")
            self.assertGreaterEqual(a, 0.9, prog)

    def test_tuning_is_found(self):
        y, sh, tr = make_song(twice(PROGS["triads"]), detune=30)
        rd = read(y, sh)
        measured(f"tuning found for a +30 cent recording: {rd.tuning_cents:+.1f} cents")
        self.assertGreater(rd.tuning_cents, 20.0)
        self.assertLess(rd.tuning_cents, 40.0)
        y, sh, tr = make_song(twice(PROGS["triads"]))
        self.assertLess(abs(read(y, sh).tuning_cents), 12.0)

    def test_with_drums_and_noise(self):
        for prog in ("triads", "minor"):
            a = self.acc(prog, timbre="keys", drums=True, noise_db=-10)
            measured(f"small song '{prog}', keys with drums and noise 10 dB under: {a:.1%}")
            self.assertGreaterEqual(a, 0.75, prog)

    def test_a_melody_over_the_chords_is_harder(self):
        accs = []
        for prog in PROGS:
            accs.append(self.acc(prog, melody=True))
        measured("small songs with a melody line over the chords (notes that may not fit): "
                 + ", ".join(f"{k} {a:.0%}" for k, a in zip(PROGS, accs)))
        self.assertGreaterEqual(float(np.mean(accs)), 0.7)

    def test_tempo_ramp(self):
        a = self.acc("triads", tempo_ramp=(90.0, 112.0))
        measured(f"small song 'triads', tempo ramp 90 to 112 BPM: {a:.1%}")
        self.assertGreaterEqual(a, 0.9)

    def test_a_pad_with_no_bass_under_it(self):
        a = self.acc("triads", bass=False)
        measured(f"small song 'triads', no bass: {a:.1%}")
        self.assertGreaterEqual(a, 0.75)

    def test_slash_chords_from_the_bass(self):
        # F/C, C/E, G/B: the pad plays the plain chord, the bass sits on another chord tone
        labels = ["F/C", "F/C", "C/E", "C/E", "G/B", "G/B", "Am", "Am", "F/A", "F/A", "C", "C", "G", "G", "C", "C"]
        y, sh, tr = make_song(labels)
        rd = read(y, sh)
        self.assertGreaterEqual(accuracy(rd, tr), 0.9)
        got = [reading_label(rd, i) for i in range(0, 16, 2)]
        measured(f"slash chords: wanted {labels[::2][:6]}, read {got[:6]}")
        self.assertEqual(got, ["F/C", "C/E", "G/B", "Am", "F/A", "C", "G", "C"])

    def test_silence_is_no_chord(self):
        labels = twice(["Am", "F", "C", "G"])
        y, sh, tr = make_song(labels)
        sr = READ_SR
        y = y.copy()
        bar = int(round(60.0 / 100.0 * 4 * sr))
        y[bar * 2:bar * 3] = 0.0                                          # bar 3 is silent
        rd = read(y, sh)
        self.assertEqual(int(rd.path[4]), rd.voc.NC)
        self.assertEqual(int(rd.path[5]), rd.voc.NC)
        self.assertNotEqual(int(rd.path[0]), rd.voc.NC)
        self.assertEqual(rd.voc.label(int(rd.path[4])), "N.C.")

    def test_changes_inside_a_bar(self):
        labels = ["Am", "G", "F", "G", "C", "G", "Am", "F", "Am", "G", "F", "G", "C", "G", "Am", "Am"]
        y, sh, tr = make_song(labels)
        a = accuracy(read(y, sh), tr)
        measured(f"two chords in every bar (half-bar changes): {a:.1%}")
        self.assertGreaterEqual(a, 0.85)

    def test_basic_vocabulary_never_names_a_seventh(self):
        y, sh, tr = make_song(twice(PROGS["sevenths"]))
        rd = read(y, sh, vocab="basic")
        for i in range(rd.units.n):
            if int(rd.path[i]) != rd.voc.NC:
                self.assertIn(rd.voc.states[int(rd.path[i])][1], ("maj", "min"))


def reading_label(rd, i):
    return rd.voc.label(int(rd.path[i]), False, rd.bass_slash[i])


# ================================================================ confidence
class ConfidenceTest(unittest.TestCase):
    """The decision logic fed with evidence made by hand (a triad exactly as the template has it; a chord whose third is half
    minor and half major), so that what is checked is the confidence and not a synthesiser's overtones."""

    TRIAD = {"C": (0, 4, 7), "F": (5, 9, 0), "G": (7, 11, 2), "Am": (9, 0, 4)}

    def evidence(self, spans, **kw):
        sh = S.new_sheet("t", 100.0, "4/4", "C", "N.C.", f"song {len(spans) // 2}")
        for b in sh["bars"]:
            b["chords"] = []
            b["key"]["conf"] = 0.0
        sh["approved"] = False
        units = CH.Units(sh, "half")
        chroma = np.zeros((units.n, 12))
        for i, what in enumerate(spans):
            if what == "fifth":                       # the third is as much minor as major: C major and C minor tie
                chroma[i, [0, 3, 4, 7]] = (1.0, 0.5, 0.5, 0.8)
            else:
                for pc, w in zip(self.TRIAD[what], (1.0, 0.9, 0.8)):
                    chroma[i, pc] = w
        ev = {"chroma": chroma, "bass": np.zeros((units.n, 12)), "energy": np.ones(units.n)}
        p = P.resolve(dict(kw), CH.PARAMS, CH.PRESETS)
        return sh, CH.decode_evidence(sh, p, units, ev, None, "")

    def test_clear_chords_are_surer_than_ambiguous_ones(self):
        sh, rd = self.evidence(twice(["C", "F", "G", "C"]), key_prior=0.0)
        clear = float(np.mean(rd.conf))
        sh2, rd2 = self.evidence(twice(["fifth"] * 4), key_prior=0.0)
        vague = float(np.mean(rd2.conf))
        measured(f"confidence on hand-made evidence: exact triads {clear:.0%}, an unclear third {vague:.0%}")
        self.assertGreater(clear, 0.8)
        self.assertLess(vague, 0.2)

    def test_the_questions_list_the_unsure_chords_first(self):
        sh, rd = self.evidence(twice(["C", "F", "fifth", "G"]), key_prior=0.0)
        for bn in range(1, 5):
            sh["bars"][bn - 1]["chords"] = CH.reading_chords(rd, bn)
        rows = CH.table_rows(sh)
        qs, more = CH.questions_for(rows)
        self.assertEqual((len(qs), more), (1, 0))
        self.assertEqual(qs[0]["bars"], [3])                               # the bar with the unclear third is the one it asks about
        self.assertTrue(rows[2]["ask"] and not rows[0]["ask"])
        self.assertIn("bar 3 beat 1", qs[0]["text"])
        self.assertTrue(qs[0]["alt"])

    def test_the_questions_are_least_sure_first_and_capped(self):
        rows = [{"bar": i, "beat": 1.0, "label": "C", "conf": 0.05 * (i % 11), "alts": [{"label": "Am", "conf": 0.5}], "ask": True}
                for i in range(1, 40)]
        qs, more = CH.questions_for(rows, limit=5)
        self.assertEqual(len(qs), 5)
        self.assertEqual(more, 34)
        self.assertEqual([q["conf"] for q in qs], sorted(q["conf"] for q in qs))

    def test_every_chord_carries_two_alternatives_and_a_bass(self):
        y, sh, tr = make_song(twice(PROGS["triads"]))
        rd = read(y, sh)
        for bn in range(1, 9):
            for c in CH.reading_chords(rd, bn):
                self.assertTrue(0.0 <= c["conf"] <= 1.0)
                self.assertLessEqual(len(c["alts"]), 2)
                self.assertIn("heard_bass_pc", c)
                self.assertTrue(all(0.0 <= a["conf"] <= 1.0 for a in c["alts"]))
                self.assertNotIn(c["label"], [a["label"] for a in c["alts"]])

    def test_a_key_makes_a_borrowed_chord_a_little_less_likely_never_impossible(self):
        sh, rd = self.evidence(twice(["C", "F", "G", "Am"]), key_prior=0.05)
        self.assertEqual([rd.voc.label(int(s)) for s in rd.path[::2]], ["C", "F", "G", "Am"])
        # a chord outside the key (D major in C major) still wins where the evidence is clear
        sh2 = S.new_sheet("t", 100.0, "4/4", "C major", "C", "song 2")
        for b in sh2["bars"]:
            b["chords"] = []
        units = CH.Units(sh2, "half")
        chroma = np.zeros((units.n, 12))
        for i in range(units.n):
            for pc, w in zip((2, 6, 9) if i >= 2 else (0, 4, 7), (1.0, 0.9, 0.8)):
                chroma[i, pc] = w
        ev = {"chroma": chroma, "bass": np.zeros((units.n, 12)), "energy": np.ones(units.n)}
        rd2 = CH.decode_evidence(sh2, P.resolve({}, CH.PARAMS, CH.PRESETS), units, ev, None, "C major")
        self.assertEqual([rd2.voc.label(int(s)) for s in rd2.path[::2]], ["C", "D"])


# ================================================================ MIDI and Live sets
def chord_midi_parts(labels, per_bar=1):
    step = 4.0 / per_bar
    notes, bass = [], []
    for i, lab in enumerate(labels):
        c = S.parse_chord(lab)
        for p in voicing(lab):
            notes.append(Note(i * step, step, p, 90))
        bass.append(Note(i * step, step, 36 + (c["bass_pc"] - 36) % 12, 100))
    return [Part("Keys", "keys", notes), Part("Bass", "bass", bass)]


def write_als_with_midi(folder, labels, bpm=100.0):
    """A minimal Live-shaped set with one MIDI track (one chord per bar) and a muted one that must be ignored."""
    top = bytes.fromhex("41626c65746f6e").decode()                      # the set file's root tag
    root = ET.fromstring(f"""<?xml version="1.0" encoding="UTF-8"?>
<{top} MajorVersion="5" MinorVersion="12.0_12049"><LiveSet><Tracks>
<MidiTrack Id="1"><Name><EffectiveName Value="Keys"/></Name><DeviceChain><Mixer><Speaker><Manual Value="true"/></Speaker></Mixer>
<MainSequencer><ClipTimeable><ArrangerAutomation><Events/></ArrangerAutomation></ClipTimeable></MainSequencer></DeviceChain></MidiTrack>
<MidiTrack Id="2"><Name><EffectiveName Value="Muted"/></Name><DeviceChain><Mixer><Speaker><Manual Value="false"/></Speaker></Mixer>
<MainSequencer><ClipTimeable><ArrangerAutomation><Events/></ArrangerAutomation></ClipTimeable></MainSequencer></DeviceChain></MidiTrack>
</Tracks><MainTrack><Name><EffectiveName Value="Main"/></Name><AutomationEnvelopes><Envelopes/></AutomationEnvelopes>
<DeviceChain><Mixer><Tempo><Manual Value="{bpm}"/><AutomationTarget Id="40"/></Tempo></Mixer></DeviceChain></MainTrack>
<TimeSignatures><RemoteableTimeSignature><Numerator Value="4"/><Denominator Value="4"/></RemoteableTimeSignature></TimeSignatures>
</LiveSet></{top}>""")

    def clip(notes_by_key, end):
        keys = ""
        for k, evs in notes_by_key.items():
            keys += f'<KeyTrack><MidiKey Value="{k}"/><Notes>' + "".join(
                f'<MidiNoteEvent Time="{t}" Duration="{d}" Velocity="100" IsEnabled="true"/>' for t, d in evs) + "</Notes></KeyTrack>"
        return (f'<MidiClip Id="0"><Disabled Value="false"/><CurrentStart Value="0"/><CurrentEnd Value="{end}"/>'
                f'<Loop><LoopStart Value="0"/><LoopEnd Value="{end}"/><LoopOn Value="false"/></Loop><Notes><KeyTracks>{keys}</KeyTracks></Notes></MidiClip>')

    by_key = {}
    for i, lab in enumerate(labels):
        for p in voicing(lab):
            by_key.setdefault(p, []).append((i * 4.0, 3.9))
    bass_by = {}
    for i, lab in enumerate(labels):
        c = S.parse_chord(lab)
        bass_by.setdefault(36 + (c["bass_pc"] - 36) % 12, []).append((i * 4.0, 3.9))
    by_key.update({k: v for k, v in bass_by.items() if k not in by_key})
    ev = root.findall(".//ArrangerAutomation/Events")
    ev[0].append(ET.fromstring(clip(by_key, len(labels) * 4.0)))
    ev[1].append(ET.fromstring(clip({60: [(0.0, 4.0 * len(labels))]}, len(labels) * 4.0)))        # a muted track: a C held all song
    p = Path(folder) / "chords.als"
    with gzip.open(p, "wb") as f:
        f.write(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    return p


class MidiRouteTest(Tmp):
    LABELS = ["Am", "F", "C", "G7", "Dm7", "G", "Cmaj7", "Em", "Am", "F/A", "C", "G", "Fsus2", "Bdim", "E", "Am"]

    def test_a_midi_file_is_read_exactly(self):
        tm = TimeMap.constant(100.0, 0.0, 4)
        path = smf.write_smf(self.tmp / "chords.mid", chord_midi_parts(self.LABELS), tm)
        r = run([path, "--json"])
        self.assertIsNone(r["err"])
        sh = json.loads(r["text"])["sheet"]
        self.assertEqual(len(sh["bars"]), 16)
        got = [b["chords"][0]["label"] for b in sh["bars"]]
        want = [S.parse_chord(l)["label"] for l in self.LABELS]
        right = sum(1 for g, w in zip(got, want) if g.split("/")[0] == w.split("/")[0])
        measured(f"a MIDI file of 16 chords (triads, sevenths, sus, dim, slash): {right}/16 chords right in root and colour")
        self.assertGreaterEqual(right, 15)
        self.assertEqual(sh["bars"][0]["chords"][0]["source"], "midi")
        self.assertGreater(min(b["chords"][0]["conf"] for b in sh["bars"]), 0.5)

    def test_midi_confidence_is_higher_than_audio_for_the_same_chords(self):
        labels = PROGS["triads"]
        tm = TimeMap.constant(100.0, 0.0, 4)
        path = smf.write_smf(self.tmp / "t.mid", chord_midi_parts(labels), tm)
        sm = json.loads(run([path, "--json", "--resolution", "bar"])["text"])["sheet"]
        mean_midi = np.mean([b["chords"][0]["conf"] for b in sm["bars"]])
        y, sh, tr = make_song(labels, per_bar=1)
        rd = read(y, sh, resolution="bar")
        self.assertGreater(mean_midi, float(np.mean(rd.conf)))

    def test_a_live_set_with_midi_clips(self):
        p = write_als_with_midi(self.tmp, self.LABELS)
        r = run([p, "--json"])
        self.assertIsNone(r["err"])
        out_ = json.loads(r["text"])
        sh = out_["sheet"]
        self.assertEqual(len(sh["bars"]), 16)
        self.assertEqual(sh["source"]["kind"], "als")
        want = [S.parse_chord(l)["label"].split("/")[0] for l in self.LABELS]
        got = [b["chords"][0]["label"].split("/")[0] for b in sh["bars"]]
        right = sum(1 for g, w in zip(got, want) if g == w)
        measured(f"a Live set's MIDI clips: {right}/16 chords right (a muted track holding a C all song was ignored)")
        self.assertGreaterEqual(right, 15)
        self.assertEqual(S.validate(sh), [])

    def test_a_set_with_no_midi_says_so_and_takes_the_recording(self):
        s = fixture(bars=8, bpm=100.0, key="A minor", chords="Am F C G")
        p = s.write_als(self.tmp)
        r = run([p])
        self.assertIn("no MIDI notes", r["err"])
        self.assertIn("give the recording too", r["err"])
        r = run([p, self.tmp / "mix.wav", "--json"])                          # the set's tempo map, the recording's chords
        self.assertIsNone(r["err"], r["err"])
        d = json.loads(r["text"])
        self.assertEqual(d["sheet"]["source"]["kind"], "als")
        self.assertIn(len(d["sheet"]["bars"]), (8, 9))
        self.assertEqual([b["chords"][0]["label"] for b in d["sheet"]["bars"][:4]][1:], ["F", "C", "G"])


# ================================================================ typed charts
class TypedTest(Tmp):
    def test_a_chart_typed_with_no_recording(self):
        r = run(["--typed", "| Am | F | C | G |", "--bpm", "100", "--key", "A minor", "--json"])
        self.assertIsNone(r["err"])
        sh = json.loads(r["text"])["sheet"]
        self.assertEqual([b["chords"][0]["label"] for b in sh["bars"]], ["Am", "F", "C", "G"])
        self.assertTrue(sh["approved"])
        self.assertEqual(sh["bars"][0]["key"]["name"], "A minor")
        self.assertEqual(S.validate(sh), [])
        r = run(["--typed", "Am F C G"])
        self.assertIn("needs a tempo", r["err"])

    def test_typed_chords_override_the_recording_and_disagreements_are_listed(self):
        s = fixture(bars=16, bpm=100.0, key="A minor", chords="Am F C G")
        wav = self.tmp / "mix.wav"
        audio.save(wav, s.mix, s.sr, 24)
        sheet_path = self.tmp / "sheet.json"
        sh = json.loads(json.dumps(s.sheet))
        for b in sh["bars"]:
            b["chords"] = []
        S.save(sheet_path, sh)
        # a typed chart with two mistakes (bar 6 should be F, bar 11 should be C)
        chart = "| Am | F | C | G | Am | Dm | C | G | Am | F | Em | G | Am | F | C | G |"
        r = run([wav, "--sheet", sheet_path, "--typed", chart, "--json"])
        self.assertIsNone(r["err"])
        d = json.loads(r["text"])
        labels = [b["chords"][0]["label"] for b in d["sheet"]["bars"]]
        self.assertEqual(labels[5], "Dm")                                   # the typed chord stays
        self.assertEqual(labels[10], "Em")
        self.assertEqual({x["bar"] for x in d["disagreements"]}, {6, 11})
        by = {x["bar"]: x for x in d["disagreements"]}
        self.assertEqual((by[6]["have"], by[6]["heard"]), ("Dm", "F"))
        self.assertEqual((by[11]["have"], by[11]["heard"]), ("Em", "C"))
        self.assertTrue(all(c["source"] == "typed" for b in d["sheet"]["bars"] for c in b["chords"]))
        r = run([wav, "--sheet", sheet_path, "--typed", chart])
        self.assertIn("bar 6 beat 1: you have Dm, the recording sounds like F", r["text"])

    def test_typed_start_and_cycle(self):
        s = fixture(bars=8, bpm=100.0, key="A minor", chords="Am F C G")
        wav = self.tmp / "mix.wav"
        audio.save(wav, s.mix, s.sr, 24)
        sh = json.loads(json.dumps(s.sheet))
        for b in sh["bars"]:
            b["chords"] = []
        sp = self.tmp / "sheet.json"
        S.save(sp, sh)
        d = json.loads(run(["--sheet", sp, "--typed", "Am F", "--typed-start", "3", "--cycle", "--json"])["text"])["sheet"]
        self.assertEqual([b["chords"][0]["label"] if b["chords"] else None for b in d["bars"]], [None, None, "Am", "F", "Am", "F", "Am", "F"])
        r = run(["--sheet", sp, "--typed", "Am F", "--typed-start", "9"])
        self.assertIn("8 bars", r["err"])
        r = run(["--sheet", sp, "--typed", "Am F Hm"])
        self.assertIn("can't read the chord", r["err"])


# ================================================================ files, reports, the sheet
class CliTest(Tmp):
    def setUp(self):
        super().setUp()
        self.s = fixture(bars=16, bpm=100.0, key="A minor", chords="Am F C G")
        self.wav = self.tmp / "mix.wav"
        audio.save(self.wav, self.s.mix, self.s.sr, 24)
        sh = json.loads(json.dumps(self.s.sheet))
        for b in sh["bars"]:
            b["chords"] = []
            b["key"]["conf"] = 0.0
        sh["approved"] = False
        self.sheet = self.tmp / "sheet.json"
        S.save(self.sheet, sh)

    def listing(self):
        return sorted(p.name for p in self.tmp.iterdir())

    def test_report_first_writes_nothing(self):
        before = self.listing()
        r = run([self.wav, "--sheet", self.sheet])
        self.assertIsNone(r["err"])
        self.assertEqual(self.listing(), before)
        for word in ("Report only: nothing was written", "Read 16 bars", "Chords", "bar.beat", "NOT approved", "Nothing was judged by ear"):
            self.assertIn(word, r["text"])
        self.assertIn("sheet.json", r["text"])

    def test_out_writes_new_files_and_a_sound_sheet(self):
        out_dir = self.tmp / "o"
        r = run([self.wav, "--sheet", self.sheet, "--out", out_dir])
        self.assertIsNone(r["err"])
        folder = out_dir / "chords-1"
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["chords.json", "chords.json.prov.json", "chords.txt", "chords.txt.prov.json", "manifest.json", "sheet.json",
                          "sheet.json.prov.json"])
        sh = S.load(folder / "sheet.json")                                  # validated on the way in
        self.assertEqual(S.validate(sh), [])
        self.assertFalse(sh["approved"])
        self.assertEqual(S.chord_stats(sh)[:2], (16, 0))
        prov = json.loads((folder / "sheet.json.prov.json").read_text(encoding="utf-8"))
        self.assertEqual(prov["command"], "hypnomix chords")
        self.assertIn("no AI model", prov["made_by"])
        self.assertEqual(prov["lead_sheet"], "sheet.json")
        rows = json.loads((folder / "chords.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rows["chords"]), 16)
        self.assertIn("Chords", (folder / "chords.txt").read_text(encoding="utf-8"))
        # the original sheet was not touched
        self.assertEqual(S.chord_stats(S.load(self.sheet))[:2], (0, 16))
        # a second run makes a second folder and never overwrites
        run([self.wav, "--sheet", self.sheet, "--out", out_dir])
        self.assertTrue((out_dir / "chords-2" / "sheet.json").is_file())

    def test_same_input_same_bytes(self):
        a = run([self.wav, "--sheet", self.sheet, "--out", self.tmp / "a"])["summary"]
        b = run([self.wav, "--sheet", self.sheet, "--out", self.tmp / "b"])["summary"]
        self.assertIn("takes no --seed", run([self.wav, "--sheet", self.sheet, "--seed", "7"])["err"])     # nothing in it is random
        self.assertIsNone(a.get("error"))
        self.assertEqual((self.tmp / "a" / "chords-1" / "chords.json").read_bytes(), (self.tmp / "b" / "chords-1" / "chords.json").read_bytes())
        self.assertEqual((self.tmp / "a" / "chords-1" / "sheet.json").read_bytes(), (self.tmp / "b" / "chords-1" / "sheet.json").read_bytes())

    def test_json_output(self):
        r = run([self.wav, "--sheet", self.sheet, "--json"])
        d = json.loads(r["text"])
        self.assertEqual(d["command"], "hypnomix chords")
        self.assertTrue(d["report_only"])
        self.assertEqual(len(d["chords"]), 16)
        self.assertEqual({"bar", "beat", "label", "conf", "alts", "bass", "source", "ask"} - set(d["chords"][0]), set())
        self.assertIn("sheet", d)

    def test_filling_keeps_chords_and_lock_and_replace(self):
        sh = S.load(self.sheet)
        CH.apply_sets(sh, ["1: Dm", "2: Dm"])                               # chords the person already has (wrong on purpose)
        sp = self.tmp / "half.json"
        S.save(sp, sh)
        d = json.loads(run([self.wav, "--sheet", sp, "--json"])["text"])
        labels = [b["chords"][0]["label"] for b in d["sheet"]["bars"]]
        self.assertEqual(labels[:3], ["Dm", "Dm", "C"])                      # filled only the bars with no chord
        self.assertEqual({x["bar"] for x in d["disagreements"]}, {1, 2})
        d = json.loads(run([self.wav, "--sheet", sp, "--replace", "--lock", "2", "--json"])["text"])
        labels = [b["chords"][0]["label"] for b in d["sheet"]["bars"]]
        self.assertEqual(labels[:3], ["Am", "Dm", "C"])                      # bar 2 locked, bar 1 read again
        r = run([self.wav, "--sheet", sp, "--lock", "99"])
        self.assertIn("99", r["err"])
        r = run([self.wav, "--lock", "2"])
        self.assertIn("lead sheet", r["err"])

    def test_set_corrections_into_a_new_sheet(self):
        out_dir = self.tmp / "o"
        r = run([self.wav, "--sheet", self.sheet, "--out", out_dir])
        sp = out_dir / "chords-1" / "sheet.json"
        r = run([sp, "--set", "5: Em", "--set", "6.3: F/C", "--out", out_dir, "--approve"])
        self.assertIsNone(r["err"], r["err"])
        self.assertIn("you corrected bars 5, 6", r["text"])
        new = S.load(out_dir / "chords-2" / "sheet.json")
        self.assertEqual(new["bars"][4]["chords"][0]["label"], "Em")
        self.assertEqual(new["bars"][4]["chords"][0]["conf"], 1.0)
        self.assertEqual([c["label"] for c in new["bars"][5]["chords"]], ["F", "F/C"])
        self.assertTrue(new["approved"])
        self.assertEqual(S.load(sp)["bars"][4]["chords"][0]["label"], "Am")           # the sheet that was corrected is unchanged
        self.assertIn("Em", run([sp, "--set", "5: Em"])["text"])

    def test_corrections_answer_the_questions(self):
        out_dir = self.tmp / "o"
        run([self.wav, "--sheet", self.sheet, "--out", out_dir, "--replace"])
        sp = out_dir / "chords-1" / "sheet.json"
        sh = S.load(sp)
        asked = [q["bars"][0] for q in sh["questions"] if isinstance(q, dict) and q.get("bars")]
        if not asked:
            self.skipTest("this reading raised no questions")
        run([sp, "--set", f"{asked[0]}: Am", "--out", out_dir])
        new = S.load(out_dir / "chords-2" / "sheet.json")
        still = [q["bars"][0] for q in new["questions"] if isinstance(q, dict) and q.get("bars")]
        self.assertNotIn(asked[0], still)

    def test_a_new_sheet_from_the_recording_alone(self):
        r = run([self.wav, "--json"])
        self.assertIsNone(r["err"], r["err"])
        d = json.loads(r["text"])
        sh = d["sheet"]
        self.assertTrue(d["new_sheet"])
        self.assertEqual(S.validate(sh), [])
        self.assertIn(len(sh["bars"]), (15, 16, 17))                         # the beat was followed, not given
        self.assertFalse(sh["approved"])
        self.assertEqual(sh["time"]["kind"], "bars")
        labels = [b["chords"][0]["label"] for b in sh["bars"] if b["chords"]]
        want = ["Am", "F", "C", "G"]
        # allow the first bar line to be a bar off: the beat tracker guesses it
        best = max(sum(1 for i, l in enumerate(labels) if l.split("/")[0] == want[(i + sh_) % 4]) for sh_ in range(4))
        measured(f"a new sheet from the recording alone (bar lines beat-tracked): {best}/{len(labels)} chords right (up to a bar of shift)")
        self.assertGreaterEqual(best / float(len(labels)), 0.75)

    def test_stems_leave_out_drums_and_vocals(self):
        folder = self.tmp / "stems"
        self.s.write_wavs(folder)
        r = run([folder / "drums.wav", folder / "bass.wav", folder / "pad.wav", folder / "vocal.wav", "--sheet", self.sheet])
        self.assertIsNone(r["err"])
        self.assertIn("left out of the reading (drums and vocals): drums.wav, vocal.wav", r["text"])
        r2 = run([folder, "--sheet", self.sheet, "--json"])                  # a folder of stems, every wav in it
        self.assertIsNone(r2["err"])
        d = json.loads(r2["text"])
        self.assertEqual(len(d["chords"]), 16)
        self.assertTrue(any("left out of the reading" in w for w in d["warnings"]))

    def test_errors_are_one_plain_sentence(self):
        for argv, word in (([], "nothing to read"), ([self.tmp / "nope.wav"], "can't find"), ([self.sheet], "no chords"),
                           ([self.wav, "--sheet", self.sheet, "--set", "x"], "can't read --set"),
                           ([self.wav, "--sheet", self.sheet, "--set", "20: Am"], "no bar 20"),
                           ([self.wav, "--sheet", self.sheet, "--out", self.wav], "is a file"),
                           ([self.sheet, self.sheet], "only one lead sheet")):
            r = run(argv)
            self.assertIsNotNone(r["err"], argv)
            self.assertIn(word, r["err"])

    def test_it_is_a_registered_command(self):
        names = [n for _, items in cli.GROUPS for n, _, _ in items]
        self.assertIn("chords", names)


# ================================================================ the bar grid
class GridTest(unittest.TestCase):
    def test_tempo_maps_survive_the_trip_into_a_sheet(self):
        maps = [TimeMap.constant(96.0, 0.5, 4), TimeMap.from_points([(0.0, 90.0), (64.0, 120.0)], 0.0, 4),
                TimeMap.from_steps([(0.0, 100.0), (16.0, 80.0), (32.0, 110.0)], 0.0, 4),
                TimeMap.from_points([(0.0, 100.0), (16.0, 100.0), (16.0, 140.0), (32.0, 140.0)], 0.0, 4)]
        for tm in maps:
            sh = CH.sheet_from_timemap("t", tm, 12, {"kind": "midi"})
            self.assertEqual(S.validate(sh), [])
            back = S.timemap(sh)
            for beat in (0.0, 3.0, 15.9, 16.5, 31.0, 47.0):
                self.assertAlmostEqual(float(back.sec(beat)), float(tm.sec(beat)), places=4, msg=f"{tm.describe()} at {beat}")
            for b in sh["bars"]:
                self.assertAlmostEqual(b["t0"], float(tm.sec(b["beat0"])), places=6)

    def test_bars_follow_the_audio_length(self):
        tm = TimeMap.constant(120.0, 0.0, 4)                                  # a bar is 2 s
        self.assertEqual(CH.bars_in_audio(tm, 16.0), 8)
        self.assertEqual(CH.bars_in_audio(tm, 16.8), 8)                       # a bar less than half there is not counted
        self.assertEqual(CH.bars_in_audio(tm, 17.2), 9)

    def test_an_empty_recording_is_one_sentence(self):
        with self.assertRaises(CreateError):
            CH.sheet_from_timemap("t", TimeMap.constant(120.0), 0, {})

# ================================================================ repairs: bar lines, stems, keys, odd inputs
def bars_right(j, truth_labels):
    """How many bars of the truth got the right first chord in a --json report (read by bar number, no shift allowed)."""
    got = {}
    for r in j["chords"]:
        got.setdefault(r["bar"], r["label"])
    return sum(1 for i, t in enumerate(truth_labels) if S.parse_chord(got.get(i + 1, "N.C."))["label"] == S.parse_chord(t)["label"])


class BarLineRepairTest(Tmp):
    """A recording read with no lead sheet and no --bpm has its bar lines from the beat tracker, which can take the beat at half or
    double speed or put bar 1 on the wrong beat. The reader decodes the chords on the tracker's choice and on the alternatives."""

    def one(self, chords, bpm, **kw):
        s = F.song(bars=16, bpm=float(bpm), key="A minor", chords=chords, **kw)
        d = self.tmp / f"{chords.replace(' ', '_').replace('#', 's')}_{bpm}"
        d.mkdir()
        w = s.write_wavs(d)
        return s, w

    def test_slow_and_fast_tempos_land_in_the_right_bars(self):
        total = ok = 0
        for chords, bpm in (("Am F C G", 72), ("D Bm G A", 72), ("Am F C G", 150), ("Eb Cm Ab Bb", 80), ("G Em C D", 128)):
            s, w = self.one(chords, bpm)
            r = run([w["mix"], "--json"])
            self.assertIsNone(r["err"], r["err"])
            j = json.loads(r["text"])
            n = bars_right(j, s.truth["chords"])
            total += 16
            ok += n
            self.assertEqual(j["bars"], 16, f"{chords} at {bpm}")
            self.assertGreaterEqual(n, 14, f"{chords} at {bpm}: {n}/16 bars right")
        measured(f"beat-tracked bar lines at 72, 80, 128 and 150 BPM (the tracker alone got 0 to 10 of 16 at 72 and 3 to 6 at 150): {ok}/{total}")

    def test_a_steady_tempo_is_left_alone(self):
        s, w = self.one("Am F C G", 100)
        j = json.loads(run([w["mix"], "--json"])["text"])
        self.assertFalse(j["bar_lines"]["doubtful"])
        self.assertEqual(bars_right(j, s.truth["chords"]), 16)
        self.assertEqual(j["bar_lines"]["why"], "")

    def test_a_refitted_grid_is_said_loudly(self):
        s, w = self.one("Am F C G", 72)
        r = run([w["mix"], "--json"])
        j = json.loads(r["text"])
        self.assertTrue(j["bar_lines"]["doubtful"])
        self.assertIn("steady", j["bar_lines"]["why"])
        self.assertIn("bar lines", j["sheet"]["questions"][0]["text"])           # the first question is about the bar lines
        txt = run([w["mix"]])["text"]
        self.assertIn("CHECK THE BAR LINES FIRST", txt)
        # and the chords are less sure of themselves than they would be on bar lines that were given
        given = json.loads(run([w["mix"], "--bpm", 72, "--json"])["text"])
        self.assertLess(np.mean([c["conf"] for c in j["chords"]]), np.mean([c["conf"] for c in given["chords"]]))

    def test_a_given_tempo_still_works(self):
        s, w = self.one("Am F C G", 72)
        j = json.loads(run([w["mix"], "--bpm", 72, "--json"])["text"])
        self.assertGreaterEqual(bars_right(j, s.truth["chords"]), 15)

    def test_a_tempo_ramp_and_a_key_change_stay_right_without_a_hint(self):
        s = F.song(bars=16, tempo_ramp=(90.0, 112.0), chords="Am F C G")
        d = self.tmp / "ramp"
        d.mkdir()
        j = json.loads(run([s.write_wavs(d)["mix"], "--json"])["text"])
        n = bars_right(j, s.truth["chords"])
        self.assertGreaterEqual(n, 15)
        self.assertFalse(j["bar_lines"]["doubtful"])
        s2 = F.song(bars=16, chords="Am F C G", key_change=(9, "F major", "F Bb C F"))
        d2 = self.tmp / "keych"
        d2.mkdir()
        j2 = json.loads(run([s2.write_wavs(d2)["mix"], "--json"])["text"])
        self.assertGreaterEqual(bars_right(j2, s2.truth["chords"]), 15)
        measured(f"beat-tracked bars, tempo ramp 90 to 112: {n}/16; key change at bar 9: {bars_right(j2, s2.truth['chords'])}/16")

    def test_the_path_log_probability_and_phase_choice(self):
        # bar lines that are right put the chord changes on bar lines; a half-bar shift puts them mid-bar
        y, sh, truth = make_song(twice(["Am", "F", "C", "G"] * 3), per_bar=2, bpm=100.0)
        fe = CH.audio_frontend(y, True)
        p = P.resolve({}, CH.PARAMS, CH.PRESETS)
        voc = CH.Vocab(p["vocab"])
        starts = [i * 2.4 for i in range(13)]
        right = CH.grid_fit(fe, starts, 4, p, voc)
        shifted = CH.grid_fit(fe, [t + 1.2 for t in starts], 4, p, voc)
        self.assertLessEqual(right["mid"], 0.2)
        self.assertGreater(shifted["mid"], 0.5)
        self.assertGreater(right["J"], shifted["J"])

    def test_the_steady_fit_finds_the_period_the_tracker_lost(self):
        # beats at half the true period for a stretch, then at the true period, then half again: what a lost tempo looks like
        true = 0.8
        t, beats = 1.0, []
        for per, n in ((true / 2, 30), (true, 32), (true / 2, 30)):
            for _ in range(n):
                beats.append(t)
                t += per
        beats = np.array(beats)
        cl = CH._clusters(np.diff(beats))
        self.assertEqual(sorted(round(c[0], 2) for c in cl), [0.4, 0.8])
        sb = CH._steady_beats(beats, 0.8, float(beats[-1]))
        self.assertAlmostEqual(float(np.median(np.diff(sb))), 0.8, places=2)
        self.assertLess(float(np.ptp(np.diff(sb))), 0.01)                      # one steady period over the whole length
        self.assertGreater(len(sb), 60)


class StemsRepairTest(Tmp):
    def setUp(self):
        super().setUp()
        self.s = F.song(bars=16, bpm=100.0, key="A minor", chords="Am F C G")
        self.w = self.s.write_wavs(self.tmp / "stems")

    def test_the_helps_stems_example_reads_every_bar(self):
        d = self.tmp / "stems"
        r = run([d / "drums.wav", d / "bass.wav", d / "pad.wav", d / "vocal.wav", "--json"])
        self.assertIsNone(r["err"], r["err"])
        j = json.loads(r["text"])
        self.assertEqual(j["bars"], 16)
        self.assertGreaterEqual(bars_right(j, self.s.truth["chords"]), 15)
        self.assertTrue(any("sum of all 4 files" in w for w in j["warnings"]))
        self.assertFalse(any("first file given" in w for w in j["warnings"]))
        # the help's own example is that one
        self.assertIn("hypnomix chords drums.wav bass.wav pad.wav vocal.wav", CH.__doc__)

    def test_a_folder_whose_first_file_has_no_hits_still_follows_the_beat(self):
        d = self.tmp / "stems"
        f = self.tmp / "nohits"
        f.mkdir()
        for n in ("bass", "pad", "kick"):
            (f / f"{n}.wav").write_bytes((d / f"{n}.wav").read_bytes())
        r = run([f, "--json"])                                                   # bass.wav comes first and has no drum hits
        self.assertIsNone(r["err"], r["err"])
        j = json.loads(r["text"])
        self.assertGreaterEqual(j["bars"], 14)
        self.assertGreaterEqual(bars_right(j, self.s.truth["chords"]), 13)
        f2 = self.tmp / "four"
        f2.mkdir()
        for n in ("bass", "drums", "pad", "vocal"):
            (f2 / f"{n}.wav").write_bytes((d / f"{n}.wav").read_bytes())
        j2 = json.loads(run([f2, "--json"])["text"])
        self.assertEqual(bars_right(j2, self.s.truth["chords"]), 16)

    def test_a_file_named_like_a_mix_is_followed_first(self):
        d = self.tmp / "stems"
        j = json.loads(run([d / "bass.wav", d / "mix.wav", d / "pad.wav", "--json"])["text"])
        self.assertTrue(any("followed in 'mix.wav'" in w for w in j["warnings"]))
        self.assertEqual(bars_right(j, self.s.truth["chords"]), 16)

    def test_the_beat_source_picks_and_sums(self):
        d = self.tmp / "stems"
        with tempfile.TemporaryDirectory() as wd:
            p, how = CH.beat_source([d / "bass.wav", d / "mix.wav"], wd)
            self.assertEqual(p.name, "mix.wav")
            p, how = CH.beat_source([d / "bass.wav"], wd)
            self.assertEqual((p.name, how), ("bass.wav", ""))
            p, how = CH.beat_source([d / "bass.wav", d / "pad.wav"], wd)
            self.assertEqual(p.name, "beat-sum.wav")
            import soundfile as sf
            y, sr = sf.read(str(p))
            self.assertEqual(sr, CH.AUDIO_SR)
            self.assertLessEqual(float(np.abs(y).max()), 0.91)


class KeyRepairTest(Tmp):
    """C major and A minor hold the same notes: the chord the passage begins on decides, and the doubt is said."""

    def keys_of(self, chords):
        s = F.song(bars=16, bpm=100.0, key="A minor", chords=chords)
        d = self.tmp / chords.replace(" ", "_").replace("#", "s")
        d.mkdir()
        j = json.loads(run([s.write_wavs(d)["mix"], "--bpm", 100, "--json"])["text"])
        return {b["key"]["name"] for b in j["sheet"]["bars"]}, j

    def test_minor_progressions_that_begin_on_the_minor_chord_are_minor(self):
        got = {}
        for chords, want in (("Am F C G", "A minor"), ("Em C G D", "E minor"), ("F#m D A E", "F# minor"), ("Bm G D A", "B minor"),
                             ("Am Dm E Am", "A minor"), ("Am G F E", "A minor"), ("C Am F G", "C major")):
            names, j = self.keys_of(chords)
            got[chords] = sorted(names)
            self.assertEqual(names, {want}, chords)
        measured(f"keys of seven progressions (was the relative major for four of them): {got}")

    def test_the_relative_key_is_a_question_when_the_notes_cannot_settle_it(self):
        names, j = self.keys_of("Am F C G")
        qs = [q["text"] for q in j["sheet"]["questions"] if "key:" in q["text"]]
        self.assertEqual(len(qs), 1)
        self.assertIn("A minor or C major", qs[0])
        self.assertIn("(or C major)", run([self.tmp / "Am_F_C_G" / "mix.wav", "--bpm", 100])["text"])
        self.assertTrue(all("alt" not in b["key"] for b in j["sheet"]["bars"]))          # the sheet holds a plain key
        self.assertEqual(S.validate(j["sheet"]), [])

    def test_a_clear_minor_is_not_a_question(self):
        names, j = self.keys_of("Am Dm E Am")
        self.assertFalse([q for q in j["sheet"]["questions"] if "key:" in q["text"]])

    def test_a_typed_chart_beginning_on_the_minor_chord_is_minor(self):
        j = json.loads(run(["--typed", "Am F C G", "--bpm", 100, "--json"])["text"])
        self.assertEqual({b["key"]["name"] for b in j["sheet"]["bars"]}, {"A minor"})
        j = json.loads(run(["--typed", "C Am F G", "--bpm", 100, "--json"])["text"])
        self.assertEqual({b["key"]["name"] for b in j["sheet"]["bars"]}, {"C major"})


class OddInputRepairTest(Tmp):
    def test_a_recording_with_no_clear_beat_is_not_called_silent(self):
        import soundfile as sf
        f = self.tmp / "one.wav"
        sf.write(str(f), (0.3 * np.sin(2 * np.pi * 220 * np.arange(44100) / 44100)).astype("float32"), 44100)
        r = run([f])
        self.assertIsNotNone(r["err"])
        self.assertIn("too short, or has no clear beats", r["err"])
        self.assertIn("--bpm", r["err"])
        self.assertIn("--sheet", r["err"])
        self.assertNotIn("silent", r["err"])
        z = self.tmp / "zero.wav"
        sf.write(str(z), np.zeros(44100 * 4, dtype="float32"), 44100)
        self.assertIn("silent", run([z])["err"])

    def test_a_tempo_given_makes_steady_bars_when_no_beat_is_found(self):
        import soundfile as sf
        f = self.tmp / "pad.wav"
        t = np.arange(44100 * 12) / 44100.0
        y = sum(0.1 * np.sin(2 * np.pi * hz * t) for hz in (220.0, 277.18, 329.63)).astype("float32")      # one long A major chord
        sf.write(str(f), y, 44100)
        r = run([f, "--bpm", 120, "--json"])
        self.assertIsNone(r["err"], r["err"])
        j = json.loads(r["text"])
        self.assertEqual(j["bars"], 6)
        self.assertTrue(j["bar_lines"]["doubtful"])
        self.assertEqual({c["label"] for c in j["chords"]}, {"A"})

    def test_typed_start_without_a_recording_is_refused(self):
        r = run(["--typed", "Am F C G", "--bpm", 100, "--typed-start", 3])
        self.assertIn("--typed-start needs a recording or a lead sheet", r["err"])
        self.assertIsNone(run(["--typed", "Am F C G", "--bpm", 100])["err"])

    def test_a_project_alone_says_what_is_missing(self):
        s = F.song(bars=8, bpm=100.0, key="A minor", chords="Am F C G")
        rpp = s.write_rpp(self.tmp)
        r = run([rpp])
        self.assertIn(Path(rpp).name, r["err"])
        self.assertIn("gives a tempo but no recording", r["err"])
        self.assertNotIn("too short, or silent", r["err"])

    def test_a_correction_run_does_not_claim_to_have_listened(self):
        s = F.song(bars=8, bpm=100.0, key="A minor", chords="Am F C G")
        d = self.tmp / "a"
        d.mkdir()
        w = s.write_wavs(d)
        j = json.loads(run([w["mix"], "--bpm", 100, "--json"])["text"])
        sheet = self.tmp / "sheet.json"
        sheet.write_text(json.dumps(j["sheet"]), encoding="utf-8")
        r = run([sheet, "--set", "3: Dm"])
        self.assertIsNone(r["err"], r["err"])
        self.assertNotIn("first draft", r["text"])
        self.assertNotIn("Nothing was judged by ear", r["text"])
        self.assertIn("you corrected bar 3", r["text"])
        self.assertIn("first draft", run([w["mix"], "--bpm", 100])["text"])          # reading audio still says it

    def test_noise_names_no_key(self):
        import soundfile as sf
        f = self.tmp / "noise.wav"
        sf.write(str(f), (0.2 * np.random.default_rng(1).standard_normal(22050 * 15)).astype("float32"), 22050)
        r = run([f, "--bpm", 100, "--json"])
        self.assertIsNone(r["err"], r["err"])
        txt = run([f, "--bpm", 100])["text"]
        self.assertIn("no chord was heard", txt)
        self.assertNotIn("key C major", txt)
        j = json.loads(r["text"])
        self.assertTrue(all(c["label"] == "N.C." for c in j["chords"]))
        self.assertTrue(all(b["key"]["conf"] == 0 for b in j["sheet"]["bars"]))


class HelpHonestyTest(unittest.TestCase):
    """The accuracy that is printed is the accuracy that was measured: with true bar lines, and with beat-tracked bar lines."""

    def test_the_help_and_the_article_give_both_numbers(self):
        art = (Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "wiki" / "articles" / "30-chords.html").read_text(encoding="utf-8")
        for text in (CH.__doc__, art):
            self.assertIn("true bar lines", text)
            self.assertIn("beat-tracked", text)
            for figure in ("58 percent", "90 percent", "96 percent", "690 of 768", "442 of 768"):
                self.assertIn(figure, text)
            self.assertIn("--bpm", text)



if __name__ == "__main__":
    unittest.main()
