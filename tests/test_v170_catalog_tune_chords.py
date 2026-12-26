"""v1.7.0 Stream C: first-party plug-in cards, the store's first-party list, the Linux MPE test fix, the Tune & Align
backend and the Chord Track backend. Audio is synthetic and short (a few seconds), written to a temporary folder."""
import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

# never write the pitch cache from these tests; set while this module runs only (an import-time setting leaked into
# every other test the runner loaded in the same process and turned their caches off)
_NO_CACHE_BEFORE = None


def setUpModule():
    global _NO_CACHE_BEFORE
    _NO_CACHE_BEFORE = os.environ.get("HYPNOMIX_NO_CACHE")
    os.environ["HYPNOMIX_NO_CACHE"] = "1"


def tearDownModule():
    if _NO_CACHE_BEFORE is None:
        os.environ.pop("HYPNOMIX_NO_CACHE", None)
    else:
        os.environ["HYPNOMIX_NO_CACHE"] = _NO_CACHE_BEFORE

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from hypnomix.app import daw_chord_track as CT            # noqa: E402
from hypnomix.app import daw_plugins as P                 # noqa: E402
from hypnomix.app import daw_tune_align as TA             # noqa: E402
from hypnomix.store import catalogue as C                 # noqa: E402

SR = 44100
SUITE = ("hypnoboard", "hypnoharmony", "hypnobass", "hypnochannel", "hypnomaster", "hypnovocal", "hypnobalance",
         "hypnojam", "the-hypnotizer")


def sung(midi, dur, amp=0.3, vib=30.0, rate=5.5):
    """A voice-like note: 11 harmonics, vibrato `vib` cents peak at `rate` Hz, soft attack and release."""
    t = np.arange(int(dur * SR)) / SR
    f = 440 * 2 ** ((midi - 69) / 12) * 2 ** ((vib / 1200) * np.sin(2 * np.pi * rate * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    y = sum((1 / k) * np.sin(k * ph) * (1 if k < 6 else 0.5) for k in range(1, 12))
    env = np.minimum(1, np.minimum(t / 0.03, (dur - t) / 0.05))
    return amp * y / 3 * env


def gap(s=0.15):
    return np.zeros(int(s * SR))


def hiss(s=0.12, amp=0.05):
    rng = np.random.default_rng(1)
    n = int(s * SR)
    return amp * np.diff(rng.standard_normal(n + 1)) * np.hanning(n)    # bright noise: a sibilant


# ---------------------------------------------------------------- 1. native plug-in cards
class NativeCards(unittest.TestCase):
    def test_hypnoboard_and_hypnoharmony_have_rich_cards(self):
        for name, terms in (("HypnoBoard", ("68 blocks", "0.0 ms", ".nam", ".wav", "205")),
                            ("HypnoHarmony", ("harmonizer", "chords", "vocoder", "formant"))):
            meta = P.NATIVE_PLUGINS[name]
            self.assertIn(meta["category"], P.NATIVE_CATEGORIES)
            self.assertTrue(1 <= len(meta["what"].split()) <= 3, meta["what"])
            self.assertGreaterEqual(len(meta["tags"]), 8)
            self.assertTrue(all(t == t.lower() for t in meta["tags"]))
            for term in terms:
                self.assertIn(term.lower(), meta["description"].lower(), (name, term))
            self.assertTrue(meta["beginner"].strip())
        self.assertEqual(P.NATIVE_PLUGINS["HypnoBoard"]["presets"], 205)
        self.assertEqual(P.NATIVE_PLUGINS["HypnoBoard"]["latency_ms"], 0.0)

    def test_describe_finds_them_in_every_format_and_by_alias(self):
        for name in ("HypnoBoard", "HypnoHarmony", "HypnoBoard (VST3)", "hypnomix harmonizer", "HYPNO BOARD"):
            for fmt in ("CLAP", "VST3", "AU"):
                what, src = P.describe({"name": name, "typeLabel": fmt, "category": "Plugin"})
                self.assertEqual(src, "native", (name, fmt))
        info = P.native_info("HypnoBoard")
        self.assertEqual((info["blocks"], info["presets"]), (68, 205))
        self.assertEqual(set(P.native_catalogue()) >= {"HypnoBoard", "HypnoHarmony"}, True)
        json.dumps(P.native_catalogue())

    def test_the_catalogue_marks_them_native(self):
        plugins = [{"pluginId": "clap:hb", "uniqueId": "hb", "typeLabel": "CLAP", "name": "HypnoBoard", "category": "Plugin"},
                   {"pluginId": "vst3:hh", "uniqueId": "hh", "typeLabel": "VST3", "name": "HypnoHarmony", "category": "Plugin"}]
        cat = P.catalogue(plugins, dirs=[])
        for p in plugins:
            self.assertEqual(cat["what"][p["pluginId"]]["from"], "native")


# ---------------------------------------------------------------- 2. the store's first-party list
class FirstPartyStore(unittest.TestCase):
    def setUp(self):
        self.data = C.load()

    def test_the_suite_is_listed_valid_and_apart_from_the_downloads(self):
        fp = C.first_party()
        self.assertEqual([it["id"] for it in fp], list(SUITE))
        self.assertEqual(C.validate(self.data), [])
        self.assertEqual(len(self.data["items"]), 108)                       # the downloadable list is unchanged
        self.assertFalse({it["id"] for it in fp} & {it["id"] for it in self.data["items"]})
        names = {it["name"] for it in fp}
        self.assertTrue({"HypnoBoard", "HypnoHarmony", "The Hypnotizer"} <= names)
        for it in fp:
            self.assertEqual((it["vendor"], it["licence"], it["open_source"]), ("HypnoMix", "MIT", True))
            self.assertEqual((it["source"]["type"], it["method"]), ("page", "page"))
            self.assertNotIn("sha256", it["source"])                         # nothing invented to check against
            self.assertNotIn("url", it["source"])
            self.assertTrue(it["homepage"].startswith("https://hypnomix.bradfieldenterprises.org/"))
            self.assertTrue({"CLAP", "VST3", "AU"} <= set(it["formats"]))
            self.assertIn(C.plugin_type_of(it), C.PLUGIN_TYPES)
            self.assertGreater(C.size_bytes(it), 0)
            self.assertEqual(C.verification(it), "none")
            self.assertIn("installed with", it["note"])
            self.assertEqual(it["daws"], ["Ableton Live", "REAPER", "HypnoDAW"])
            self.assertIsNotNone(P.native_info(it["name"]), it["name"])      # and Studio has its card
            self.assertNotIn("mpe", it)                                      # the store's MPE list is the documented third-party one

    def test_names_follow_the_stores_rules(self):
        from tests.test_repo_rules import names_in
        for it in C.first_party():
            text = " ".join(str(it.get(k, "")) for k in ("name", "vendor", "about", "note"))
            self.assertEqual(names_in(text), set(), it["id"])

    def test_mistakes_in_the_first_party_list_are_caught(self):
        for mut, want in (
                (lambda fp: fp[0].update(vendor="Someone"), "vendor must be HypnoMix"),
                (lambda fp: fp[0].update(licence="GPL-3.0"), "licence must be MIT"),
                (lambda fp: fp[0].update(source={"type": "url", "url": "https://x.org/a.zip", "version": "1"},
                                         method="bundles"), "source type and method must be page"),
                (lambda fp: fp[0].pop("plugin_type"), "needs a plugin_type"),
                (lambda fp: fp[0].update(formats=["CLAP"]), "must include CLAP, VST3 and AU"),
                (lambda fp: fp[0].update(id="surge-xt"), "id also used in items"),
                (lambda fp: fp.append(dict(fp[1])), "duplicate id"),
                (lambda fp: fp[0].pop("about"), "missing about")):
            bad = copy.deepcopy(self.data)
            mut(bad["first_party"])
            errs = C.validate(bad)
            self.assertTrue(any(want in e for e in errs), (want, errs))
        bad = copy.deepcopy(self.data)
        bad["first_party"] = {"no": "list"}
        self.assertIn("first_party must be a list", C.validate(bad))


# ---------------------------------------------------------------- 3. the Linux MPE test
class MpeFileChoice(unittest.TestCase):
    def test_the_test_names_the_exact_file_not_the_first_glob_match(self):
        """`Pads*.mid` matches two files (the MPE track and the plain 'Pads (simple)' one); glob order is directory
        order (APFS listed the MPE one first, ext4 on Linux need not). The test must name the file."""
        import test_als2ardour as TAA
        import test_live_mpe as L
        import mpe_testset as T
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            TAA._convert(TAA.make_set(Path(td), extra=L.track()), out)
            mids = sorted(p.name for p in (out / "interchange").glob("*/midifiles/Pads*.mid"))
            self.assertEqual(len(mids), 2, mids)
            exact = next((out / "interchange").glob("*/midifiles/Pads (Live clip 1).mid"))
            s = {d["key"]: d for d in L.state(T.events_of(exact), 1.75)}
            self.assertEqual((s[64]["bend"], s[60]["pressure"], s[67]["slide"]), (6144, 100, 127))
            plain = next((out / "interchange").glob("*/midifiles/Pads (simple)*.mid"))
            s2 = {d["key"]: d for d in L.state(T.events_of(plain), 1.75)}
            self.assertNotEqual([d.get("bend") for d in s2.values()][:1], [6144])
        src = (ROOT / "tests" / "test_live_mpe.py").read_text(encoding="utf-8")
        self.assertNotIn('glob("*/midifiles/Pads*.mid")', src)


# ---------------------------------------------------------------- 4. Tune & Align
class TuneAlign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = Path(tempfile.mkdtemp(prefix="hx-tunealign-"))
        # C4 +35 c (fix) | sibilant | D4 in tune | E4 +30 c (fix) | F4 quiet (level) | G4 +10 c | A4 in tune
        seq = [(60.35, 0.3), None, (62.0, 0.3), (64.3, 0.3), (65.0, 0.08), (67.1, 0.3), (69.0, 0.3)]
        parts = []
        for s in seq:
            parts += [hiss()] if s is None else [sung(s[0], 0.6, s[1]), gap()]
        cls.wav = cls.td / "vocal.wav"
        sf.write(str(cls.wav), np.concatenate(parts), SR, subtype="FLOAT")
        cls.sha = hashlib.sha256(cls.wav.read_bytes()).hexdigest()
        cls.r = TA.analyze_clip_notes(cls.wav, key="C major")
        # a chord under the E4 note that holds F but not E: the move is a decision, not automatic
        e4 = next(n for n in cls.r["notes"] if n["note"] == "E4")
        cls.chords = [{"t0": e4["t0"] - 0.05, "t1": e4["t1"] + 0.05, "name": "F"}]
        cls.rc = TA.analyze_clip_notes(cls.wav, key="C major", chords=cls.chords)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def pitched(self, r=None):
        return [n for n in (r or self.r)["notes"] if not n["is_breath_or_sibilance"]]

    def test_the_data_model_matches_the_editor(self):
        r = self.r
        for k in ("notes", "pitch_curve", "pitch_step", "humanity_budget", "decisions_count", "fine_count", "counts"):
            self.assertIn(k, r)
        self.assertAlmostEqual(r["pitch_step"], 0.02, delta=0.002)
        self.assertTrue(any(v is not None for v in r["pitch_curve"]))
        for n in r["notes"]:
            for k in ("id", "t0", "t1", "cents_off", "suggested_cents", "chord_at_note", "is_breath_or_sibilance",
                      "rms_db", "level_even_db", "action", "decision", "vibrato_depth_cents", "scoop_cents"):
                self.assertIn(k, n)
        json.dumps(r)
        self.assertEqual([n["note"] for n in self.pitched()], ["C4", "D4", "E4", "F4", "G4", "A4"])

    def test_only_notes_far_off_move_partway_and_never_past_the_budget(self):
        by = {n["note"]: n for n in self.pitched()}
        for name, off in (("C4", 35), ("E4", 30)):
            n = by[name]
            self.assertEqual(n["action"], "fix")
            self.assertAlmostEqual(n["cents_off"], off, delta=6)
            self.assertAlmostEqual(n["suggested_cents"], -n["cents_off"] * 0.35, delta=0.2)
        for name in ("D4", "G4", "A4"):
            self.assertEqual((by[name]["action"], by[name]["suggested_cents"]), ("ok", 0.0))
        self.assertTrue(all(abs(n["suggested_cents"]) <= TA.MAX_SHIFT_C for n in self.r["notes"]))
        tight = TA.analyze_clip_notes(self.wav, mode="tight")
        self.assertTrue(all(abs(n["suggested_cents"]) <= TA.MAX_SHIFT_C for n in tight["notes"]))
        with self.assertRaises(ValueError):
            TA.analyze_clip_notes(self.wav, mode="robot")

    def test_vibrato_is_measured(self):
        for n in self.pitched():
            self.assertAlmostEqual(n["vibrato_rate_hz"], 5.5, delta=0.4)
            self.assertAlmostEqual(n["vibrato_depth_cents"], 30, delta=8)

    def test_the_sibilant_is_left_alone(self):
        un = [n for n in self.r["notes"] if n["is_breath_or_sibilance"]]
        self.assertEqual(len(un), 1)
        self.assertEqual((un[0]["action"], un[0]["suggested_cents"], un[0]["unpitched"]), ("alone", 0.0, "sibilance"))
        self.assertAlmostEqual(un[0]["t0"], 0.75, delta=0.06)

    def test_level_is_evened_only_for_the_outlier_and_capped(self):
        by = {n["note"]: n for n in self.pitched()}
        self.assertGreater(by["F4"]["level_even_db"], 2.0)
        self.assertLessEqual(by["F4"]["level_even_db"], TA.LEVEL_MAX_DB)
        moved = [n for n in self.r["notes"] if n["level_even_db"]]
        self.assertEqual([n["note"] for n in moved], ["F4"])
        self.assertLessEqual(len(moved), TA.LEVEL_SHARE_MAX * len(self.r["notes"]))

    def test_the_chord_check_turns_a_clash_into_a_decision(self):
        e4 = next(n for n in self.pitched(self.rc) if n["note"] == "E4")
        self.assertEqual((e4["action"], e4["decision"], e4["suggested_cents"], e4["suggest"], e4["chord_at_note"]),
                         ("ask", True, 0.0, "F4", "F"))
        self.assertEqual(self.rc["decisions_count"], 1)
        self.assertEqual(self.r["decisions_count"], 0)

    def test_a_note_far_between_two_is_flagged(self):
        wav = self.td / "flag.wav"
        sf.write(str(wav), np.concatenate([sung(60.5, 0.6), gap()]), SR)
        r = TA.analyze_clip_notes(wav)
        n = self.pitched(r)[0]
        self.assertEqual((n["action"], n["decision"], n["suggested_cents"]), ("flag", True, 0.0))

    def edits(self):
        return [n for n in self.r["notes"] if n["suggested_cents"] or n["level_even_db"]]

    def check_render(self, engine):
        out = self.td / f"tuned-{engine}.wav"
        rep = TA.apply_note_edits(self.wav, out, self.edits(), engine=engine)
        self.assertEqual(hashlib.sha256(self.wav.read_bytes()).hexdigest(), self.sha)     # original untouched
        self.assertTrue(out.exists())
        self.assertEqual(rep["clicks"], 0)
        self.assertTrue(rep["ok"], rep)
        self.assertGreaterEqual(rep["vibrato_kept_min"], 0.90)
        self.assertEqual(rep["edits_applied"], 3)
        for n in rep["notes"]:
            self.assertAlmostEqual(n["moved_cents"], n["asked_cents"], delta=3.0)
        a, _ = sf.read(str(self.wav))
        b, _ = sf.read(str(out))
        self.assertEqual(len(a), len(b))
        # untouched notes are bit-for-bit the same (only the edited spans and their joins change)
        d4 = next(n for n in self.pitched() if n["note"] == "D4")
        s0, s1 = int((d4["t0"] + 0.05) * SR), int((d4["t1"] - 0.05) * SR)
        self.assertLess(np.abs(a[s0:s1] - b[s0:s1].reshape(a[s0:s1].shape)).max(), 1e-3 if engine == "rubberband" else 1e-9)
        # the quiet note came up by the asked gain
        f4 = next(n for n in self.pitched() if n["note"] == "F4")
        m0, m1 = int((f4["t0"] + 0.15) * SR), int((f4["t1"] - 0.15) * SR)
        gain = 20 * np.log10(np.sqrt(np.mean(b[m0:m1] ** 2)) / np.sqrt(np.mean(a[m0:m1] ** 2)))
        self.assertAlmostEqual(gain, f4["level_even_db"], delta=0.3)
        return rep

    def test_apply_with_the_phase_vocoder(self):
        rep = self.check_render("vocoder")
        self.assertEqual(rep["engine"], "vocoder")

    @unittest.skipUnless(shutil.which("rubberband"), "Rubber Band is not installed")
    def test_apply_with_rubber_band_keeps_formants(self):
        rep = self.check_render("rubberband")
        self.assertEqual((rep["engine"], rep["formants_kept"]), ("rubberband", True))

    def test_apply_refuses_what_breaks_the_rules(self):
        out = self.td / "x.wav"
        with self.assertRaises(ValueError):
            TA.apply_note_edits(self.wav, self.wav, self.edits(), verify=False)                # over the original
        with self.assertRaises(ValueError):
            TA.apply_note_edits(self.wav, out, [{"t0": 0.1, "t1": 0.5, "shift_cents": 40}], verify=False)
        with self.assertRaises(ValueError):
            TA.apply_note_edits(self.wav, out, [{"t0": 0.1, "t1": 0.5, "gain_db": 6}], verify=False)
        with self.assertRaises(ValueError):
            TA.apply_note_edits(self.wav, out, [{"t0": 0.5, "t1": 0.1, "shift_cents": 5}], verify=False)
        self.assertEqual(hashlib.sha256(self.wav.read_bytes()).hexdigest(), self.sha)

    def test_preview_and_routes(self):
        rep = TA.preview(self.wav, [{"t0": 2.4, "t1": 3.0, "gain_db": 2.0}], t0=2.0, t1=3.5, engine="vocoder")
        y, sr = sf.read(rep["out"])
        self.assertAlmostEqual(len(y) / sr, 1.5, delta=0.01)
        self.assertEqual(rep["clicks"], 0)
        shutil.rmtree(Path(rep["out"]).parent, ignore_errors=True)
        routes = TA.get_routes()
        self.assertEqual(set(p for _, p in routes), {"/api/daw/tune-align/analyze", "/api/daw/tune-align/apply",
                                                     "/api/daw/tune-align/preview",
                                                     "/api/daw/tune-align/align"})
        self.assertTrue(all(callable(f) for f in routes.values()))


# ---------------------------------------------------------------- 5. Chord Track
class ChordTheory(unittest.TestCase):
    def test_parse_and_spell(self):
        self.assertEqual(CT.parse_chord("F#m7/C#"), {"root": "F#", "quality": "m7", "bass": "C#"})
        self.assertEqual(CT.parse_chord("Bbmaj7")["quality"], "maj7")
        self.assertIsNone(CT.parse_chord("N.C."))
        for q in ("maj", "min", "7", "maj7", "m7", "sus2", "sus4", "dim", "aug", "add9", "5"):
            label = CT.chord_label("D", q)
            self.assertEqual(CT.parse_chord(label)["quality"], q, label)
        with self.assertRaises(ValueError):
            CT.parse_chord("H7")
        with self.assertRaises(ValueError):
            CT.parse_chord("Cblah")

    def test_notes_and_inversions(self):
        self.assertEqual(CT.chord_notes("C", "maj"), [60, 64, 67])
        self.assertEqual(CT.chord_notes("C", "maj", inversion=1), [64, 67, 72])
        self.assertEqual(CT.chord_notes("C", "maj", inversion=2), [67, 72, 76])
        self.assertEqual(CT.chord_notes("A", "min", bass="E"), [64, 69, 72, 76])
        self.assertEqual(CT.chord_notes("G", "7"), [67, 71, 74, 77])
        self.assertEqual(CT.chord_notes("C", "add9"), [60, 64, 67, 74])
        self.assertEqual(CT.chord_notes("E", "5"), [64, 71])
        self.assertEqual(CT.chord_pcs("B", "dim"), [11, 2, 5])
        self.assertEqual(CT.chord_pcs("C", "aug"), [0, 4, 8])

    def test_voice_leading_moves_less_than_root_position(self):
        chords, _ = CT.starter_progression("pop-ballad", "C major")
        smooth = [n[1:] for _, n in CT.voice_progression(chords, "smooth")]   # upper voices (bass dropped)
        close = [n for _, n in CT.voice_progression(chords, "close")]
        move = lambda vs: sum(CT._movement(a, b) for a, b in zip(vs, vs[1:]))   # noqa: E731
        self.assertLess(move(smooth), move(close))
        self.assertLessEqual(max(CT._movement(a, b) for a, b in zip(smooth, smooth[1:])), 5)   # G -> Am needs 5
        for (c, notes) in CT.voice_progression(chords, "smooth"):
            self.assertEqual({p % 12 for p in notes[1:]}, set(CT.chord_pcs(c["root"], c["quality"])))
            self.assertLess(notes[0], notes[1])                                 # the bass is below

    def test_twelve_genre_starters_in_any_key(self):
        self.assertEqual(len(CT.GENRES), 12)
        self.assertEqual(len(CT.genres()), 12)
        for g in CT.GENRES:
            for key in ("C major", "A minor", "Eb major", "F# minor"):
                chords, info = CT.starter_progression(g, key)
                self.assertEqual(len(chords), 4)
                self.assertEqual([c["start_beat"] for c in chords], [0, 4, 8, 12])
                self.assertEqual(CT.normalize(chords)[0]["label"], chords[0]["label"])
                if g in ("pop-ballad", "country", "lofi-chill", "rnb", "neo-soul"):          # all diatonic
                    scale = set(CT.scale_pcs(key))
                    for c in chords:
                        self.assertTrue(set(CT.chord_pcs(c["root"], c["quality"])) <= scale, (g, key, c["label"]))
        c, info = CT.starter_progression("uplifting-trance", "C major")
        self.assertEqual([x["label"] for x in c], ["Am", "F", "C", "G"])
        self.assertEqual(info["played_in"], "A minor")
        c, _ = CT.starter_progression("pop-ballad", "Eb major")
        self.assertEqual([x["label"] for x in c], ["Eb", "Bb", "Cm", "Ab"])
        g7 = [CT.pitch_class(x["root"]) for x in CT.starter_progression("rnb", "G")[0]]
        c0 = [CT.pitch_class(x["root"]) for x in CT.starter_progression("rnb", "C")[0]]
        self.assertEqual(g7, [(p + 7) % 12 for p in c0])
        with self.assertRaises(ValueError):
            CT.starter_progression("polka", "C")

    def test_the_model_refuses_overlaps_and_keeps_ids(self):
        a = CT.make_chord(0, 4, "C")
        b = CT.make_chord(2, 4, "G")
        with self.assertRaises(ValueError):
            CT.normalize([a, b])
        n = CT.normalize([CT.make_chord(4, 4, "G", id="two"), {"label": "Am7/G", "start_beat": 0, "duration_beats": 4}])
        self.assertEqual([c["label"] for c in n], ["Am7/G", "G"])
        self.assertEqual(n[1]["id"], "two")
        with self.assertRaises(ValueError):
            CT.make_chord(0, 0, "C")
        t = CT.transpose(n, 2)
        self.assertEqual([c["label"] for c in t], ["Bm7/A", "A"])


class ChordTrackAudioMidiAndState(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp(prefix="hx-chords-"))

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def pad(self, notes, dur):
        t = np.arange(int(dur * SR)) / SR
        y = sum(np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * t) for m in notes) / len(notes)
        return 0.3 * y * np.minimum(1, np.minimum(t / 0.01, (dur - t) / 0.01))

    def test_chords_are_read_from_audio_on_the_beat_grid(self):
        bpm = 120.0                         # 2 beats = 1 s per chord
        prog = [("C", "maj"), ("A", "min"), ("F", "maj"), ("G", "7")]
        y = np.concatenate([self.pad(CT.chord_notes(r, q, octave=3) + CT.chord_notes(r, q), 1.0) for r, q in prog])
        wav = self.td / "pads.wav"
        sf.write(str(wav), y, SR)
        got = CT.detect_chords_from_audio(wav, bpm)
        self.assertEqual([c["label"] for c in got], ["C", "Am", "F", "G7"])
        self.assertEqual([c["start_beat"] for c in got], [0, 2, 4, 6])
        self.assertTrue(all(c["confidence"] >= 0.55 for c in got))
        # equal neighbours merge into one longer chord; silence is a gap
        y2 = np.concatenate([self.pad([60, 64, 67], 2.0), np.zeros(SR), self.pad([57, 60, 64], 1.0)])
        sf.write(str(wav), y2, SR)
        got = CT.detect_chords_from_audio(wav, bpm)
        self.assertEqual([(c["label"], c["start_beat"], c["duration_beats"]) for c in got],
                         [("C", 0, 4), ("Am", 6, 2)])
        with self.assertRaises(ValueError):
            CT.detect_chords_from_audio(wav, 0)

    def test_chords_are_read_at_the_bar_lines_of_a_song_whose_tempo_changes(self):
        """half a second before the first bar, then bars that get longer: one chord a bar, none made up at a bar line"""
        prog, lens = [("A", "min"), ("F", "maj"), ("C", "maj"), ("G", "maj")], [1.7, 1.7, 2.6, 2.6]
        y = np.concatenate([np.zeros(SR // 2)] + [self.pad(CT.chord_notes(r, q, octave=3) + CT.chord_notes(r, q), d)
                                                 for (r, q), d in zip(prog, lens)])
        wav = self.td / "drift.wav"
        sf.write(str(wav), y, SR)
        lines = [0, 0.5]                                       # in seconds: every bar line and the middle of every bar
        for d in lens:
            lines += [lines[-1] + d / 2, lines[-1] + d]
        edges = [round(s * 2, 6) for s in lines]               # 120 BPM: two beats a second
        got = CT._route_detect({"path": str(wav), "bpm": 120, "edges": edges, "offset_s": 0})["chords"]
        self.assertEqual([c["label"] for c in got], ["Am", "F", "C", "G"])
        for c, a, d in zip(got, (0.5, 2.2, 3.9, 6.5), lens):
            self.assertAlmostEqual(c["start_beat"], a * 2, places=2)
            self.assertAlmostEqual(c["duration_beats"], d * 2, places=2)
        for bad in ([0], [0, 2, 1], [0, float("nan")], "0,1", [-1, 2]):
            with self.subTest(bad), self.assertRaises(ValueError):
                CT.detect_chords_from_audio(wav, 120, edges=bad)

    def test_midi_export(self):
        from hypnomix.project import mpe as MP
        chords, _ = CT.starter_progression("lofi-chill", "C major")
        notes = CT.export_chords_to_midi_notes(chords, 90)
        self.assertEqual(len(notes), sum(len(CT.chord_pcs(c["root"], c["quality"])) + 1 for c in chords))
        self.assertAlmostEqual(notes[-1]["start_s"], 12 * 60 / 90, places=5)
        path = CT.write_midi(chords, 90, self.td / "chords.mid")
        smf = MP.read_smf(Path(path).read_bytes())
        ons = [e for e in smf.events if e[1] == "on"]
        self.assertEqual(len(ons), len(notes))
        self.assertEqual(sorted(e[3] for e in ons), sorted(n["pitch"] for n in notes))
        self.assertEqual(max(e[0] for e in smf.events), 16 * 480)              # 4 bars of 4 beats
        for v in ("close", "root"):
            self.assertTrue(CT.export_chords_to_midi_notes(chords, 90, voicing=v))
        with self.assertRaises(ValueError):
            CT.export_chords_to_midi_notes(chords, 90, voicing="jazz-hands")

    def test_kept_with_the_session(self):
        session = self.td / "My Song"
        self.assertEqual(CT.load(session)["chords"], [])
        chords, _ = CT.starter_progression("synthwave", "D minor")
        CT.save(session, chords, key="D minor", bpm=100, genre="synthwave")
        back = CT.load(session)
        self.assertEqual([c["label"] for c in back["chords"]], [c["label"] for c in chords])
        self.assertEqual((back["key"], back["bpm"], back["genre"]), ("D minor", 100.0, "synthwave"))
        self.assertEqual(sorted(p.name for p in (session / "hypnomix").iterdir() if not p.name.endswith(".bak")),
                         ["chord-track.json"])
        data = json.loads(CT.state_path(session).read_text(encoding="utf-8"))
        data["version"] = 99
        CT.state_path(session).write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            CT.load(session)
        with self.assertRaises(ValueError):
            CT.save(session, chords, key="Q lydian")

    def test_routes(self):
        routes = CT.get_routes()
        self.assertIn(("GET", "/api/daw/chord-track/genres"), routes)
        r = routes[("POST", "/api/daw/chord-track/starter")]({"genre": "country", "key": "G"})
        self.assertEqual([c["label"] for c in r["chords"]], ["G", "C", "D", "G"])
        r = routes[("POST", "/api/daw/chord-track/midi")]({"chords": r["chords"], "bpm": 110})
        self.assertTrue(r["notes"])


class ChordMidiVoicingsAndPatterns(unittest.TestCase):
    """The Send to MIDI options: voicings, patterns, octave, velocity and the gentle humanise."""

    def chords(self):                       # I - vi - IV - V in C, one bar each
        return [CT.make_chord(4.0 * i, 4.0, r, q) for i, (r, q) in enumerate([("C", "maj"), ("A", "min"), ("F", "maj"), ("G", "maj")])]

    def notes(self, **kw):
        return CT.export_chords_to_midi_notes(self.chords(), 120, **kw)

    def per_chord(self, notes):
        out = {}
        for n in notes:
            out.setdefault(n["chord_id"], []).append(n)
        return list(out.values())

    def test_smooth_moves_no_more_than_close_on_I_vi_IV_V(self):
        def travel(v):
            ps = [p for _, p in CT.voice_progression(self.chords(), v, bass=False)]
            return sum(CT._movement(a, b) for a, b in zip(ps, ps[1:]))
        self.assertLessEqual(travel("smooth"), travel("close"))
        self.assertLess(travel("smooth"), travel("close"))

    def test_voicings_differ_and_open_is_wider(self):
        sets = {v: sorted({n["pitch"] for n in self.notes(voicing=v)}) for v in CT.VOICINGS}
        self.assertEqual(len({tuple(x) for x in sets.values()}), 4)
        width = lambda v: max(max(n["pitch"] for n in g) - min(n["pitch"] for n in g) for g in self.per_chord(self.notes(voicing=v)))
        self.assertGreater(width("open"), width("close"))

    def test_block_and_pad_hold_the_whole_chord(self):
        for pat in ("block", "pad"):
            notes = self.notes(pattern=pat)
            self.assertEqual(len(notes), len(self.notes(pattern="block")))
            self.assertTrue(all(3.999 < n["duration_beats"] <= 4.0 for n in notes))

    def test_strum_offsets_are_10_to_25_ms_and_ascending(self):
        for g in self.per_chord(self.notes(pattern="strum")):
            g.sort(key=lambda n: n["pitch"])
            offs = [n["start_s"] - g[0]["start_s"] for n in g]
            self.assertEqual(offs[0], 0)
            gaps = [b - a for a, b in zip(offs, offs[1:])]
            self.assertTrue(all(0.0099 <= x <= 0.0251 for x in gaps), gaps)
            ends = {round(n["start_beat"] + n["duration_beats"], 4) for n in g}
            self.assertEqual(len(ends), 1, "the notes still end together")

    def test_arpeggio_note_counts(self):
        for rate, per_bar in (("1/8", 8), ("1/16", 16)):
            for pat in ("arp_up", "arp_updown"):
                for g in self.per_chord(self.notes(pattern=pat, rate=rate)):
                    self.assertEqual(len(g), per_bar)
        self.assertEqual(CT.arpeggio_order(3, 8, False), [0, 1, 2, 0, 1, 2, 0, 1])
        self.assertEqual(CT.arpeggio_order(3, 8, True), [0, 1, 2, 1, 0, 1, 2, 1])
        self.assertEqual(CT.arpeggio_order(4, 6, True), [0, 1, 2, 3, 2, 1])
        g = sorted(self.per_chord(self.notes(pattern="arp_up", rate="1/8"))[0], key=lambda n: n["start_beat"])
        self.assertEqual([n["pitch"] for n in g[:3]], sorted(n["pitch"] for n in g[:3]))

    def test_comp_styles_differ_and_stay_inside_the_chord(self):
        by = {s: self.notes(pattern="comp", comp_style=s) for s in CT.COMP_STYLES}
        self.assertEqual(len({tuple((n["start_beat"], n["pitch"]) for n in v) for v in by.values()}), len(CT.COMP_STYLES))
        for v in by.values():
            for n in v:
                end = (int(n["start_beat"] // 4) + 1) * 4
                self.assertLessEqual(n["start_beat"] + n["duration_beats"], end + 1e-6)

    def test_octave_and_velocity(self):
        base = self.notes()
        up = self.notes(octave=1)
        self.assertEqual([n["pitch"] + 12 for n in base], [n["pitch"] for n in up])
        quiet = self.notes(velocity=40)
        self.assertLess(max(n["velocity"] for n in quiet), 60)

    def test_humanise_is_small_and_off_means_exact(self):
        exact = self.notes()
        self.assertTrue(all(n["start_beat"] % 4.0 == 0 for n in exact))
        h = self.notes(humanise=True)
        self.assertEqual(len(h), len(exact))
        spb = 0.5
        moved = 0
        for a, b in zip(sorted(exact, key=lambda n: (n["chord_id"], n["pitch"])), sorted(h, key=lambda n: (n["chord_id"], n["pitch"]))):
            self.assertLessEqual(abs(b["start_beat"] - a["start_beat"]) * spb, 0.0081)
            self.assertLessEqual(abs(b["velocity"] - a["velocity"]), 7)
            moved += b["start_beat"] != a["start_beat"] or b["velocity"] != a["velocity"]
        self.assertGreater(moved, 0)
        self.assertEqual(self.notes(humanise=True, seed=3), self.notes(humanise=True, seed=3))
        self.assertTrue(all(n["start_beat"] >= 0 for n in h))

    def span_ok(self, chords, notes):
        spans = {c["id"]: (c["start_beat"], c["start_beat"] + c["duration_beats"]) for c in CT.normalize(chords)}
        by = {}
        for n in notes:
            lo, hi = spans[n["chord_id"]]
            self.assertGreaterEqual(n["start_beat"], lo - 1e-6, n)
            self.assertGreater(n["start_beat"], -1e-9)
            self.assertGreater(n["duration_beats"], 0)
            self.assertLessEqual(n["start_beat"] + n["duration_beats"], hi + 1e-6, n)
            by.setdefault(n["pitch"], []).append(n)
        for ns in by.values():
            ns.sort(key=lambda n: n["start_beat"])
            for a, b in zip(ns, ns[1:]):
                self.assertLessEqual(a["start_beat"] + a["duration_beats"], b["start_beat"] + 1e-9, (a, b))

    def test_no_overlaps_negatives_or_spill_over_every_option(self):
        slash = [CT.make_chord(0, 4, "C", "maj"), CT.make_chord(4, 4, "G", "maj", "B"), CT.make_chord(8, 0.25, "A", "min", "C"),
                 CT.make_chord(8.25, 1, "F", "maj7"), CT.make_chord(9.25, 0.5, "C", "maj"), CT.make_chord(9.75, 4, "G", "7")]
        for chords in (self.chords(), slash):
            for bpm in (60, 180, 400):
                for v in CT.VOICINGS:
                    for pat in CT.PATTERNS:
                        for hum in (False, True):
                            notes = CT.export_chords_to_midi_notes(chords, bpm, voicing=v, pattern=pat, humanise=hum, seed=5, rate="1/16")
                            self.assertTrue(notes, (v, pat))
                            self.span_ok(chords, notes)
                            for c in CT.normalize(chords):
                                self.assertTrue(any(n["chord_id"] == c["id"] for n in notes), (v, pat, c["label"]))

    def test_open_voicing_keeps_the_root_on_slash_chords(self):
        for root, q, bass in (("A", "min", "C"), ("C", "maj", "E"), ("C", "maj", "G"), ("G", "7", "B")):
            notes = CT.open_voicing(root, q, bass)
            pcs = {p % 12 for p in notes}
            self.assertEqual(notes[0] % 12, CT.pitch_class(bass))
            self.assertTrue(set(CT.chord_pcs(root, q)) <= pcs, (root, q, bass, notes))
        self.assertEqual(len(set(CT.open_voicing("C", "maj"))), 3)

    def test_short_chords_stay_inside_and_comp_never_goes_silent(self):
        short = [CT.make_chord(0, 0.25, "C", "maj"), CT.make_chord(0.25, 1, "G", "maj")]
        arp = CT.export_chords_to_midi_notes(short, 120, pattern="arp_up", rate="1/8")
        self.assertTrue(all(n["duration_beats"] <= 0.25 + 1e-9 for n in arp if n["chord_id"] == short[0]["id"]))
        strum = CT.export_chords_to_midi_notes(short, 180, pattern="strum", voicing="open")
        self.assertLessEqual(max(n["start_beat"] for n in strum if n["chord_id"] == short[0]["id"]), 0.125 + 1e-6)
        for style in CT.COMP_STYLES:
            comp = CT.export_chords_to_midi_notes(short, 120, pattern="comp", comp_style=style)
            self.assertTrue(any(n["chord_id"] == short[1]["id"] for n in comp), style)
            self.assertTrue(any(n["chord_id"] == short[0]["id"] for n in comp), style)

    def test_bpm_is_checked(self):
        for bpm in (0, 1, 19.9, 400.1, float("nan"), float("inf"), 1e309, "fast", -5):
            with self.assertRaises(ValueError, msg=str(bpm)):
                CT.export_chords_to_midi_notes(self.chords(), bpm)
        CT.export_chords_to_midi_notes(self.chords(), 20)
        CT.export_chords_to_midi_notes(self.chords(), 400)

    def test_shared_chord_tone_is_never_cut_by_the_next_chord(self):
        for hum in (False, True):
            for pat in ("block", "pad"):
                for seed in range(20):
                    notes = CT.export_chords_to_midi_notes(self.chords(), 120, voicing="smooth", pattern=pat, humanise=hum, seed=seed)
                    self.span_ok(self.chords(), notes)

    def test_bad_values_raise(self):
        for kw in ({"voicing": "wide"}, {"pattern": "wobble"}, {"rate": "1/3"}, {"comp_style": "polka"},
                   {"octave": 9}, {"octave": 0.5}, {"velocity": 0}, {"velocity": 200}, {"velocity": "loud"}):
            with self.assertRaises(ValueError, msg=str(kw)):
                self.notes(**kw)

    def test_route_passes_options_and_writes_a_file(self):
        routes = CT.get_routes()
        r = routes[("POST", "/api/daw/chord-track/midi")]({"chords": self.chords(), "bpm": 100, "voicing": "open", "pattern": "arp_up",
                                                           "rate": "1/16", "octave": -1, "velocity": 70, "humanise": True})
        self.assertEqual(len(r["notes"]), 4 * 16)
        with self.assertRaises(ValueError):
            routes[("POST", "/api/daw/chord-track/midi")]({"chords": self.chords(), "bpm": 100, "pattern": "nope"})
        with tempfile.TemporaryDirectory() as td:
            out = routes[("POST", "/api/daw/chord-track/midi")]({"chords": self.chords(), "bpm": 100, "pattern": "strum", "out": str(Path(td) / "c.mid")})
            self.assertTrue(Path(out["path"]).read_bytes().startswith(b"MThd"))


class StartUp(unittest.TestCase):
    def test_importing_the_new_modules_pulls_in_no_heavy_library(self):
        """server.py mounts both modules' routes (Wave 3); its start-up budget forbids numpy, librosa and soundfile."""
        import subprocess
        code = ("import sys, hypnomix.app.daw_tune_align, hypnomix.app.daw_chord_track; "
                "print([m for m in ('numpy', 'librosa', 'soundfile', 'scipy') if m in sys.modules])")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), timeout=60)
        self.assertEqual(r.stdout.strip(), "[]", r.stderr)


if __name__ == "__main__":
    unittest.main()
