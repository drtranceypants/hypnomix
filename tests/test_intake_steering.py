"""Round 2 of the Review intake: the recorded answers and kept taste traits steer the tools (hypnomix/workflow/intake.py and
the --intake hooks in balance / automix / master / vocallevel / tonal). Every mapping is small, reversible (the answer
"Balanced" / "Natural" or forgetting a trait gives the tool's own default back) and never moves past the person's range."""
import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import dawintake as IN
from hypnomix.ears import tonal
from hypnomix.workflow import intake as IK
from tests.test_review_intake import Home


def _intake(answers=None, anchors=None, lufs=None, d=None):
    return dict(answers=answers or {}, anchors=anchors or {}, targets=({"lufs": lufs} if lufs is not None else {}),
                **({"_dir": str(d)} if d else {}))


def _a(med, lo, hi):
    return dict(median=med, lo=lo, hi=hi)


class Mappings(unittest.TestCase):
    def test_vocal_level_offsets(self):
        self.assertEqual(IK.vocal_offset(_intake({"vocal": "tucked"})), -1.5)
        self.assertEqual(IK.vocal_offset(_intake({"vocal": "balanced"})), 0.0)
        self.assertEqual(IK.vocal_offset(_intake({"vocal": "upfront"})), 1.5)
        self.assertEqual(IK.vocal_offset({}), 0.0)
        self.assertEqual(IK.role_offsets(_intake({"vocal": "upfront"})), {"lead_vocal": 1.5})
        self.assertEqual(IK.role_offsets(_intake({"vocal": "balanced"})), {})

    def test_brightness_tilt_is_one_db_and_reversible(self):
        self.assertEqual(IK.tilt_for(_intake({"brightness": "bright"})), 1.0)
        self.assertEqual(IK.tilt_for(_intake({"brightness": "warm"})), -1.0)
        self.assertEqual(IK.tilt_for(_intake({"brightness": "neutral"})), 0.0)
        t = dict(name="x", eight=[dict(mean_db=-10.0, low_db=-12.0, high_db=-8.0) for _ in range(8)], third=[])
        up = tonal.tilt_target(t, 1.0)
        self.assertAlmostEqual(up["eight"][0]["mean_db"], -11.0)      # the lowest band 1 dB lower
        self.assertAlmostEqual(up["eight"][-1]["mean_db"], -9.0)      # the highest 1 dB higher
        self.assertLessEqual(max(abs(b["mean_db"] + 10) for b in up["eight"]), 1.0 + 1e-9)
        self.assertEqual(tonal.tilt_target(t, 0)["eight"], t["eight"])
        self.assertEqual(t["eight"][0]["mean_db"], -10.0)             # the original is untouched

    def test_tilted_target_file_only_when_there_is_a_tilt(self):
        with tempfile.TemporaryDirectory() as td:
            tf = Path(td) / "t.json"
            tf.write_text(json.dumps(dict(name="x", eight=[dict(mean_db=-10.0, low_db=-12.0, high_db=-8.0)] * 4, third=[])), encoding="utf-8")
            self.assertEqual(IK.tilted_target_file(_intake({"brightness": "neutral"}, d=td), str(tf)), str(tf))
            out = IK.tilted_target_file(_intake({"brightness": "bright"}, d=td), str(tf))
            self.assertNotEqual(out, str(tf))
            self.assertAlmostEqual(json.loads(Path(out).read_text(encoding="utf-8"))["eight"][-1]["mean_db"], -9.0)

    def test_anchor_moves_half_way_and_never_past_the_range(self):
        self.assertEqual(IK.toward_range(0.0, -6.0, -2.0), -1.0)      # outside: half-way to the nearest edge (-2), not to the median
        self.assertEqual(IK.toward_range(-3.0, -6.0, -2.0), -3.0)     # inside: untouched
        self.assertEqual(IK.toward_range(0.0, -30.0, -20.0, limit=3.0), -3.0)    # capped
        self.assertEqual(IK.toward_range(0.0, -0.2, -0.1, frac=1.0), -0.1)       # never past the edge

    def test_level_anchor_shifts_a_role_toward_the_persons_range(self):
        i = _intake(anchors={"level_vs_lead": {"drums": _a(-8.0, -10.0, -6.0)}})
        off = IK.role_offsets(i, {"drums": -2.0})
        self.assertEqual(off, {"drums": -2.0})                        # preset -2 against lead, range -10..-6: half-way = -4, a -2 shift
        self.assertEqual(IK.role_offsets(i, {"drums": -7.0}), {})     # already inside their range
        self.assertEqual(IK.role_offsets(_intake(), {"drums": -2.0}), {})   # no kept trait, no change

    def test_vocal_answer_and_anchor_add_up(self):
        i = _intake({"vocal": "upfront"}, anchors={"level_vs_lead": {"bass": _a(-8.0, -10.0, -6.0)}})
        off = IK.role_offsets(i, {"bass": -2.0})
        self.assertEqual(off["lead_vocal"], 1.5)
        self.assertEqual(off["bass"], -2.0)

    def test_upper_under_anchor(self):
        self.assertEqual(IK.upper_under(_intake(), 1.5), 1.5)
        i = _intake(anchors={"level_vs_lead": {"harmony": _a(-4.0, -5.0, -3.0)}})
        self.assertGreaterEqual(IK.upper_under(i, 1.5), 1.5)           # their harmonies sit 3-5 dB under: moves up, no more than 1 dB
        self.assertLessEqual(IK.upper_under(i, 1.5), 2.5)
        self.assertEqual(IK.upper_under(_intake(anchors={"level_vs_lead": {"harmony": _a(-1.5, -2.0, -1.0)}}), 1.5), 1.5)  # inside

    def test_pan_scale_toward_the_persons_width(self):
        self.assertEqual(IK.pan_scale(_intake(), "drums", 0.5), 1.0)
        wide = IK.pan_scale(_intake(anchors={"pan_width": {"keys/guitar/synth": _a(0.9, 0.8, 1.0)}}), "keys/guitar/synth", 0.4)
        self.assertGreater(wide, 1.0)
        self.assertLessEqual(0.4 * wide, 0.8 + 1e-9)                   # never past the edge of their range
        self.assertEqual(IK.pan_scale(_intake(anchors={"pan_width": {"drums": _a(0.4, 0.3, 0.5)}}), "drums", 0.4), 1.0)

    def test_lufs_target_from_intake(self):
        self.assertEqual(IK.lufs_target(_intake(lufs=-11.0), -14.0), -11.0)
        self.assertEqual(IK.lufs_target(_intake(), -14.0), -14.0)

    def test_load_reads_a_scan_folder(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(IK.load(td), {})
            (Path(td) / "intake.json").write_text(json.dumps(_intake({"vocal": "tucked"})), encoding="utf-8")
            self.assertEqual(IK.load(td)["answers"]["vocal"], "tucked")
            ns = argparse.Namespace(intake=td)
            self.assertEqual(IK.from_args(ns)["answers"]["vocal"], "tucked")


class ToolHooks(unittest.TestCase):
    def test_balance_cli_takes_intake(self):
        from hypnomix.engineer import balance
        import inspect
        self.assertIn("--intake", inspect.getsource(balance))
        for mod in ("automix", "master"):
            import importlib
            self.assertIn("--intake", inspect.getsource(importlib.import_module(f"hypnomix.engineer.{mod}")))
        from hypnomix.session import vocallevel
        self.assertIn("--intake", inspect.getsource(vocallevel))
        self.assertIn("--intake", inspect.getsource(tonal))

    def test_automix_nudges(self):
        from hypnomix.engineer import automix, roles
        self.assertEqual(automix.level_nudge(None, "drums"), 0.0)
        self.assertEqual(automix.pan_nudge(None, "kick"), 1.0)
        self.assertEqual(automix.reverb_nudge(None, "lead_vocal", -18.0), -18.0)
        self.assertEqual(automix.level_nudge(_intake({"vocal": "upfront"}), "lead_vocal"), 1.5)
        self.assertEqual(automix.level_nudge(_intake({"vocal": "tucked"}), "lead_vocal"), -1.5)
        d = roles.preset("kick")["level"] - roles.preset("lead_vocal")["level"]
        far = _intake(anchors={"level_vs_lead": {"drums": _a(d - 10, d - 11, d - 9)}})
        n = automix.level_nudge(far, "kick")
        self.assertLess(n, 0)
        self.assertGreaterEqual(n, -3.0)                                  # capped at 3 dB
        self.assertEqual(automix.level_nudge(_intake(anchors={"level_vs_lead": {"drums": _a(d, d - 1, d + 1)}}), "kick"), 0.0)
        r = automix.reverb_nudge(_intake(anchors={"reverb_send_db": {"lead": _a(-30.0, -32.0, -28.0)}}), "lead_vocal", -18.0)
        self.assertLess(r, -18.0)
        self.assertGreaterEqual(r, -21.0)


class Genre(Home):
    def test_suggestions(self):
        self.assertEqual(IN.genre_suggestion("Hip hop"), dict(loudness="loud", brightness="neutral"))
        self.assertEqual(IN.genre_suggestion("Country")["brightness"], "warm")
        self.assertEqual(IN.genre_suggestion("Trance")["loudness"], "loud")
        self.assertEqual(IN.genre_suggestion("zzz"), {})

    def test_genre_prefills_but_never_overrides(self):
        plain = IN.prefilled(None, "")
        self.assertIn("loudness", plain)
        a = IN.prefilled(None, "Country")
        self.assertEqual(a.get("brightness"), "warm")                  # a genre pre-fills

    def test_saved_answers_beat_the_genre(self):
        for n in range(4):
            IN.save("/x/song%d.als" % n, {"genre": "Country", "brightness": "bright", "loudness": "loud", "polish": "light"})
        a = IN.prefilled(None, "Country")
        self.assertEqual(a["brightness"], "bright")                    # the person's habit wins over the genre table


class Anchors(Home):
    def test_anchor_shape_has_median_lo_hi(self):
        p = IN.taste_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dict(traits=[
            dict(id="a", key="level_vs_lead", sub="harmony", value=-4.0, lo=-5.0, hi=-3.0),
            dict(id="b", key="lufs", value=-11.0, lo=-12.0, hi=-10.0),
            dict(id="c", key="pan_width", sub="drums", value=0.3, lo=0.2, hi=0.4)], kept={"c": False})), encoding="utf-8")
        an = IN.anchors()
        self.assertEqual(an["level_vs_lead"]["harmony"], dict(median=-4.0, lo=-5.0, hi=-3.0))
        self.assertEqual(an["lufs"], dict(median=-11.0, lo=-12.0, hi=-10.0))
        self.assertNotIn("pan_width", an)                               # unticked: dropped (the way back)

    def test_lufs_anchor_moves_target_at_most_two(self):
        self.assertEqual(IN.toward(-14.0, -9.0, lo=-10.0, hi=-8.0), -12.0)
        self.assertEqual(IN.toward(-14.0, -9.0, 2.0, -10.0, -8.0), -12.0)
        self.assertEqual(IN.toward(-9.0, -9.0, 2.0, -10.0, -8.0), -9.0)


class ProjectTaste(unittest.TestCase):
    def test_reaper_project_taste(self):
        import soundfile as sf
        import numpy as np
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            sf.write(str(td / "a.wav"), np.zeros(4410, dtype="float32"), 44100)

            def tr(name, vol, pan, fx=""):
                return (f'  <TRACK\n    NAME "{name}"\n    VOLPAN {vol} {pan} -1 -1 1\n    MUTESOLO 0 0 0\n    ISBUS 0 0\n'
                        f'    NCHAN 2\n{fx}    <ITEM\n      POSITION 0\n      LENGTH 0.1\n      <SOURCE WAVE\n        FILE "a.wav"\n      >\n    >\n  >\n')
            fx = '    <FXCHAIN\n      <VST "VST: ReaVerbate (Cockos)" reverbate.dll 0 "" 0<00> ""\n      >\n    >\n'
            rpp = ('<REAPER_PROJECT 0.1 "7.86/macOS-arm64" 1700000000\n  TEMPO 100 4 4\n  SAMPLERATE 44100 0 0\n'
                   + tr("Lead Vocal", 1.0, 0.0, fx) + tr("Harmony 1", 0.5, -0.6) + tr("Drums", 0.7, 0.0) + tr("Bass", 0.5, 0.0) + '>\n')
            (td / "S.rpp").write_text(rpp, encoding="utf-8")
            s = IN.taste_song_from_project(td / "S.rpp")
            self.assertFalse(s.get("skipped"), s)
            self.assertEqual(s["song"], "S")
            self.assertAlmostEqual(s["level_vs_lead"]["harmony"], -6.0, delta=0.2)
            self.assertAlmostEqual(s["pan_width"]["harmony"], 0.6, places=2)
            self.assertEqual(s["insert_reverb"]["lead"], 1.0)
            from hypnomix.workflow import taste
            self.assertTrue(taste.across([s]))

    def test_project_without_a_lead_is_skipped_plainly(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "S.rpp").write_text('<REAPER_PROJECT 0.1 "7" 1\n  TEMPO 100 4 4\n>\n', encoding="utf-8")
            self.assertIn("lead", IN.taste_song_from_project(Path(td) / "S.rpp")["skipped"])


if __name__ == "__main__":
    unittest.main()
