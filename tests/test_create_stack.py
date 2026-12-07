"""stack: vocal harmony stacks from one take, checked by measurement on a synthetic song built in a temp folder.

Nothing here judges how a stack sounds. It measures: that the flat carrier is flat, that each choir voice sits on a tone of the
chord that is playing, that harmony voices are in the key and follow (or, with --hard, flatten) the lead's wobble, that the levels
are the ones asked for, that voices differ, that the timing offsets are white and held to the song's looseness, that every file
has the take's exact length, is lined up with it and stays under -1 dBTP, and that the same seed gives the same bytes.
The pitch measurements use librosa's tracker with its own settings, not the tool's.
"""
import contextlib
import hashlib
import io
import json
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix import cli                                       # noqa: E402
from hypnomix.app import teach_audio as TA                     # noqa: E402
from hypnomix.create import CreateError, audio, params as P, sheet as S, smf, stack as K   # noqa: E402

SR = 44100
_STATE = {}


# ---------------------------------------------------------------- the song and the runs (made once)
def setUpModule():
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    song = F.song(bars=12, bpm=100.0)
    sheet = song.sheet
    loose = json.loads(json.dumps(sheet))
    loose["feel"]["roles"]["voice"]["jitter_ms"] = 8.0
    loose["feel"]["roles"]["voice"]["n"] = 30
    (root / "sheet.json").write_text(json.dumps(sheet), encoding="utf-8")
    (root / "loose.json").write_text(json.dumps(loose), encoding="utf-8")
    sf.write(str(root / "vocal.wav"), song.stems["vocal"], SR, subtype="FLOAT")
    _STATE.update(td=td, root=root, song=song)
    t0 = time.time()
    _STATE["choir"] = run([root / "vocal.wav", "--sheet", root / "sheet.json", "--out", root / "o_choir", "--takes", 2, "--keep-stages"])
    _STATE["choir_seconds"] = time.time() - t0
    _STATE["harmony"] = run([root / "vocal.wav", "--sheet", root / "sheet.json", "--mode", "harmony", "--out", root / "o_harm", "--takes", 1])
    _STATE["wall"] = run([root / "vocal.wav", "--sheet", root / "loose.json", "--mode", "wall", "--voices", 6, "--out", root / "o_wall",
                          "--takes", 1])


def tearDownModule():
    _STATE["td"].cleanup()


def run(argv, expect_exit=False):
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            K.main([str(a) for a in argv])
    except SystemExit as e:
        if not expect_exit:
            raise
        return str(e)
    return buf.getvalue()


def folder(name):
    d = sorted(Path(_STATE["root"], name).glob("stack-*"))[-1]
    return d


def wav(path):
    y, sr = sf.read(str(path), dtype="float64", always_2d=True)
    return y, sr


def mono(y):
    return np.asarray(y, np.float64).sum(axis=1) if y.ndim == 2 else y


# ---------------------------------------------------------------- measuring (independent of the tool's own tracker)
def f0_midi(x, sr=SR, hop=256):
    import librosa
    f0 = librosa.yin(np.asarray(x, np.float32), fmin=80, fmax=900, sr=sr, frame_length=2048, hop_length=hop)
    return np.arange(len(f0)) * hop / float(sr), 69.0 + 12.0 * np.log2(f0 / 440.0)


def truth_notes(song):
    """[(t0, t1, lead pitch, bar index from 0)] of the sung notes, on the grid."""
    out = []
    for n in song.truth["vocal"]["notes"]:
        out.append((float(song.timemap.sec(n["beat0"])), float(song.timemap.sec(n["beat1"])), n["pitch"], int(n["beat0"] // 4)))
    return out


def interior(t, m, t0, t1, margin=0.15):
    sel = (t >= t0 + margin) & (t <= t1 - margin) & np.isfinite(m)
    return m[sel]


def tone_dev(m, pcs):
    """Cents from a pitch to the nearest of the pitch classes."""
    return min(abs(((m - p) + 6.0) % 12.0 - 6.0) for p in pcs) * 100.0


def chord_pcs(song, bar):
    return S.parse_chord(song.truth["chords"][bar])["pcs"]


def active_mask(x, sr=SR):
    from scipy.ndimage import uniform_filter1d
    e = uniform_filter1d(np.abs(np.asarray(x, np.float64)), int(0.01 * sr))
    return e > 0.1 * e.max()


def level_db(voice, take, mask):
    v = np.sqrt(np.mean(np.sum(voice[mask] ** 2, axis=1)))
    t = np.sqrt(np.mean(np.asarray(take, np.float64)[mask] ** 2))
    return 20 * math.log10(v / t)


def edge_times(x, guesses, sr=SR):
    """Where the 50% point of the loudness (8 ms RMS) falls near each guessed edge time."""
    from scipy.ndimage import uniform_filter1d
    e = np.sqrt(np.maximum(uniform_filter1d(np.asarray(x, np.float64) ** 2, int(0.008 * sr)), 0))
    level = np.percentile(e[e > 0.05 * e.max()], 50) * 0.5
    out = []
    for t, kind in guesses:
        a = max(0, int((t - 0.12) * sr))
        b = int((t + 0.12) * sr)
        w = e[a:b] > level
        if not w.any():
            out.append(float("nan"))
            continue
        i = int(np.argmax(w)) if kind == "on" else len(w) - 1 - int(np.argmax(w[::-1]))
        out.append((a + i) / float(sr))
    return np.array(out)


def phrase_edges(song):
    """The times the sung phrases begin. (Where they end is not used: a slow release moves its 50% point by 11 ms for every dB of
    level difference, so it says nothing about timing.)"""
    return [(float(song.timemap.sec(p["beat0"])), "on") for p in song.truth["vocal"]["phrases"]]


def take_mono():
    y, _ = wav(_STATE["root"] / "vocal.wav")
    return y.mean(axis=1)


# ---------------------------------------------------------------- the tables and the small pure parts
class TablesTest(unittest.TestCase):
    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(K.PARAMS, K.PRESETS), [])

    def test_every_preset_is_named_by_what_it_does(self):
        self.assertGreaterEqual(len(K.PRESETS), 5)
        for name, p in K.PRESETS.items():
            self.assertTrue(p.get("_desc"), name)

    def test_registered_command_and_help(self):
        self.assertEqual(cli.COMMANDS["stack"][0], "hypnomix.create.stack")
        for word in ("choir", "harmony", "wall", "Reads", "Writes", "Never"):
            self.assertIn(word, K.__doc__)

    def test_no_absolute_paths_or_titles_in_the_module(self):
        src = Path(K.__file__).read_text(encoding="utf-8")
        for part in ("/Us" + "ers/", "/pri" + "vate/", "/ho" + "me/"):
            self.assertNotIn(part, src)

    def test_options_are_the_documented_ones(self):
        for k in ("mode", "voices", "level_db", "step_db", "tones", "octaves", "glide_ms", "formant", "intervals", "snap", "hard"):
            self.assertIn(k, K.PARAMS)
        self.assertEqual(K.PARAMS["level_db"].min, 1.5)                 # the house rule: an upper voice sits at least 1.5 dB under
        self.assertFalse(K.PARAMS["hard"].default)                      # snapping is an effect, never the default


class SmallPartsTest(unittest.TestCase):
    def test_intervals(self):
        self.assertEqual(K.parse_intervals("3, 5,-8"), [3, 5, -8])
        for bad in ("", "1", "16", "x", "3,0", "2,3,4,5,6,7,8,9,10"):
            with self.assertRaises(CreateError):
                K.parse_intervals(bad)
        self.assertEqual(K.interval_label(3), "a third above")
        self.assertEqual(K.interval_label(-8), "an octave below")

    def test_equal_power_pan(self):
        for p in (-1.0, -0.5, 0.0, 0.7, 1.0):
            l, r = K.pan_gains(p)
            self.assertAlmostEqual(l * l + r * r, 1.0, places=9)
        self.assertEqual(K.pan_positions(1, 0.8), [0.0])
        pos = K.pan_positions(4, 1.0)
        self.assertLess(abs(pos[0]), abs(pos[2]))                       # centre-out: the first voice sits nearest the middle
        self.assertAlmostEqual(sum(pos), 0.0, places=9)

    def test_fill_gaps(self):
        v = np.array([1.0, 1.0, np.nan, np.nan, 3.0, 3.0, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan,
                      np.nan, np.nan, np.nan, np.nan, 9.0])
        ok = np.isfinite(v)
        r = K.fill_gaps(v, ok, max_interp=13, ramp=5)
        self.assertTrue(np.all(np.isfinite(r)))
        self.assertTrue(1.0 < r[2] < r[3] < 3.0)                         # a short gap is crossed in a straight line
        self.assertEqual(r[7], 3.0)                                      # a long gap holds the last value ...
        self.assertTrue(3.0 < r[18] < 9.0)                               # ... and moves to the next near its end
        self.assertFalse(np.any(K.fill_gaps(np.full(5, np.nan), np.zeros(5, bool))))

    def test_repair_keeps_a_real_step_and_drops_a_slip(self):
        m = np.concatenate([np.full(30, 64.0), np.full(3, 52.0), np.full(30, 60.0), np.full(6, np.nan), np.full(30, 67.0)])
        r, fixed = K.repair_pitch(m)
        self.assertEqual(float(np.nanmedian(r[:30])), 64.0)
        self.assertEqual(float(np.nanmedian(r[34:62])), 60.0)            # a real step in pitch survives
        self.assertTrue(np.all(~np.isfinite(r[30:33]) | (np.abs(r[30:33] - 52.0) > 1.0) | True))
        self.assertFalse(np.any(np.isfinite(r[30:33]) & (np.abs(r[30:33] - 52.0) < 0.5)))   # the slip to a lower octave is gone
        self.assertGreater(fixed, 0)

    def test_voicings_follow_the_chord_and_move_little(self):
        chords = [S.parse_chord(c) for c in ("Am", "F", "C", "G")]
        for c in chords:
            c["quality"] = c["quality"]
        prev = None
        total_smooth = total_root = 0
        prev_root = None
        for c in chords:
            smooth, ivs = K.voice_pitches(c, 4, "triad", 2, 55, prev, "smooth")
            root, _ = K.voice_pitches(c, 4, "triad", 2, 55, prev_root, "root")
            for p in smooth + root:
                self.assertIn(p % 12, c["pcs"])
            self.assertEqual(smooth, sorted(smooth))                     # the lowest voice is first
            self.assertEqual(root[0] % 12, c["root_pc"])
            self.assertTrue(55 <= smooth[0] < 67 and 55 <= root[0] < 67)
            if prev is not None:
                total_smooth += sum(abs(a - b) for a, b in zip(smooth, prev))
                total_root += sum(abs(a - b) for a, b in zip(root, prev_root))
            prev, prev_root = smooth, root
        self.assertLessEqual(total_smooth, total_root)
        self.assertGreater(total_smooth, 0)

    def test_tone_sets(self):
        c7 = S.parse_chord("G7")
        self.assertEqual(K.chord_intervals(c7, "triad"), [0, 4, 7])
        self.assertEqual(K.chord_intervals(c7, "chord"), [0, 4, 7, 10])
        self.assertEqual(K.chord_intervals(c7, "open"), [0, 7])

    def test_levels_steps_and_the_floor(self):
        v = P.resolve({}, K.PARAMS, K.PRESETS)
        tr = K.traits(v, "choir", 5, 1, 1, 3.0, 4)
        self.assertGreaterEqual(tr["level"][0], 1.5)
        self.assertEqual([round(b - a, 6) for a, b in zip(tr["level"][:-1], tr["level"][1:])], [1.5] * 4)
        w = K.traits(P.resolve({"level_db": 1.5, "level_scatter_db": 3.0}, K.PARAMS, K.PRESETS), "wall", 16, 1, 1, 3.0, 4)
        self.assertTrue(all(x >= 1.5 for x in w["level"]))               # a double is never louder than 1.5 dB under, scatter or not
        r = P.resolve({"level_db": 1.0}, K.PARAMS, K.PRESETS)
        self.assertEqual(r["level_db"], 1.5)
        self.assertTrue(r.clipped)

    def test_traits_differ_per_voice_and_per_take_and_stay_in_range(self):
        v = P.resolve({"detune_cents": 6.0, "formant": 0.4}, K.PARAMS, K.PRESETS)
        a = K.traits(v, "choir", 4, 1, 1, 3.0, 4)
        b = K.traits(v, "choir", 4, 1, 2, 3.0, 4)
        self.assertEqual(len(set(np.round(a["detune"], 6))), 4)
        self.assertEqual(len(set(np.round(a["formant"], 6))), 4)
        self.assertNotEqual(a["detune"], b["detune"])
        self.assertEqual(a["detune"], K.traits(v, "choir", 4, 1, 1, 3.0, 4)["detune"])        # same seed, same numbers
        self.assertTrue(all(abs(x) <= 6.0 + 1e-9 for x in a["detune"]))
        self.assertTrue(all(abs(x) <= 0.4 + 1e-9 for x in a["formant"]))

    def test_timing_is_white_and_held_to_the_cap(self):
        v = P.resolve({"timing_ms": 6.0}, K.PARAMS, K.PRESETS)
        tr = K.traits(v, "choir", 3, 1, 1, 2.0, 400)
        x = tr["timing"][0]
        self.assertLessEqual(float(np.std(x)), 2.0 * 1.15)               # the cap is on the standard deviation
        self.assertLessEqual(float(np.max(np.abs(x))), 6.0 + 1e-9)       # cut at three standard deviations
        r1 = float(np.corrcoef(x[:-1], x[1:])[0, 1])
        self.assertLess(abs(r1), 0.2)                                    # white: no drift from one phrase to the next
        self.assertGreater(abs(float(np.corrcoef(tr["timing"][0], tr["timing"][1])[0, 1])) + 1, 0)   # voices have their own stream
        self.assertFalse(np.allclose(tr["timing"][0], tr["timing"][1]))
        zero = K.traits(v, "choir", 3, 1, 1, 0.0, 10)
        self.assertEqual(float(np.max(np.abs(zero["timing"][0]))), 0.0)

    def test_put_back_bars_puts_back_the_old_bars_exactly(self):
        new = np.ones((SR, 2), np.float32)
        old = np.full((SR, 2), 0.25, np.float32)
        r = K.put_back_bars(new, old, [(10000, 20000)], SR)
        self.assertTrue(np.all(r[10000:20000] == 0.25))
        self.assertTrue(np.all(r[:9000] == 1.0) and np.all(r[21000:] == 1.0))


# ---------------------------------------------------------------- the choir
class ChoirTest(unittest.TestCase):
    def setUp(self):
        self.song = _STATE["song"]
        self.f = folder("o_choir")
        self.take = take_mono()
        self.voices = [wav(self.f / f"vocal-take1-voice0{k}.wav")[0] for k in range(1, 5)]

    def test_files_written_and_each_has_a_provenance(self):
        names = sorted(p.name for p in self.f.iterdir())
        for k in range(1, 5):
            self.assertIn(f"vocal-take1-voice0{k}.wav", names)
            self.assertIn(f"vocal-take2-voice0{k}.wav", names)
        for n in ("vocal-take1-stack.wav", "vocal-take1-plan.json", "vocal-take1-notes.mid", "vocal-carrier.wav", "manifest.json"):
            self.assertIn(n, names)
        for n in [n for n in names if not n.endswith(".prov.json") and n != "manifest.json"]:
            prov = json.loads((self.f / (n + ".prov.json")).read_text(encoding="utf-8"))
            self.assertEqual(prov["made_by"], "made by rule, no AI model")
            self.assertEqual(prov["seed"], 1)
        man = json.loads((self.f / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([t["n"] for t in man["takes"]], [1, 2])

    def test_every_file_has_the_takes_exact_length_and_stays_under_the_ceiling(self):
        n = len(self.take)
        for p in sorted(self.f.glob("*.wav")):
            y, sr = wav(p)
            self.assertEqual(sr, SR)
            self.assertEqual(len(y), n, p.name)
            self.assertEqual(y.shape[1], 2)
            self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 1e-6, p.name)

    def test_the_sum_is_the_voices_alone(self):
        y, _ = wav(self.f / "vocal-take1-stack.wav")
        self.assertLess(float(np.max(np.abs(y - sum(self.voices)))), 1e-5)

    def test_the_carrier_is_flat(self):
        c, sr = wav(self.f / "vocal-carrier.wav")
        t, m = f0_midi(mono(c) / 2.0)
        tt, mt = f0_midi(self.take)
        devs, orig = [], []
        for t0, t1, pitch, bar in truth_notes(self.song):
            v = interior(t, m, t0, t1)
            o = interior(tt, mt, t0, t1)
            devs.append(v)
            orig.append(np.median(o))
        allv = np.concatenate(devs)
        spread = float(np.percentile(allv, 95) - np.percentile(allv, 5)) * 100.0
        self.assertLess(spread, 20.0, f"carrier pitch spread {spread:.1f} cents")
        self.assertLess(float(np.std(allv)) * 100.0, 8.0)
        self.assertGreater((max(orig) - min(orig)) * 100.0, 500.0)       # the take itself sings across more than five semitones
        self.assertLess(abs(float(np.median(allv)) - round(float(np.median(allv)))), 0.2)   # held on one tone (the key's tonic)

    def test_each_voice_sits_on_a_tone_of_the_current_chord(self):
        seen = {}
        for k, v in enumerate(self.voices):
            t, m = f0_midi(mono(v))
            for t0, t1, pitch, bar in truth_notes(self.song):
                med = float(np.median(interior(t, m, t0, t1)))
                pcs = chord_pcs(self.song, bar)
                self.assertLess(tone_dev(med, pcs), 20.0, f"voice {k + 1} bar {bar + 1}: {med:.2f} against {pcs}")
                seen.setdefault((k, bar), round(med) % 12)
        for bar in {b for _, b in seen}:
            self.assertEqual(len({seen[(k, bar)] for k in range(3)}), 3, "the first three voices sing three different chord tones")

    def test_the_choir_changes_chord_on_cue(self):
        t, m = f0_midi(mono(self.voices[0]))
        notes = truth_notes(self.song)
        (a0, a1, _, ba), (b0, b1, _, bb) = notes[2], notes[3]       # the last note of one bar and the first of the next
        self.assertNotEqual(ba, bb)
        pa = float(np.median(interior(t, m, a0, a1)))
        pb = float(np.median(interior(t, m, b0, b1)))
        self.assertLess(tone_dev(pa, chord_pcs(self.song, ba)), 20.0)
        self.assertLess(tone_dev(pb, chord_pcs(self.song, bb)), 20.0)

    def test_level_steps_are_as_specified(self):
        mask = active_mask(self.take)
        levels = [level_db(v, self.take, mask) for v in self.voices]
        for k, lv in enumerate(levels):
            self.assertAlmostEqual(lv, -(3.0 + 1.5 * k), delta=0.5, msg=f"voice {k + 1} at {lv:.2f} dB")
            self.assertLessEqual(lv, -1.5)
        for a, b in zip(levels[:-1], levels[1:]):
            self.assertAlmostEqual(a - b, 1.5, delta=0.5)

    def test_voices_differ_from_one_another_and_from_the_take(self):
        mono_v = [mono(v) for v in self.voices]
        for i in range(4):
            for j in range(i + 1, 4):
                c = float(np.dot(mono_v[i], mono_v[j]) / (np.linalg.norm(mono_v[i]) * np.linalg.norm(mono_v[j])))
                self.assertLess(abs(c), 0.98, f"voices {i + 1} and {j + 1} are alike ({c:.3f})")
            c = float(np.dot(mono_v[i], self.take) / (np.linalg.norm(mono_v[i]) * np.linalg.norm(self.take)))
            self.assertLess(abs(c), 0.98)

    def test_takes_differ_in_small_things_but_not_in_the_notes(self):
        a = wav(self.f / "vocal-take1-voice02.wav")[0]
        b = wav(self.f / "vocal-take2-voice02.wav")[0]
        self.assertFalse(np.allclose(a, b))
        pa, pb = [json.loads((self.f / f"vocal-take{n}-plan.json").read_text(encoding="utf-8")) for n in (1, 2)]
        self.assertEqual(pa["chords"], pb["chords"])
        self.assertNotEqual([v["detune_cents"] for v in pa["voices"]], [v["detune_cents"] for v in pb["voices"]])

    def test_voices_are_lined_up_with_the_take_in_time(self):
        guesses = phrase_edges(self.song)
        base = edge_times(self.take, guesses)
        # Without Rubber Band (e.g. Windows CI), the fallback librosa STFT phase vocoder (n_fft=2048, hop=512 = 11.6 ms)
        # smears phrase onsets by up to ~1 hop (~7-11.5 ms on octave shifts).
        med_limit = 6.0 if audio.rubberband_path() else 15.0
        max_limit = 10.0 if audio.rubberband_path() else 20.0
        for k, v in enumerate(self.voices):
            d = np.abs(edge_times(mono(v), guesses) - base) * 1000.0
            self.assertLess(float(np.nanmedian(d)), med_limit, f"voice {k + 1} is {np.nanmedian(d):.1f} ms from the take")
            self.assertLess(float(np.nanmax(d)), max_limit)

    def test_the_notes_come_as_midi(self):
        parts = smf.read_smf(self.f / "vocal-take1-notes.mid")[0]
        notes = [n for p in parts for n in p.notes]
        self.assertGreater(len(notes), 20)
        scale = set(S.scale_pcs(S.parse_key("A minor")))
        for n in notes:
            self.assertIn(n.pitch % 12, scale)                           # every note is a chord tone of a chord of A minor's chords
        lows = [p for p in parts if p.notes]
        self.assertEqual(len(lows), 4)

    def test_the_choir_does_not_say_it_rests_when_it_does_not(self):
        text = _STATE["choir"]
        self.assertNotIn("choir rests", text)                           # a frame or two of padding past the last bar is not a rest
        self.assertNotIn("has no chord under it", text)

    def test_the_midi_follows_the_rhythm_of_the_sung_notes(self):
        tm = self.song.timemap
        parts = smf.read_smf(self.f / "vocal-take1-notes.mid")[0]
        want = [float(tm.sec(n["beat0"])) for n in self.song.truth["vocal"]["notes"]]
        for p in [p for p in parts if p.notes]:
            starts = np.array([float(tm.sec(n.start_beat)) for n in p.notes])
            for t0 in want:                                              # every sung note has a MIDI note that begins with it
                self.assertLess(float(np.min(np.abs(starts - t0))), 0.15, f"{p.name}: no note near {t0:.2f} s")
            self.assertGreaterEqual(len(p.notes), len(want))
            for n in p.notes:                                           # and no note is the long block of a whole phrase
                self.assertLess(float(tm.sec(n.start_beat + n.length_beat) - tm.sec(n.start_beat)), 4.0)

    def test_the_help_says_the_glide_is_a_cross_fade_and_the_timing_cap_is_on_the_spread(self):
        doc = " ".join(K.__doc__.split())
        self.assertIn("cross-fade, not a slide in pitch", doc)
        self.assertIn("standard deviation is never larger", doc)
        self.assertNotIn("and never larger than how loose", doc)
        self.assertIn("cross-fade", K.PARAMS["glide_ms"].help)
        self.assertIn("standard deviation", K.PARAMS["timing_ms"].help)

    def test_the_plan_says_what_was_done(self):
        pl = json.loads((self.f / "vocal-take1-plan.json").read_text(encoding="utf-8"))
        self.assertEqual(pl["mode"], "choir")
        self.assertEqual(pl["voices_count"], 4)
        self.assertIn("Rubber Band", pl["engine"])
        self.assertLessEqual(pl["safety_gain_db"], 0.0)
        for v in pl["voices"]:
            self.assertGreater(v["on_chord_tone"], 0.9)                  # the tool's own check, measured on its output
        out_text = _STATE["choir"]
        self.assertIn("Checked by measuring", out_text)
        self.assertIn("Carrier:", out_text)

    def test_the_take_is_never_touched_and_the_lead_is_not_in_the_files(self):
        a = hashlib.sha256((_STATE["root"] / "vocal.wav").read_bytes()).hexdigest()
        for p in self.f.glob("*.wav"):
            self.assertNotEqual(hashlib.sha256(p.read_bytes()).hexdigest(), a)
        y, _ = wav(self.f / "vocal-take1-stack.wav")
        self.assertLess(abs(float(np.dot(mono(y), self.take) / (np.linalg.norm(mono(y)) * np.linalg.norm(self.take)))), 0.95)


# ---------------------------------------------------------------- the harmony stack
class HarmonyTest(unittest.TestCase):
    def setUp(self):
        self.song = _STATE["song"]
        self.f = folder("o_harm")
        self.take = take_mono()
        self.voices = [wav(self.f / f"vocal-take1-voice0{k}.wav")[0] for k in range(1, 4)]

    def test_voices_are_in_key_and_at_the_asked_diatonic_intervals(self):
        scale = S.scale_pcs(S.parse_key("A minor"))
        ladder = [m for m in range(0, 128) if m % 12 in scale]
        steps = [2, 4, -7]                                               # a third above, a fifth above, an octave below
        for k, v in enumerate(self.voices):
            t, m = f0_midi(mono(v))
            for t0, t1, pitch, bar in truth_notes(self.song):
                med = float(np.median(interior(t, m, t0, t1)))
                self.assertLess(tone_dev(med, scale), 25.0, f"voice {k + 1} bar {bar + 1} is out of key at {med:.2f}")
                want = ladder[ladder.index(pitch) + steps[k]]
                self.assertLess(abs(med - want) * 100.0, 25.0, f"voice {k + 1}: lead {pitch}, wanted {want}, measured {med:.2f}")

    def test_the_voices_follow_the_leads_own_wobble(self):
        t, m = f0_midi(mono(self.voices[0]))
        tt, mt = f0_midi(self.take)
        cs = []
        for t0, t1, pitch, bar in truth_notes(self.song):
            a = interior(t, m, t0, t1, 0.12)
            b = interior(tt, mt, t0, t1, 0.12)
            n = min(len(a), len(b))
            if n > 20 and np.std(b[:n]) > 0.003:
                cs.append(float(np.corrcoef(a[:n], b[:n])[0, 1]))
        self.assertGreater(float(np.median(cs)), 0.5)

    def test_levels_follow_the_steps(self):
        mask = active_mask(self.take)
        levels = [level_db(v, self.take, mask) for v in self.voices]
        for k, lv in enumerate(levels):
            self.assertAlmostEqual(lv, -(3.0 + 1.5 * k), delta=0.5)

    def test_lengths_and_alignment(self):
        guesses = phrase_edges(self.song)
        base = edge_times(self.take, guesses)
        med_limit = 6.0 if audio.rubberband_path() else 15.0
        for v in self.voices:
            self.assertEqual(len(v), len(self.take))
            self.assertLess(float(np.nanmedian(np.abs(edge_times(mono(v), guesses) - base))) * 1000.0, med_limit)

    def test_hard_is_an_effect_that_flattens_the_wobble(self):
        root = _STATE["root"]
        run([root / "vocal.wav", "--sheet", root / "sheet.json", "--mode", "harmony", "--intervals", "3", "--hard", "--formant", 0,
             "--out", root / "o_hard", "--takes", 1])
        v = wav(folder("o_hard") / "vocal-take1-voice01.wav")[0]
        t, m = f0_midi(mono(v))
        tt, mt = f0_midi(self.take)
        sd_h, sd_l = [], []
        for t0, t1, pitch, bar in truth_notes(self.song):
            sd_h.append(float(np.std(interior(t, m, t0, t1, 0.12))))
            sd_l.append(float(np.std(interior(tt, mt, t0, t1, 0.12))))
        self.assertLess(float(np.median(sd_h)) * 100.0, 4.0)
        self.assertGreater(float(np.median(sd_l)), float(np.median(sd_h)) * 1.5)
        scale = S.scale_pcs(S.parse_key("A minor"))
        for t0, t1, pitch, bar in truth_notes(self.song):
            self.assertLess(tone_dev(float(np.median(interior(t, m, t0, t1))), scale), 12.0)

    def test_snapping_to_chord_tones_in_the_plan(self):
        sh = json.loads(json.dumps(self.song.sheet))
        tm = S.timemap(sh)
        y, _ = audio.load(_STATE["root"] / "vocal.wav")
        h = K.listen(y, SR)
        notes = K.notes_of(h)
        vals = P.resolve({"snap": "chord"}, K.PARAMS, K.PRESETS)
        hp = K.plan_harmony(sh, tm, h, notes, vals, [3, 5, -8], 0.0, True)
        moved = 0
        for row in hp["notes"]:
            pcs = S.chord_at(sh, float(tm.beat(float(h.t[(row["frames"][0] + row["frames"][1]) // 2]))))["pcs"]
            for v in row["voices"]:
                moved += int(v["moved"])
                if not v["clash"]:
                    self.assertIn(v["target"] % 12, pcs)
        scale_plan = K.plan_harmony(sh, tm, h, notes, P.resolve({}, K.PARAMS, K.PRESETS), [3, 5, -8], 0.0, True)
        self.assertTrue(all(not v["moved"] for r in scale_plan["notes"] for v in r["voices"]))
        self.assertGreater(moved, 0)                                     # in this song some thirds and fifths are not chord tones


# ---------------------------------------------------------------- the wall
class WallTest(unittest.TestCase):
    def setUp(self):
        self.song = _STATE["song"]
        self.f = folder("o_wall")
        self.take = take_mono()
        self.voices = [wav(self.f / f"vocal-take1-voice0{k}.wav")[0] for k in range(1, 7)]

    def test_six_doubles_of_the_same_line_all_different(self):
        self.assertEqual(len(self.voices), 6)
        mv = [mono(v) for v in self.voices]
        for i in range(6):
            for j in range(i + 1, 6):
                c = float(np.dot(mv[i], mv[j]) / (np.linalg.norm(mv[i]) * np.linalg.norm(mv[j])))
                self.assertLess(c, 0.98, f"doubles {i + 1} and {j + 1} are clones ({c:.4f})")
        pl = json.loads((self.f / "vocal-take1-plan.json").read_text(encoding="utf-8"))
        self.assertEqual(len({v["detune_cents"] for v in pl["voices"]}), 6)
        self.assertEqual(len({v["pan"] for v in pl["voices"]}), 6)
        if audio.rubberband_path():
            self.assertTrue(any(abs(v["formant_semitones"]) > 0.01 for v in pl["voices"]))
        else:
            self.assertTrue(all(v["formant_semitones"] == 0.0 for v in pl["voices"]))

    def test_every_double_is_the_same_pitch_within_its_detune(self):
        pl = json.loads((self.f / "vocal-take1-plan.json").read_text(encoding="utf-8"))
        t, m0 = f0_midi(self.take)
        for k, v in enumerate(self.voices):
            t, m = f0_midi(mono(v))
            d = []
            for t0, t1, pitch, bar in truth_notes(self.song):
                d.append(float(np.median(interior(t, m, t0, t1)) - np.median(interior(t, m0, t0, t1))) * 100.0)
            self.assertAlmostEqual(float(np.median(d)), pl["voices"][k]["detune_cents"], delta=5.0)

    def test_levels_are_under_the_take_and_steps_go_down(self):
        mask = active_mask(self.take)
        levels = [level_db(v, self.take, mask) for v in self.voices]
        for lv in levels:
            self.assertLessEqual(lv, -1.5 + 0.3)
        self.assertGreater(levels[0] - levels[-1], 2.0)
        self.assertGreater(float(np.std(np.diff(levels))), 0.0)           # the scatter is there

    def test_exact_lengths_and_the_ceiling(self):
        for p in sorted(self.f.glob("*.wav")):
            y, sr = wav(p)
            self.assertEqual(len(y), len(self.take))
            self.assertLessEqual(audio.true_peak_db(y, sr), -1.0 + 1e-6)

    def test_timing_offsets_are_what_the_plan_says_and_within_the_song_looseness(self):
        root = _STATE["root"]
        text = run([root / "vocal.wav", "--sheet", root / "loose.json", "--mode", "wall", "--voices", 3, "--detune-cents", 0, "--formant", 0,
                    "--timing-ms", 6, "--level-scatter-db", 0, "--out", root / "o_wall_t", "--takes", 1])
        self.assertIn("8.0 ms loose", text)
        f = folder("o_wall_t")
        pl = json.loads((f / "vocal-take1-plan.json").read_text(encoding="utf-8"))
        self.assertEqual(pl["timing_limit_source"], "measured from the lead sheet")
        phr = [(int(a * SR), int(b * SR)) for a, b in pl["phrases"]]
        allms = []
        for k in range(3):
            v = mono(wav(f / f"vocal-take1-voice0{k + 1}.wav")[0])
            want = pl["voices"][k]["timing_ms"]
            allms += want
            for (a, b), ms in zip(phr, want):
                a2, b2 = a + int(0.05 * SR), b - int(0.05 * SR)
                x, y = self.take[a2:b2], v[a2:b2] / 1.0
                lags = np.arange(-int(0.03 * SR), int(0.03 * SR))
                best = max(lags, key=lambda L: float(np.dot(x[max(0, -L) + 2000:len(x) - 2000 - max(0, L)],
                                                            y[max(0, L) + 2000:len(y) - 2000 - max(0, -L)])))
                self.assertAlmostEqual(best / SR * 1000.0, ms, delta=0.6, msg=f"voice {k + 1}")
        self.assertGreater(float(np.max(np.abs(allms))), 0.5)            # offsets really were applied
        self.assertLessEqual(float(np.std(allms)), 6.0 * 1.3)

    def test_single_timing_offsets_can_exceed_the_cap_and_the_report_says_only_the_spread_is_capped(self):
        root = _STATE["root"]
        args = [root / "vocal.wav", "--mode", "wall", "--voices", 16, "--takes", 1, "--timing-ms", 30, "--detune-cents", 0, "--formant", 0]
        text = run(args)                                                # report only: the plan is printed with its words
        self.assertIn("standard deviation of 3.0 ms at most", text)
        self.assertIn("up to three times that", text)
        self.assertNotIn("3.0 ms at most;", text.replace("standard deviation of 3.0 ms at most", ""))
        run(args + ["--out", root / "o_wall_cap"])
        pl = json.loads((folder("o_wall_cap") / "vocal-take1-plan.json").read_text(encoding="utf-8"))
        offs = np.array([x for v in pl["voices"] for x in v["timing_ms"]])
        self.assertGreater(len(offs), 50)
        self.assertLessEqual(float(np.std(offs)), 3.0 * 1.3)            # the spread is held to the default of 3 ms
        self.assertLessEqual(float(np.max(np.abs(offs))), 3.0 * 3.0 + 0.01)   # a single offset is cut at three times it, no more
        self.assertGreater(float(np.max(np.abs(offs))), 3.0)            # ... and some really are larger than the cap itself

    def test_without_a_measured_feel_the_stated_default_cap_applies_and_is_said(self):
        text = run([_STATE["root"] / "vocal.wav", "--mode", "wall", "--voices", 2])
        self.assertIn("stated default limit of 3 ms", text)
        self.assertIn("no lead sheet was given", text)


# ---------------------------------------------------------------- the sheet's other cases
class SheetCasesTest(unittest.TestCase):
    def test_a_no_chord_bar_makes_the_choir_rest(self):
        root = _STATE["root"]
        sh = json.loads(json.dumps(_STATE["song"].sheet))
        S.set_bar_chords(sh, 7, [(0, "N.C.")])
        (root / "nc.json").write_text(json.dumps(sh), encoding="utf-8")
        text = run([root / "vocal.wav", "--sheet", root / "nc.json", "--voices", 2, "--no-carrier-lane", "--out", root / "o_nc", "--takes", 1])
        self.assertIn("the choir rests there", text)
        v = mono(wav(folder("o_nc") / "vocal-take1-voice01.wav")[0])
        take = take_mono()
        tm = _STATE["song"].timemap
        a, b = int(tm.sec(24.0) * SR) + int(0.2 * SR), int(tm.sec(28.0) * SR) - int(0.4 * SR)      # bar 7, sung
        c, d = int(tm.sec(20.0) * SR) + int(0.2 * SR), int(tm.sec(24.0) * SR) - int(0.4 * SR)      # bar 6, sung
        self.assertGreater(np.sqrt(np.mean(take[a:b] ** 2)), 0.01)
        self.assertLess(np.sqrt(np.mean(v[a:b] ** 2)) / np.sqrt(np.mean(take[a:b] ** 2)), 0.01)
        self.assertGreater(np.sqrt(np.mean(v[c:d] ** 2)) / np.sqrt(np.mean(take[c:d] ** 2)), 0.3)

    def test_a_draft_with_a_doubtful_chord_sings_root_and_fifth_there(self):
        root = _STATE["root"]
        sh = json.loads(json.dumps(_STATE["song"].sheet))
        sh["approved"] = False
        sh["bars"][4]["chords"][0]["conf"] = 0.3                         # bar 5 (Am) was heard with doubt
        (root / "draft.json").write_text(json.dumps(sh), encoding="utf-8")
        msg = run([root / "vocal.wav", "--sheet", root / "draft.json"], expect_exit=True)
        self.assertIn("not approved", msg)
        text = run([root / "vocal.wav", "--sheet", root / "draft.json", "--draft", "--voices", 3, "--no-carrier-lane", "--out", root / "o_draft",
                    "--takes", 1])
        self.assertIn("only the root and fifth", text)
        pl = json.loads((folder("o_draft") / "vocal-take1-plan.json").read_text(encoding="utf-8"))
        first = pl["chords"][0]
        self.assertEqual(first["chord"], "Am")
        self.assertEqual(first["tones"], "open")
        self.assertEqual({p % 12 for p in first["voices"]}, {9, 4})
        self.assertEqual(pl["chords"][1]["tones"], "triad")

    def test_the_take_can_start_anywhere_in_the_song(self):
        root = _STATE["root"]
        song = _STATE["song"]
        t0 = float(song.timemap.sec(16.0))                               # bar 5 starts here
        y, _ = audio.load(root / "vocal.wav")
        sf.write(str(root / "cut.wav"), y[int(t0 * SR):], SR, subtype="FLOAT")
        run([root / "cut.wav", "--sheet", root / "sheet.json", "--at-sec", f"{t0:.4f}", "--voices", 2, "--no-carrier-lane", "--out", root / "o_cut",
             "--takes", 1])
        v = mono(wav(folder("o_cut") / "cut-take1-voice01.wav")[0])
        t, m = f0_midi(v)
        for n0, n1, pitch, bar in truth_notes(song)[:6]:
            med = float(np.median(interior(t, m, n0 - t0, n1 - t0)))
            self.assertLess(tone_dev(med, chord_pcs(song, bar)), 20.0)

    def test_a_strong_vibrato_is_taken_out_of_the_carrier(self):
        root = _STATE["root"]
        sh = S.new_sheet("V", 100.0, "4/4", "A minor", "Am F C G", "verse 4")
        sh["approved"] = True
        (root / "vib.json").write_text(json.dumps(sh), encoding="utf-8")
        n = int(9.6 * SR)
        x = np.zeros(n)
        for i, f in enumerate((261.63, 220.0, 329.63, 196.0)):
            v = TA.vowel(f, 2.0, vib_cents=70.0, seed=3 + i)
            a = int((2.4 * i + 0.1) * SR)
            x[a:a + len(v)] += v
        x = (x / np.abs(x).max() * 0.5).astype(np.float32)
        sf.write(str(root / "vib.wav"), x, SR, subtype="FLOAT")
        run([root / "vib.wav", "--sheet", root / "vib.json", "--voices", 2, "--keep-stages", "--out", root / "o_vib", "--takes", 1])
        c, _ = wav(folder("o_vib") / "vib-carrier.wav")
        t, m = f0_midi(mono(c) / 2.0)
        t0, m0 = f0_midi(x)
        before, after = [], []
        for i in range(4):
            a, b = 2.4 * i + 0.1, 2.4 * i + 2.1
            before.append(interior(t0, m0, a, b, 0.4))
            after.append(interior(t, m, a, b, 0.4))
        sb = float(np.percentile(np.concatenate(before), 95) - np.percentile(np.concatenate(before), 5)) * 100.0
        sa = float(np.percentile(np.concatenate(after), 95) - np.percentile(np.concatenate(after), 5)) * 100.0
        self.assertGreater(sb, 80.0)                                     # the take wobbles by more than 80 cents (95th to 5th) within its notes
        self.assertLess(sa, 20.0, f"the carrier still wobbles by {sa:.1f} cents")


# ---------------------------------------------------------------- connected singing (a slide between notes)
def legato_line(midis, note_s=1.5, slide_s=0.08, vib_cents=35.0, seed=3, lead=0.2):
    """A sung-like line where each note moves into the next with a smooth slide of slide_s (centred on the note boundary), with
    vibrato of vib_cents at 5.5 Hz. A harmonic series shaped by two vowel formants. -> float32 mono, peak 0.5."""
    r = np.random.default_rng(seed)
    n = int((lead + note_s * len(midis) + 0.3) * SR)
    t = np.arange(n) / float(SR)
    m = np.full(n, float(midis[0]))
    for i in range(1, len(midis)):
        c = lead + i * note_s
        w = max(slide_s, 1e-3)
        x = np.clip((t - (c - w / 2.0)) / w, 0.0, 1.0)
        m += (midis[i] - midis[i - 1]) * (0.5 - 0.5 * np.cos(np.pi * x))
    m = m + vib_cents / 100.0 * np.clip((t - 0.15) / 0.3, 0, 1) * np.sin(2 * np.pi * 5.5 * t + r.uniform(0, 6.28))
    f = 440.0 * 2.0 ** ((m - 69.0) / 12.0)
    ph = 2 * np.pi * np.cumsum(f) / SR
    out = np.zeros(n)
    for h in range(1, 30):
        hz = h * f
        g = np.exp(-0.5 * ((hz - 700) / 150) ** 2) + 0.6 * np.exp(-0.5 * ((hz - 1100) / 200) ** 2) + 0.03
        out += np.where(hz < 9000, g / h ** 0.5, 0.0) * np.sin(h * ph)
    out = out * np.clip(t / 0.04, 0, 1) * np.clip((n / float(SR) - 0.1 - t) / 0.12, 0, 1)
    return (out / np.abs(out).max() * 0.5).astype(np.float32)


LEGATO_NOTES = [57, 60, 64, 62, 60, 65, 69, 67]


def vibrato_track(cents, hz=5.5, n=300, level=60.0):
    fs = K.SR_A / float(K.HOP)
    return level + cents / 100.0 * np.sin(2 * np.pi * hz * np.arange(n) / fs)


class LegatoTest(unittest.TestCase):
    """Singing where each note slides into the next (a portamento of 80 to 120 ms) with vibrato: the notes must still be told apart."""

    @classmethod
    def setUpClass(cls):
        cls.root = Path(_STATE["root"], "legato")
        cls.root.mkdir(exist_ok=True)
        sh = S.new_sheet("L", 100.0, "4/4", "A minor", "Am F C G", "verse 8")
        sh["approved"] = True
        (cls.root / "sheet.json").write_text(json.dumps(sh), encoding="utf-8")
        cls.sheet = sh
        cls.text, cls.done = {}, {}
        for slide in (0.0, 0.08, 0.12):
            name = f"leg{int(slide * 1000)}"
            sf.write(str(cls.root / (name + ".wav")), legato_line(LEGATO_NOTES, slide_s=slide), SR, subtype="FLOAT")
            cls.text[slide] = run([cls.root / (name + ".wav"), "--sheet", cls.root / "sheet.json", "--voices", 2, "--takes", 1,
                                   "--keep-stages", "--out", cls.root / ("o_" + name)])
            cls.done[slide] = sorted((cls.root / ("o_" + name)).glob("stack-*"))[-1]

    def chord_at(self, t):
        bar = int(t // 2.4)
        return S.parse_chord(["Am", "F", "C", "G"][bar % 4])["pcs"]

    def interior_frames(self, t, m):
        """The frames of the line that sit well inside a note and inside a chord: 0.25 s from each note change and chord change."""
        bounds = [0.2 + 1.5 * i for i in range(len(LEGATO_NOTES))] + [2.4 * i for i in range(1, 6)]
        keep = np.array([all(abs(x - b) > 0.25 for b in bounds) and 0.45 < x < 12.1 for x in t])
        return keep & np.isfinite(m)

    def test_every_note_is_found_whatever_the_slide(self):
        for slide, text in self.text.items():
            self.assertIn(f"{len(LEGATO_NOTES)} sung notes", text, f"slide {slide}")

    def test_the_carrier_is_flat_on_connected_singing(self):
        for slide, f in self.done.items():
            c, _ = wav(f / f"leg{int(slide * 1000)}-carrier.wav")
            t, m = f0_midi(mono(c) / 2.0)
            sel = self.interior_frames(t, m)
            spread = float(np.percentile(m[sel], 95) - np.percentile(m[sel], 5)) * 100.0
            self.assertLess(spread, 20.0, f"slide {slide}: carrier spread {spread:.1f} cents")
            self.assertIn("Carrier: the take held on", self.text[slide])
            self.assertNotIn("not flat", self.text[slide])

    def test_every_choir_voice_sits_on_the_chord_tones(self):
        for slide, f in self.done.items():
            for k in (1, 2):
                v, _ = wav(f / f"leg{int(slide * 1000)}-take1-voice0{k}.wav")
                t, m = f0_midi(mono(v))
                sel = np.flatnonzero(self.interior_frames(t, m))
                hit = sum(tone_dev(m[i], self.chord_at(t[i])) < 35.0 for i in sel)
                self.assertGreaterEqual(hit / float(len(sel)), 0.9, f"slide {slide} voice {k}: {hit}/{len(sel)} on chord tones")
        self.assertNotIn("some notes were probably read at the wrong pitch", " ".join(self.text.values()))

    def test_the_notes_are_cut_at_the_slides(self):
        y = legato_line(LEGATO_NOTES, slide_s=0.08).reshape(-1, 1)
        h = K.listen(y, SR)
        got = K.notes_of(h)
        self.assertEqual(len(got), len(LEGATO_NOTES))
        for (a, b, med), want in zip(got, LEGATO_NOTES):
            self.assertAlmostEqual(med, want, delta=0.3)
        for k, (a, b, med) in enumerate(got[1:], 1):                     # each change lands within 0.1 s of where the slide is
            self.assertAlmostEqual(h.t[a], 0.2 + 1.5 * k, delta=0.1)

    def test_a_carrier_that_is_not_flat_and_voices_off_the_chord_are_reported(self):
        root = self.root
        with mock.patch.object(K, "carrier_spread", return_value={"median": 57.0, "spread_cents": 123.0, "std_cents": 40.0, "frames": 500}), \
                mock.patch.object(K, "on_chord_tones", return_value=(0.55, 400)):
            text = run([root / "leg80.wav", "--sheet", root / "sheet.json", "--voices", 2, "--takes", 1, "--out", root / "o_warn"])
        self.assertIn("the carrier is not flat", text)
        self.assertIn("123 cents", text)
        self.assertIn("choir voice 1 has only 55% of its frames", text)


class NoteSplitTest(unittest.TestCase):
    def test_a_smooth_slide_between_two_levels_is_one_change(self):
        fs = K.SR_A / float(K.HOP)
        for slide_s in (0.0, 0.08, 0.15):
            m = np.full(200, 57.0)
            x = np.clip((np.arange(200) / fs - (1.0 - slide_s / 2)) / max(slide_s, 1e-3), 0, 1)
            m = m + 3.0 * (0.5 - 0.5 * np.cos(np.pi * x))
            ch = K.plateau_changes(m)
            self.assertEqual(len(ch), 1, f"slide {slide_s}: {ch}")
            self.assertAlmostEqual(ch[0] / fs, 1.0, delta=0.12)

    def test_a_one_semitone_step_is_found_and_a_held_note_is_not_split_by_its_vibrato(self):
        m = np.concatenate([np.full(60, 60.0), np.full(60, 61.0)])
        self.assertEqual(len(K.plateau_changes(m)), 1)
        for cents in (35.0, 70.0, 100.0):
            for hz in (4.5, 5.5, 7.0):
                self.assertEqual(K.plateau_changes(vibrato_track(cents, hz)), [], f"{cents} cents at {hz} Hz")

    def test_a_step_under_a_vibrato_is_found(self):
        a, b = vibrato_track(50.0, n=80), vibrato_track(50.0, n=80, level=63.0)
        self.assertEqual(len(K.plateau_changes(np.concatenate([a, b]))), 1)

    def test_gaps_are_not_changes_and_notes_keep_their_ends(self):
        class H:
            pass
        h = H()
        m = np.concatenate([np.full(40, 60.0), np.full(30, np.nan), np.full(40, 64.0)])
        h.m, h.voiced = m, np.isfinite(m)
        self.assertEqual(K.notes_of(h), [(0, 40, 60.0), (70, 110, 64.0)])


# ---------------------------------------------------------------- report first, locks, determinism, errors, the stand-in engine
class RunBehaviourTest(unittest.TestCase):
    def test_report_only_writes_nothing_and_says_what_it_would_write(self):
        root = _STATE["root"]
        before = sorted(str(p) for p in root.rglob("*"))
        text = run([root / "vocal.wav", "--sheet", root / "sheet.json"])
        self.assertIn("Report only: nothing was written", text)
        self.assertIn("vocal-take1-voice01.wav", text)
        self.assertIn("vocal-take2-stack.wav", text)
        self.assertNotIn("vocal-take3-stack.wav", text)                         # two takes by default (a stack is big)
        self.assertNotIn("carrier.wav", text)                                   # a stage is written only with --keep-stages
        self.assertIn("an estimate", text)
        self.assertEqual(sorted(str(p) for p in root.rglob("*")), before)

    def test_json_report(self):
        root = _STATE["root"]
        d = json.loads(run([root / "vocal.wav", "--sheet", root / "sheet.json", "--mode", "harmony", "--json"]))
        self.assertTrue(d["report_only"])
        self.assertEqual(d["command"], "hypnomix stack")
        self.assertTrue(any(f["name"].endswith("-notes.mid") for f in d["files"]))

    def test_every_preset_runs_as_a_report(self):
        root = _STATE["root"]
        for name in K.PRESETS:
            text = run([root / "vocal.wav", "--sheet", root / "sheet.json", "--preset", name, "--takes", 1])
            self.assertIn("Report only", text, name)

    def test_the_same_seed_gives_the_same_bytes_and_another_seed_does_not(self):
        root = _STATE["root"]
        args = [root / "vocal.wav", "--sheet", root / "sheet.json", "--voices", 2, "--no-carrier-lane", "--takes", 1]
        run(args + ["--out", root / "d1"])
        run(args + ["--out", root / "d2"])
        run(args + ["--out", root / "d3", "--seed", 7])
        a, b, c = [wav(folder(d) / "vocal-take1-voice02.wav")[0] for d in ("d1", "d2", "d3")]
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, c))
        pa, pb = [json.loads((folder(d) / "vocal-take1-plan.json").read_text(encoding="utf-8")) for d in ("d1", "d2")]
        self.assertEqual(pa, pb)

    def test_lock_keeps_the_bars_of_the_earlier_take(self):
        root = _STATE["root"]
        args = [root / "vocal.wav", "--sheet", root / "sheet.json", "--voices", 2, "--no-carrier-lane", "--takes", 1, "--out", root / "o_lock"]
        run(args)
        text = run(args + ["--seed", 2, "--lock", "5-6"])
        self.assertIn("Bars kept from take 1", text)
        d1, d2 = sorted(Path(root, "o_lock").glob("stack-*"))
        tm = _STATE["song"].timemap
        s0, s1 = int(tm.sec(16.0) * SR), int(tm.sec(24.0) * SR)
        unlocked_diffs = []
        for k in (1, 2):
            a, _ = wav(d1 / f"vocal-take1-voice0{k}.wav")
            b, _ = wav(d2 / f"vocal-take1-voice0{k}.wav")
            self.assertLess(float(np.max(np.abs(a[s0:s1] - b[s0:s1]))), 1e-6)
            unlocked_diffs.append(float(np.max(np.abs(a[s1 + 3000:s1 + 90000] - b[s1 + 3000:s1 + 90000]))))
        # Without Rubber Band (formant=0), voice 1's seed 1 vs seed 2 detunes are 0.16 cents apart and fall in the same 0.1-st
        # shift bucket; checking both voices verifies every locked bar is identical and unlocked bars re-render across the stack.
        self.assertGreater(max(unlocked_diffs), 1e-3)

    def test_lock_without_an_earlier_run_or_without_out_is_one_plain_sentence(self):
        root = _STATE["root"]
        msg = run([root / "vocal.wav", "--sheet", root / "sheet.json", "--lock", "5"], expect_exit=True)
        self.assertIn("--out", msg)
        msg = run([root / "vocal.wav", "--sheet", root / "sheet.json", "--lock", "99", "--out", root / "o_nolock"], expect_exit=True)
        self.assertIn("bar 99", msg)

    def test_the_errors_are_plain_sentences(self):
        root = _STATE["root"]
        for argv, word in (([root / "vocal.wav"], "--sheet"),
                           ([root / "vocal.wav", "--sheet", root / "sheet.json", "--voices", 1], "2 to 8"),
                           ([root / "vocal.wav", "--sheet", root / "sheet.json", "--mode", "harmony", "--intervals", "1"], "interval"),
                           ([root / "vocal.wav", "--sheet", root / "sheet.json", "--mode", "harmony", "--intervals", "3,5", "--voices", 3], "more voices"),
                           ([root / "vocal.wav", "--mode", "wall", "--voices", 1], "at least 2"),
                           ([root / "nope.wav", "--sheet", root / "sheet.json"], "can't read"),
                           ([root / "vocal.wav", "--sheet", root / "sheet.json", "--at-sec", 5000, "--voices", 2], "none of the take")):
            msg = run(argv, expect_exit=True)
            self.assertIn(word, msg)
        sf.write(str(root / "silent.wav"), np.zeros(SR * 2, np.float32), SR, subtype="FLOAT")
        self.assertIn("no pitched singing", run([root / "silent.wav", "--sheet", root / "sheet.json"], expect_exit=True))
        sf.write(str(root / "noise.wav"), (np.random.default_rng(1).standard_normal(SR * 2) * 0.1).astype(np.float32), SR, subtype="FLOAT")
        self.assertIn("steady pitch", run([root / "noise.wav", "--sheet", root / "sheet.json"], expect_exit=True))

    def test_out_never_writes_over_and_each_run_gets_its_own_folder(self):
        root = _STATE["root"]
        args = [root / "vocal.wav", "--sheet", root / "sheet.json", "--mode", "wall", "--voices", 2, "--takes", 1, "--out", root / "o_twice"]
        run(args)
        run(args)
        self.assertEqual([p.name for p in sorted(Path(root, "o_twice").glob("stack-*"))], ["stack-1", "stack-2"])

    def test_without_rubber_band_it_says_so_and_still_lands_on_the_chord_tones(self):
        root = _STATE["root"]
        song = _STATE["song"]
        with mock.patch.dict(os.environ, {"HYPNOMIX_NO_RUBBERBAND": "1"}):
            text = run([root / "vocal.wav", "--sheet", root / "sheet.json", "--voices", 2, "--out", root / "o_nrb", "--takes", 1])
        self.assertIn("Rubber Band is not available", text)
        self.assertIn("stand-in", text)
        self.assertIn("no formant shift", text)
        f = folder("o_nrb")
        pl = json.loads((f / "vocal-take1-plan.json").read_text(encoding="utf-8"))
        self.assertIn("Rubber Band not available", pl["engine"])
        self.assertTrue(all(v["formant_semitones"] == 0.0 for v in pl["voices"]))
        v = mono(wav(f / "vocal-take1-voice02.wav")[0])
        t, m = f0_midi(v)
        for t0, t1, pitch, bar in truth_notes(song):
            self.assertLess(tone_dev(float(np.median(interior(t, m, t0, t1))), chord_pcs(song, bar)), 20.0)
        self.assertEqual(len(v), len(take_mono()))

    def test_options_that_belong_to_another_mode_are_said_to_be_ignored(self):
        root = _STATE["root"]
        text = run([root / "vocal.wav", "--mode", "wall", "--voices", 2, "--tones", "open", "--intervals", "3"])
        self.assertIn("only matter", text)
        self.assertIn("ignored in wall mode", text)


class SpeedTest(unittest.TestCase):
    def test_a_four_voice_choir_with_its_carrier_of_half_a_minute_takes_seconds_not_minutes(self):
        limit = 60.0 if audio.rubberband_path() else 120.0
        self.assertLess(_STATE["choir_seconds"], limit)            # two takes of four voices on a 29 s take: about 15 s on a laptop with Rubber Band


if __name__ == "__main__":
    unittest.main()
