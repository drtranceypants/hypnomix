"""Weekly AI Audio Research port (feat/weekly-research-2026-12-24) + ACE Music V1 Flash v0.4.4 cover upgrades.

1. Score-First ABC-notation -> MIDI sketch (hypnomix/create/abc_midi.py, daw_generate.abc_to_midi_sketch).
2. ACE Music V1 Flash v0.4.4: the `ace-flash` engine card, cover BPM, the 20-second reference window,
   the instrumental switch and the GPU memory fallback tiers (daw_generate.ace_flash_v044_cover_options).
3. Clip Actions in the Command Palette (daw/js/command_palette.js), run in node against the page's real scripts.

No sound is played and nothing is downloaded.
"""
from __future__ import annotations

import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw_generate as DG
from hypnomix.create import abc_midi
from tests import _jscheck, _pagejs

REPO_ROOT = Path(__file__).resolve().parents[1]
PALETTE = REPO_ROOT / "hypnomix" / "app" / "daw" / "js" / "command_palette.js"
WIKI = REPO_ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html"

SAMPLE = """
X:1
T:Midnight Sketch
M:4/4
L:1/8
Q:1/4=124
K:Am
"Am"A2 c2 e2 a2 | "F"F2 A2 c2 f2 | "C"C2 E2 G2 c2 | "G7"G2 B2 d2 g2 |
"""


def melody(abc: str) -> list[tuple[int, float, float]]:
    return [(n["pitch"], n["start_beat"], n["duration_beats"]) for n in abc_midi.parse_abc_score(abc)["melody"]]


def pitches(abc: str) -> list[int]:
    return [p for p, _s, _d in melody(abc)]


# ---------------------------------------------------------------------------------------------- ABC -> MIDI


class AbcHeadersAndClips(unittest.TestCase):
    def test_parses_headers_melody_and_chords(self) -> None:
        res = abc_midi.score_to_midi_clips(SAMPLE)
        self.assertIs(res["ok"], True)
        self.assertEqual(res["title"], "Midnight Sketch")
        self.assertEqual(res["bpm"], 124.0)
        self.assertEqual(res["key"], "Am")
        self.assertEqual(res["meter"], "4/4")
        self.assertEqual(res["total_beats"], 16.0)
        self.assertFalse(res["truncated"])
        roles = {c["role"]: c for c in res["clips"]}
        self.assertEqual(set(roles), {"melody", "chords"})
        self.assertEqual(len(roles["melody"]["notes"]), 16)
        first = roles["melody"]["notes"][0]
        self.assertEqual((first["pitch"], first["start_beat"], first["duration_beats"], first["velocity"]), (69, 0.0, 1.0, 96))
        # Am (3) + F (3) + C (3) + G7 (4) = 13 chord notes, each held until the next symbol
        self.assertEqual(len(roles["chords"]["notes"]), 13)
        am = [n for n in roles["chords"]["notes"] if n["start_beat"] == 0.0]
        self.assertEqual(sorted(n["pitch"] for n in am), [57, 60, 64])
        self.assertTrue(all(n["duration_beats"] == 4.0 for n in roles["chords"]["notes"]))
        self.assertIn("local-only", res["license_note"])
        self.assertEqual(roles["melody"]["name"], "Midnight Sketch · Melody")
        self.assertEqual(roles["chords"]["length_beats"], 16.0)

    def test_output_is_deterministic(self) -> None:
        self.assertEqual(abc_midi.score_to_midi_clips(SAMPLE), abc_midi.score_to_midi_clips(SAMPLE))

    def test_defaults_without_headers(self) -> None:
        p = abc_midi.parse_abc_score("C D E F")
        self.assertEqual((p["title"], p["bpm"], p["meter"], p["key"], p["default_note_beats"]),
                         (abc_midi.DEFAULT_TITLE, 120.0, "4/4", "C", 0.5))
        self.assertEqual(melody("C D E F"), [(60, 0.0, 0.5), (62, 0.5, 0.5), (64, 1.0, 0.5), (65, 1.5, 0.5)])
        self.assertEqual(p["total_beats"], 4.0)   # at least one bar

    def test_tempo_forms(self) -> None:
        for q, want in (("Q:1/4=90", 90.0), ("Q:120", 120.0), ("Q:3/8=80", 120.0), ("Q:1/2=60", 120.0),
                        ('Q:"Allegro" 1/4=132', 132.0), ("Q:1/4=1000", 300.0), ("Q:1/4=5", 30.0)):
            self.assertEqual(abc_midi.parse_abc_score(q + "\nC")["bpm"], want, q)
        self.assertEqual(abc_midi.parse_abc_score("Q:fast\nC")["bpm"], 120.0)

    def test_first_title_wins_and_comments_are_ignored(self) -> None:
        p = abc_midi.parse_abc_score("T:Main % the title\nT:Subtitle\nC D % E F G")
        self.assertEqual(p["title"], "Main")
        self.assertEqual(len(p["melody"]), 2)

    def test_unit_length_and_meter_default(self) -> None:
        self.assertEqual(melody("L:1/4\nC")[0][2], 1.0)
        self.assertEqual(melody("L:1/16\nC")[0][2], 0.25)
        self.assertEqual(melody("M:2/4\nC")[0][2], 0.25)      # ABC: a meter under 3/4 without L: uses 1/16
        self.assertEqual(melody("M:6/8\nC")[0][2], 0.5)
        self.assertEqual(melody("L:0/8\nC")[0][2], 0.5)       # a nonsense unit length is ignored
        self.assertEqual(melody("L:1/0\nC")[0][2], 0.5)
        self.assertEqual(melody("L:inf/1\nC")[0][2], 0.5)


class AbcKeysAndAccidentals(unittest.TestCase):
    def test_major_keys_apply_their_signature(self) -> None:
        self.assertEqual(pitches("K:C\nF B"), [65, 71])
        self.assertEqual(pitches("K:G\nF B"), [66, 71])
        self.assertEqual(pitches("K:D\nF C G"), [66, 61, 67])
        self.assertEqual(pitches("K:F\nB E"), [70, 64])
        self.assertEqual(pitches("K:Bb\nB E A"), [70, 63, 69])
        self.assertEqual(pitches("K:Eb\nB E A"), [70, 63, 68])

    def test_minor_keys_and_modes(self) -> None:
        self.assertEqual(pitches("K:Am\nF G C"), [65, 67, 60])
        self.assertEqual(pitches("K:Em\nF C"), [66, 60])
        self.assertEqual(pitches("K:Dm\nB E"), [70, 64])
        self.assertEqual(pitches("K:Cmin\nB E A"), [70, 63, 68])
        self.assertEqual(pitches("K:F#m\nF C G"), [66, 61, 68])
        self.assertEqual(pitches("K:D dor\nF C"), [65, 60])
        self.assertEqual(pitches("K:G mix\nF"), [65])
        self.assertEqual(pitches("K:F lyd\nB"), [71])

    def test_key_signature_table(self) -> None:
        self.assertEqual(abc_midi.key_signature("C"), {})
        self.assertEqual(abc_midi.key_signature("A"), {"F": 1, "C": 1, "G": 1})
        self.assertEqual(abc_midi.key_signature("Bb mix"), {"B": -1, "E": -1, "A": -1})
        self.assertEqual(abc_midi.key_signature("C#"), {c: 1 for c in "FCGDAEB"})
        self.assertEqual(abc_midi.key_signature("Cb"), {c: -1 for c in "BEADGCF"})
        self.assertEqual(abc_midi.key_signature("D exp ^f"), {"F": 1})
        self.assertEqual(abc_midi.key_signature("D clef=bass"), {"F": 1, "C": 1})   # '=b' of clef= is not a natural
        self.assertEqual(abc_midi.key_signature("none"), {})
        self.assertEqual(abc_midi.key_signature(""), {})

    def test_accidentals_last_to_the_end_of_the_bar(self) -> None:
        self.assertEqual(pitches("K:G\nF =F F | F"), [66, 65, 65, 66])
        self.assertEqual(pitches("^C C | C"), [61, 61, 60])
        self.assertEqual(pitches("^^C __E _B =B"), [62, 62, 70, 71])
        self.assertEqual(pitches("^C c"), [61, 72])            # another octave keeps the key's pitch

    def test_inline_key_change_and_voices(self) -> None:
        self.assertEqual(pitches("F [K:G] F"), [65, 66])
        self.assertEqual(pitches("F\nK:D\nC"), [65, 61])
        m = melody("V:1\nC D\nV:2\nE,, F,,\nV:1\nG")
        self.assertEqual(sorted(m), sorted([(60, 0.0, 0.5), (62, 0.5, 0.5), (67, 1.0, 0.5), (40, 0.0, 0.5), (41, 0.5, 0.5)]))

    def test_octaves_and_clamping(self) -> None:
        self.assertEqual(pitches("C, C c c'"), [48, 60, 72, 84])
        self.assertEqual(pitches("C,,,,,,,,"), [0])            # clamped, never negative
        self.assertEqual(pitches("b''''''''"), [127])          # clamped, never over 127


class AbcChordsAndRhythms(unittest.TestCase):
    def test_chord_symbols(self) -> None:
        cp = abc_midi._chord_pitches
        self.assertEqual(cp("C"), [48, 52, 55])
        self.assertEqual(cp("Am"), [57, 60, 64])
        self.assertEqual(cp("F#maj7"), [54, 58, 61, 65])
        self.assertEqual(cp("CM7"), [48, 52, 55, 59])      # capital M is major, not minor
        self.assertEqual(cp("Cm7"), [48, 51, 55, 58])
        self.assertEqual(cp("Bdim"), [59, 62, 65])
        self.assertEqual(cp("Bm7b5"), [59, 62, 65, 69])
        self.assertEqual(cp("Gsus4"), [55, 60, 62])
        self.assertEqual(cp("G/B"), [47, 55, 59, 62])      # slash bass below the chord
        self.assertEqual(cp("Ebm(maj7)"), cp("Ebmmaj7"))
        self.assertEqual(cp("Cminor6add"), [48, 51, 55])   # unknown minor-ish word: minor triad
        self.assertEqual(cp("^Chorus"), [])
        self.assertEqual(cp("H7"), [])
        self.assertEqual(cp(""), [])

    def test_annotations_are_not_chords_and_one_beat_keeps_the_last_symbol(self) -> None:
        p = abc_midi.parse_abc_score('"^Verse" "_quiet" C D E F')
        self.assertEqual(p["chords"], [])
        p = abc_midi.parse_abc_score('"C" "G" C D E F')
        self.assertEqual(sorted(n["pitch"] for n in p["chords"]), [55, 59, 62])

    def test_bracket_chords_sound_together(self) -> None:
        self.assertEqual(melody("L:1/4\n[CEG]2 c"), [(60, 0.0, 2.0), (64, 0.0, 2.0), (67, 0.0, 2.0), (72, 2.0, 1.0)])
        self.assertEqual(melody("L:1/4\n[C2E2]/"), [(60, 0.0, 1.0), (64, 0.0, 1.0)])

    def test_lengths(self) -> None:
        got = melody("L:1/8\nA A2 A/ A// A3/2 A/4 A0")
        self.assertEqual([d for _p, _s, d in got], [0.5, 1.0, 0.25, 0.125, 0.75, 0.125, 0.0312])   # A0: 1/16 unit, rounded to 4 places
        self.assertEqual(melody("L:1/4\nA99999")[0][2], 64.0)     # one note is at most 64 units

    def test_rests(self) -> None:
        self.assertEqual(melody("L:1/4\nC z D x2 E"), [(60, 0.0, 1.0), (62, 2.0, 1.0), (64, 5.0, 1.0)])
        self.assertEqual(melody("M:3/4\nL:1/4\nZ2 C"), [(60, 6.0, 1.0)])
        self.assertEqual(melody("L:1/4\nZ C"), [(60, 4.0, 1.0)])

    def test_ties_join_notes(self) -> None:
        self.assertEqual(melody("L:1/4\nC2-C2 D"), [(60, 0.0, 4.0), (62, 4.0, 1.0)])
        self.assertEqual(melody("L:1/4\nC2- | C2"), [(60, 0.0, 4.0)])          # across a bar line
        self.assertEqual(melody("L:1/4\nC-D"), [(60, 0.0, 1.0), (62, 1.0, 1.0)])   # another pitch: not tied
        self.assertEqual(melody("L:1/4\n[CE]-[CE]"), [(60, 0.0, 2.0), (64, 0.0, 2.0)])

    def test_broken_rhythm_and_tuplets(self) -> None:
        self.assertEqual(melody("L:1/4\nA>B c"), [(69, 0.0, 1.5), (71, 1.5, 0.5), (72, 2.0, 1.0)])
        self.assertEqual(melody("L:1/4\nA<B"), [(69, 0.0, 0.5), (71, 0.5, 1.5)])
        self.assertEqual(melody("L:1/4\nA>>B"), [(69, 0.0, 1.75), (71, 1.75, 0.25)])
        got = melody("L:1/4\n(3ABc d")
        self.assertEqual([round(d, 4) for _p, _s, d in got], [0.6667, 0.6667, 0.6667, 1.0])
        self.assertEqual(got[-1][1], 2.0)                                       # exact: no drift after a triplet

    def test_decorations_grace_notes_lyrics_and_repeats_are_skipped(self) -> None:
        got = pitches('!trill!C +fermata+D {ga}E ~F |: G :| [1 A :|[2 B |]\nw: la la la\nW: end words\nc')
        self.assertEqual(got, [60, 62, 64, 65, 67, 69, 71, 72])
        self.assertEqual(pitches("A:|\nB"), [69, 71])                # 'A:|' is music, not a field


class AbcMalformedEmptyAndHuge(unittest.TestCase):
    def test_empty_and_non_text_input(self) -> None:
        for bad in ("", "   \n\n", "% only a comment", "X:1\nT:Header only\nK:C", None, 42, b"C D E"):
            res = abc_midi.score_to_midi_clips(bad)   # type: ignore[arg-type]
            self.assertIs(res["ok"], False, bad)
            self.assertEqual(res["clips"], [], bad)
            self.assertEqual(res["total_beats"], 0.0, bad)
            self.assertIn("No notes", res["error"])

    def test_malformed_bars_and_accidentals_do_not_crash(self) -> None:
        for junk in ('"unterminated C D E', "^^^C ___D ==E", "|||::|[|]]]", "C/0 D/// E0/0 F//0", "(((3 (9 ABC",
                     "[CEG", "[] [K:] [L:abc] [Q:x]", ">>>> <<<< A> >B", "-C - -D", "\\\x00\x7f\ufeffC",
                     "Z999999 C", "A" + "'" * 50, "K:Z#m\nC", "M:0/0\nZ C", "M:99+99/1\nZ"):
            res = abc_midi.score_to_midi_clips(junk)
            self.assertIn(res["ok"], (True, False), junk)
            for clip in res["clips"]:
                for n in clip["notes"]:
                    self.assertTrue(0 <= n["pitch"] <= 127, (junk, n))
                    self.assertGreater(n["duration_beats"], 0, (junk, n))
                    self.assertGreaterEqual(n["start_beat"], 0, (junk, n))

    def test_huge_input_is_cut_and_says_so(self) -> None:
        big = "K:C\n" + "abcdefg " * 50_000      # 400k characters
        t = time.perf_counter()
        res = abc_midi.score_to_midi_clips(big)
        self.assertLess(time.perf_counter() - t, 20.0)
        self.assertTrue(res["truncated"])
        self.assertLessEqual(len(res["clips"][0]["notes"]), abc_midi.MAX_NOTES)
        self.assertTrue(any("characters" in w for w in res["warnings"]))

    def test_note_chord_and_beat_caps(self) -> None:
        res = abc_midi.score_to_midi_clips("C " * (abc_midi.MAX_NOTES + 50))
        self.assertEqual(len(res["clips"][0]["notes"]), abc_midi.MAX_NOTES)
        self.assertTrue(res["truncated"])
        res = abc_midi.score_to_midi_clips('"C" z ' * (abc_midi.MAX_CHORD_SYMBOLS + 10))
        self.assertLessEqual(len({n["start_beat"] for n in res["clips"][0]["notes"]}), abc_midi.MAX_CHORD_SYMBOLS)
        self.assertTrue(res["truncated"])
        res = abc_midi.score_to_midi_clips("Z256 " * 40 + "C")
        self.assertTrue(res["truncated"])
        self.assertLessEqual(res["total_beats"], abc_midi.MAX_TOTAL_BEATS + 256 * 4)

    def test_max_chars_argument(self) -> None:
        res = abc_midi.score_to_midi_clips("C D E F G", max_chars=3)
        self.assertEqual([n["pitch"] for n in res["clips"][0]["notes"]], [60, 62])
        self.assertTrue(res["truncated"])
        self.assertEqual(abc_midi.parse_abc_score("C", max_chars=10 ** 9)["truncated"], False)

    def test_legacy_fraction_helper(self) -> None:
        self.assertEqual(abc_midi._parse_fraction("", 0.5), 0.5)
        self.assertEqual(abc_midi._parse_fraction("3/2", 0.5), 0.75)
        self.assertEqual(abc_midi._parse_fraction("/", 1.0), 0.5)
        self.assertEqual(abc_midi._parse_fraction("2", float("nan")), 1.0)

    def test_reads_a_file_as_utf8_with_a_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tune.abc"
            p.write_text("T:Café Noir\nL:1/4\nK:G\n\"G\"G B d g |\n", encoding="utf-8")
            res = abc_midi.abc_file_to_midi_clips(p)
            self.assertIs(res["ok"], True)
            self.assertEqual(res["title"], "Café Noir")
            p.write_bytes(b"T:Bad \xff bytes\nC D\n")
            self.assertTrue(abc_midi.abc_file_to_midi_clips(p)["ok"])
            p.write_text("C" * 500, encoding="utf-8")
            self.assertEqual(len(abc_midi.read_abc_file(p, max_chars=100)), 101)   # one more, so the cut is reported
            self.assertTrue(abc_midi.abc_file_to_midi_clips(p, max_chars=100)["truncated"])


# ---------------------------------------------------------------------------------------------- daw_generate


class DawGenerateAbcSketch(unittest.TestCase):
    def test_abc_to_midi_sketch(self) -> None:
        res = DG.abc_to_midi_sketch('T:Quick\nL:1/4\n"C"C E G c')
        self.assertIs(res["ok"], True)
        self.assertEqual(len(res["clips"]), 2)
        self.assertEqual(res["title"], "Quick")
        self.assertEqual(res, DG.abc_to_midi_sketch('T:Quick\nL:1/4\n"C"C E G c'))

    def test_abc_to_midi_sketch_rejects_non_text_and_caps(self) -> None:
        for bad in (None, 7, b"C", ["C"]):
            res = DG.abc_to_midi_sketch(bad)   # type: ignore[arg-type]
            self.assertIs(res["ok"], False)
            self.assertIn("abc_text", res["error"])
        self.assertIs(DG.abc_to_midi_sketch("")["ok"], False)
        res = DG.abc_to_midi_sketch("C D E F", max_chars=2)
        self.assertTrue(res["truncated"])
        self.assertFalse(DG.abc_to_midi_sketch("C D", max_chars=10 ** 9)["truncated"])


class AceFlashEngineCard(unittest.TestCase):
    EXISTING = {"midi", "ace-step", "tangoflux", "musicgen", "stable-audio"}

    def _status(self, **ready: bool) -> dict:
        models = {key: bool(ready.get(key, False)) for key in DG._LOCAL_MODELS}
        with mock.patch.object(DG, "local_models", return_value=models):
            return DG.get_status()

    def test_ace_flash_card_flags_when_installed(self) -> None:
        st = self._status(ace_flash=True)
        cards = [e for e in st["engines"] if e["id"] == "ace-flash"]
        self.assertEqual(len(cards), 1)
        card = cards[0]
        for flag in ("ace_flash_v044", "supports_abc_midi", "supports_cover_bpm", "supports_ref_window_20s",
                     "supports_instrumental_cover"):
            self.assertIs(card.get(flag), True, flag)
        self.assertEqual(card["model_version"], "0.4.4")
        self.assertEqual(card["cover_bpm_range"], [40.0, 240.0])
        self.assertEqual(card["ref_window_default_sec"], 20.0)
        self.assertEqual((card["kind"], card["ready"], card["tag"]), ("local-audio", True, "ready"))
        self.assertIn("ACE Community License", card["desc"])
        self.assertIn("local-only", card["desc"])

    def test_existing_engines_are_intact(self) -> None:
        st = self._status(ace_step=True, tangoflux=True, musicgen=True, stable_audio=True, ace_flash=True)
        ids = [e["id"] for e in st["engines"]]
        self.assertEqual(ids[:5], ["midi", "ace-step", "tangoflux", "musicgen", "stable-audio"])
        self.assertEqual(ids[-1], "ace-flash")
        self.assertEqual(len(ids), len(set(ids)))
        for e in st["engines"]:
            for key in ("id", "name", "kind", "ready", "tag", "desc"):
                self.assertIn(key, e)
            if e["id"] in self.EXISTING:
                self.assertNotIn("ace_flash_v044", e)
        for key in ("allowed", "active_daw", "disabled_for_daw", "styles", "instruments", "roots", "scales",
                    "has_gemini_key", "has_replicate_key"):
            self.assertIn(key, st)

    def test_not_installed_is_not_offered(self) -> None:
        st = self._status()
        self.assertEqual([e["id"] for e in st["engines"]], ["midi"])
        self.assertTrue(all(e["ready"] for e in st["engines"]))

    def test_detects_the_local_model_folder(self) -> None:
        self.assertEqual(DG._LOCAL_MODELS["ace_flash"], ("acemusic", ("ace-music-v1-flash",)))
        self.assertIn("ace-music-v1-flash", DG._MODEL_FOLDERS)
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {"HYPNOMIX_HOME": td}), \
                mock.patch.object(importlib.util, "find_spec", lambda *a, **k: None):
            DG.clear_model_cache()
            try:
                self.assertIs(DG.local_models()["ace_flash"], False)
                weights = Path(td) / "models" / "ace-music-v1-flash"
                weights.mkdir(parents=True)
                DG.clear_model_cache()
                self.assertIs(DG.local_models()["ace_flash"], False, "an empty folder is not a model")
                (weights / "model.safetensors").write_bytes(b"x")
                DG.clear_model_cache()
                self.assertIs(DG.local_models()["ace_flash"], True)
                self.assertIn("ace-flash", [e["id"] for e in DG.get_status()["engines"]])
            finally:
                DG.clear_model_cache()

    def test_detects_the_acemusic_package(self) -> None:
        seen = []
        real = importlib.util.find_spec

        def fake(name, *a, **k):
            seen.append(name)
            return object() if name == "acemusic" else None

        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"HYPNOMIX_HOME": td}), \
                mock.patch.object(importlib.util, "find_spec", fake):
            DG.clear_model_cache()
            try:
                self.assertIs(DG.local_models()["ace_flash"], True)
            finally:
                DG.clear_model_cache()
        self.assertIn("acemusic", seen)
        self.assertIs(importlib.util.find_spec, real)


class AceFlashCoverOptions(unittest.TestCase):
    def test_defaults(self) -> None:
        opts = DG.ace_flash_v044_cover_options({})
        self.assertEqual(opts["engine"], "ace-flash")
        self.assertEqual(opts["model_version"], "0.4.4")
        self.assertIsNone(opts["cover_bpm"])
        self.assertIsNone(opts["cover_bpm_source"])
        self.assertEqual((opts["ref_start_sec"], opts["ref_duration_sec"], opts["ref_end_sec"]), (0.0, 20.0, 20.0))
        self.assertIs(opts["instrumental"], False)
        self.assertEqual(opts["vram"]["tier"], "cpu_offload")      # unknown memory: the safest tier
        self.assertEqual(DG.ace_flash_v044_cover_options(None), opts)   # type: ignore[arg-type]

    def test_explicit_cover_bpm(self) -> None:
        for raw, want in ((128, 128.0), (96.5, 96.5), ("140", 140.0), (10, 40.0), (999, 240.0), (-5, 40.0)):
            opts = DG.ace_flash_v044_cover_options({"cover_bpm": raw, "prompt": "at 90 BPM"})
            self.assertEqual(opts["cover_bpm"], want, raw)
            self.assertEqual(opts["cover_bpm_source"], "explicit")
        for bad in ("fast", True, float("nan"), float("inf"), [120]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                DG.ace_flash_v044_cover_options({"cover_bpm": bad})
        self.assertIsNone(DG.ace_flash_v044_cover_options({"cover_bpm": None})["cover_bpm"])
        self.assertIsNone(DG.ace_flash_v044_cover_options({"cover_bpm": "  "})["cover_bpm"])

    def test_bpm_from_the_prompt(self) -> None:
        cases = {
            "dreamy synthwave cover at 124 BPM": 124.0,
            "124bpm house": 124.0,
            "a 98-bpm groove": 98.0,
            "BPM: 87.5, warm tape": 87.5,
            "bpm=150": 150.0,
            "slow 20 BPM drone": 40.0,
            "breakcore 400 bpm": 240.0,
        }
        for prompt, want in cases.items():
            opts = DG.ace_flash_v044_cover_options({"prompt": prompt})
            self.assertEqual(opts["cover_bpm"], want, prompt)
            self.assertEqual(opts["cover_bpm_source"], "prompt", prompt)
        for prompt in ("no tempo here", "bpm", "v2bpm", "1234567 bpm", "", None, 124):
            self.assertIsNone(DG.ace_flash_v044_cover_options({"prompt": prompt})["cover_bpm"], prompt)
        self.assertIsNone(DG.bpm_from_prompt("x" * 5000 + " 124 BPM"))   # only the start of a long prompt is read

    def test_reference_window(self) -> None:
        opts = DG.ace_flash_v044_cover_options({"ref_start_sec": 45, "ref_duration_sec": 15})
        self.assertEqual((opts["ref_start_sec"], opts["ref_duration_sec"], opts["ref_end_sec"]), (45.0, 15.0, 60.0))
        opts = DG.ace_flash_v044_cover_options({"ref_start_sec": -3, "ref_duration_sec": 0.2})
        self.assertEqual((opts["ref_start_sec"], opts["ref_duration_sec"]), (0.0, 1.0))
        opts = DG.ace_flash_v044_cover_options({"ref_duration_sec": 600, "ref_start_sec": 1e12})
        self.assertEqual(opts["ref_duration_sec"], 60.0)
        self.assertEqual(opts["ref_start_sec"], DG.ACE_FLASH_REF_START_MAX_S)
        self.assertEqual(DG.ace_flash_v044_cover_options({"ref_start_sec": None})["ref_start_sec"], 0.0)
        for bad in ({"ref_start_sec": "soon"}, {"ref_duration_sec": float("nan")}, {"ref_duration_sec": True}):
            with self.assertRaises(ValueError):
                DG.ace_flash_v044_cover_options(bad)

    def test_instrumental_switch(self) -> None:
        for raw, want in ((True, True), (False, False), (1, True), (0, False), ("true", True), ("off", False),
                          ("Yes", True), ("instrumental", True), (None, False)):
            self.assertIs(DG.ace_flash_v044_cover_options({"instrumental": raw})["instrumental"], want, raw)
        for bad in ("maybe", 2, [True]):
            with self.assertRaises(ValueError):
                DG.ace_flash_v044_cover_options({"instrumental": bad})

    def test_vram_fallback_tiers(self) -> None:
        tiers = {24: "full", 12: "full", 11.9: "reduced", 8: "reduced", 6: "reduced", 5.99: "cpu_offload", 0: "cpu_offload"}
        for gb, want in tiers.items():
            t = DG.vram_fallback_tier(gb)
            self.assertEqual(t["tier"], want, gb)
            self.assertEqual(t["vram_gb"], float(gb))
            self.assertIn("GB of GPU memory", t["message"])
            self.assertIn("cpu_offload", t["settings"])
        self.assertIn("reduced settings are used", DG.vram_fallback_tier(8)["message"])
        self.assertIn("under the 12 GB", DG.vram_fallback_tier(8)["message"])
        self.assertIn("under the 6 GB", DG.vram_fallback_tier(4)["message"])
        self.assertIs(DG.vram_fallback_tier(4)["settings"]["cpu_offload"], True)
        self.assertIs(DG.vram_fallback_tier(16)["settings"]["cpu_offload"], False)
        for unknown in (None, True, "lots", float("nan"), float("inf"), -1, [8]):
            t = DG.vram_fallback_tier(unknown)   # type: ignore[arg-type]
            self.assertEqual((t["tier"], t["vram_gb"]), ("cpu_offload", None), unknown)
            self.assertIn("could not be read", t["message"])
        self.assertEqual(DG.vram_fallback_tier("8")["tier"], "reduced")
        self.assertEqual(DG.ace_flash_v044_cover_options({"vram_gb": 10})["vram"]["tier"], "reduced")


# ---------------------------------------------------------------------------------------------- Command Palette

CLIP_ACTIONS = ("act:audioRestoration", "act:clipStems6", "act:clipToHarmony", "act:clipReplacePart", "act:hypnoJam")

SETUP = """
P.load(['util.js', 'store.js', 'engine_job.js', 'song_parts.js', 'synth_sounds.js']);
HX.opHandlers = HX.opHandlers || {};
P.load(['slice_midi.js', 'stem_separate.js', 'layout_mode.js', 'ai_arranger.js', 'audio_restoration.js', 'command_palette.js']);
const toasts = [], calls = [];
HX.toast = (t) => toasts.push(t);
const REAL = { convert: typeof HX.sliceMidi.convertClip, stems: typeof HX.stemSeparate.separateClip,
  arranger: typeof (HX.aiArranger && HX.aiArranger.open), jam: typeof HX.openHypnoJam, find: typeof HX.findClip,
  restore: typeof (HX.restoration && HX.restoration.open) };
HX.sliceMidi.convertClip = async (t, c, mode) => { calls.push(['convert', t.id, c.id, mode]); };
HX.stemSeparate.separateClip = async (t, c, mode) => { if (c.id === 'bad') throw new Error('The file is gone.'); calls.push(['stems', t.id, c.id, mode]); };
HX.restoration.open = async (ctx) => { calls.push(['restore', ctx.track.id, ctx.clip.id]); };
HX.aiArranger.open = (mode) => { calls.push(['arranger', mode]); return true; };
HX.openHypnoJam = () => { calls.push(['jam']); };
HX.S.session = { tempo: 120, sampleRate: 48000, returns: [], master: { id: 'master' }, sig: [4, 4], locators: [], tracks: [
  { id: 'gtr', name: 'Guitar', kind: 'audio', clips: [{ id: 'a', name: 'Take', kind: 'audio', start: 0, len: 8 }, { id: 'bad', name: 'Lost', kind: 'audio', start: 8, len: 8 }] },
  { id: 'syn', name: 'Synth', kind: 'midi', clips: [{ id: 'm', name: 'Notes', kind: 'midi', start: 0, len: 8, notes: [] }] }] };
const IDS = %s;
const press = async (id, clip) => { HX.S.ui.clipId = clip; const n = calls.length, m = toasts.length; const ran = HX.commandPalette.run(id);
  await new Promise((r) => setTimeout(r, 0)); return { ran: ran !== false, calls: calls.slice(n), toasts: toasts.slice(m) }; };
""" % (list(CLIP_ACTIONS),)


class CommandPaletteClipActions(unittest.TestCase):
    def test_palette_parses(self) -> None:
        try:
            problems = _jscheck.parse({"command_palette.js": PALETTE})
        except _jscheck.Missing as e:
            self.skipTest(str(e))
        self.assertEqual(problems, [])

    def test_source_has_all_five_clip_actions_and_no_made_up_calls(self) -> None:
        js = PALETTE.read_text(encoding="utf-8")
        for action_id in ("act:audioRestoration", "act:clipStems6", "act:clipReplacePart", "act:hypnoJam"):
            self.assertEqual(js.count("'" + action_id + "'"), 1, action_id)
        for gone in ("HX.mcp", "HX.hypnojam", "HX.sliceClipToMidi", "open({ mode:",
                     "act:clipRestore", "act:clipSplitStems6", "act:clipAudioToMidi", "act:clipJamFromHere"):
            self.assertNotIn(gone, js, gone)
        self.assertIn("HX.restoration.open(ctx)", js)
        self.assertIn("HX.stemSeparate.separateClip(t, c, '6stem')", js)
        self.assertIn("HX.sliceMidi.convertClip(t, c, mode)", js)

    def test_each_clip_action_reaches_its_tool(self) -> None:
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const got = {};
  for (const id of IDS) got[id] = await press(id, 'a');
  const items = HX.commandPalette.buildItems();
  const ids = items.map((x) => x.id);
  out({ REAL, got, dupes: ids.filter((x, i) => ids.indexOf(x) !== i),
        found: HX.commandPalette.search('clip actions').map((x) => x.id).filter((x) => IDS.includes(x)).sort() });
});""")
        self.assertEqual(set(r["REAL"].values()), {"function"}, r["REAL"])
        want = {"act:audioRestoration": ["restore", "gtr", "a"], "act:clipStems6": ["stems", "gtr", "a", "6stem"],
                "act:clipToHarmony": ["convert", "gtr", "a", "harmony"], "act:clipReplacePart": ["arranger", "redo"],
                "act:hypnoJam": ["jam"]}
        self.assertEqual(r["got"], {k: {"ran": True, "calls": [v], "toasts": []} for k, v in want.items()})
        self.assertEqual(r["dupes"], [])
        self.assertEqual(r["found"], sorted(CLIP_ACTIONS))

    def test_clip_actions_without_an_audio_clip_say_so(self) -> None:
        r = _pagejs.run(self, SETUP + """
run(async () => {
  const got = [];
  for (const id of ['act:clipStems6', 'act:clipToHarmony']) for (const clip of [null, 'm', 'gone']) got.push(await press(id, clip));
  got.push(await press('act:clipStems4', 'bad'));
  got.push(await press('act:clipStems6', 'bad'));
  got.push(await press('act:clipReplacePart', null));
  got.push(await press('act:hypnoJam', null));
  out(got);
});""")
        self.assertEqual(len(r), 10)
        for one in r[:6]:
            self.assertEqual(one["calls"], [])
            self.assertEqual(len(one["toasts"]), 1)
            self.assertIn("Select an audio clip first", one["toasts"][0])
        self.assertEqual(r[6]["toasts"], ["The file is gone."])
        self.assertEqual(r[7], {"ran": True, "calls": [], "toasts": ["The file is gone."]})
        self.assertEqual(r[8]["calls"], [["arranger", "redo"]])      # needs no clip: works on the loop range
        self.assertEqual(r[9]["calls"], [["jam"]])

    def test_repeated_broken_rhythm_never_produces_negative_starts_or_zero_durations(self) -> None:
        for weird in ("K:C\nA<<<<<<B", "K:C\nA< <B", "K:C\nA<|<B", "K:C\nA>>>>>B"):
            res = abc_midi.score_to_midi_clips(weird)
            self.assertIs(res["ok"], True, weird)
            for clip in res["clips"]:
                for n in clip["notes"]:
                    self.assertGreaterEqual(n["start_beat"], 0.0, (weird, n))
                    self.assertGreater(n["duration_beats"], 0.0, (weird, n))

    def test_existing_clip_commands_and_restoration_stay(self) -> None:
        js = PALETTE.read_text(encoding="utf-8")
        for old in ("act:audioRestoration", "act:clipStems4", "act:clipStems6", "act:clipTo", "act:clipSlice",
                    "act:clipRemix", "act:hypnoJam"):
            self.assertIn("'" + old + "'", js, old)


class WikiClipActionsNote(unittest.TestCase):
    def test_wiki_mentions_clip_actions_and_audio_restoration(self) -> None:
        html = WIKI.read_text(encoding="utf-8")
        self.assertEqual(html.count("Clip Actions in the Command Palette"), 1)
        start = html.index("Clip Actions in the Command Palette")
        para = html[start:html.index("</p>", start)]
        for words in ("Audio Restoration", "Split Stems (6-Stem)", "Audio to MIDI", "Replace Part", "Jam From Here",
                      "ACE Music V1 Flash", "ABC-notation", "ACE Community License", "no Studio button"):
            self.assertIn(words, para, words)


if __name__ == "__main__":
    unittest.main()
