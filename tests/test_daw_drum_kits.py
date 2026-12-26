"""The drums a remix adds: the right kit for the style, and a kit that behaves like one."""
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.app import daw_drum_kits as K
from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_sounds as DS
from hypnomix.session import dubstep_synth_styles as DSS

SR = 48000
KICK, SNARE, CLAP, CLOSED, OPEN, TOM, CRASH, RIDE = 36, 38, 39, 42, 46, 41, 49, 51


def _note(pitch, start=0.0, vel=100):
    return dict(pitch=pitch, start=start, dur=0.25, vel=vel)


def _play(notes, kit, beats=4.0):
    return K.render(notes, int(beats * 0.5 * SR), SR, 120.0, kit)


def _centre(y):
    """Where the weight of a sound sits, in Hz."""
    m = np.asarray(y, dtype=float)
    m = m.mean(axis=1) if m.ndim > 1 else m
    p = np.abs(np.fft.rfft(m)) ** 2
    return float((p * np.fft.rfftfreq(len(m), 1.0 / SR)).sum() / p.sum())


def _rms(y):
    return float(np.sqrt(np.mean(np.square(y))))


class WhichKit(unittest.TestCase):
    def test_every_style_has_a_kit_that_exists(self):
        for genre, spec in DR.GENRE_PROFILES.items():
            for key, sub in spec["substyles"].items():
                self.assertIn(sub["drum_feel"], K.KIT_FOR_FEEL, f"{genre}/{key}")
                self.assertTrue(K.is_kit(K.kit_for(genre, sub["drum_feel"])), f"{genre}/{key}")
        for key, style in DSS.DUBSTEP_STYLES.items():
            self.assertIn(style.drum_kit, (None, *K.KIT_FOR_FEEL), key)          # None: the style adds no drums
        for kit in (*K.KIT_FOR_FEEL.values(), *K.KIT_FOR_GENRE_FEEL.values()):
            self.assertTrue(K.is_kit(kit), kit)
            self.assertTrue(K.kit_name(kit).endswith("Kit"), kit)

    def test_a_band_gets_a_played_kit_and_a_club_a_machine(self):
        self.assertEqual(K.kit_for("rock", "rock_backbeat"), "played-studio")
        self.assertEqual(K.kit_for("house", "four_on_the_floor"), "house")
        self.assertEqual(K.kit_for("astral_trance", "four_on_the_floor"), "trance")
        self.assertNotEqual(K.kit_for("dubstep", "heavy_brostep"), K.kit_for("jazz", "jazz_swing"))
        self.assertEqual(K.kit_for("something new", None), K.DEFAULT_KIT)

    def test_the_plan_names_the_kit_and_offers_it_first(self):
        for genre in ("rock", "dubstep", "house"):
            plan = DR._build_remix_plan({"genre": genre, "bars": 8})
            drums = next(t for t in plan["tracks"] if t["role"] == "drums")
            self.assertEqual(drums["drum_kit"], K.kit_for(genre, DR.GENRE_PROFILES[genre]["substyles"][plan["substyle"]]["drum_feel"]))
            self.assertEqual(drums["options"][0]["instrument"], "gen:drums:" + drums["drum_kit"])
            self.assertEqual(drums["options"][0]["label"], K.kit_name(drums["drum_kit"]))
        style = next(iter(DSS.DUBSTEP_STYLES))
        plan = DR._build_remix_plan({"genre": "dubstep", "dubstep_style": style})
        drums = next(t for t in plan["tracks"] if t["role"] == "drums")
        self.assertTrue(K.is_kit(drums["options"][0]["uri"].rsplit(":", 1)[-1]))


class HowItPlays(unittest.TestCase):
    kits = sorted({*K.KIT_FOR_FEEL.values(), *K.KIT_FOR_GENRE_FEEL.values()})

    def test_nothing_to_play_is_silence_of_the_right_length(self):
        for notes in ([], None, [_note(KICK, 99.0)], [_note(KICK, -1.0)]):
            y = _play(notes, "house")
            self.assertEqual(y.shape, (2 * SR, 2))
            self.assertEqual(float(np.abs(y).max()), 0.0)

    def test_each_drum_sounds_like_itself_in_every_kit(self):
        for kit in self.kits:
            one = {name: _play([_note(p, 0.0, 118)], kit) for name, p in
                   dict(kick=KICK, snare=SNARE, clap=CLAP, hat=CLOSED, open=OPEN, tom=TOM, crash=CRASH, ride=RIDE).items()}
            for name, y in one.items():
                self.assertTrue(np.isfinite(y).all() and 0.02 < np.abs(y).max() < 1.6, f"{kit} {name}")
            centre = {name: _centre(y) for name, y in one.items()}
            self.assertLess(centre["kick"], 200, kit)
            self.assertLess(centre["tom"], 400, f"{kit}: a tom is not a hat")
            self.assertGreater(centre["hat"], 4000, kit)
            self.assertGreater(centre["crash"], 1500, kit)
            # a clap is not the snare again: it has none of the drum's own pitch
            low = {n: _rms(K._band(one[n][:, 0], SR, None, 300.0)) / _rms(one[n]) for n in ("snare", "clap")}
            self.assertGreater(low["snare"], 4 * low["clap"], kit)
            # and a stroke starts at once, on its beat
            for name in ("kick", "snare", "hat"):
                m = np.abs(one[name]).max(axis=1)
                self.assertLess(int(np.argmax(m > 0.25 * m.max())) / SR, 0.006, f"{kit} {name}")

    def test_a_soft_stroke_is_quieter_and_on_a_played_kit_duller(self):
        for kit in ("played-studio", "played-dusty", "house"):
            soft, hard = _play([_note(SNARE, 0.0, 45)], kit), _play([_note(SNARE, 0.0, 122)], kit)
            self.assertLess(_rms(soft), 0.45 * _rms(hard), kit)
            self.assertLess(_centre(soft), _centre(hard), kit)

    def test_a_drummer_never_plays_the_same_stroke_twice_running_and_a_machine_does(self):
        half = SR // 2                                       # a beat at 120
        notes = [_note(CLOSED, float(b), 100) for b in range(8)]
        for kit, alike in (("played-tight", False), ("trap", True)):
            y = K.render(notes, 8 * half, SR, 120.0, kit)[:, 0]
            beats = [y[i * half:i * half + 2000] for i in range(1, 8)]
            for a, b in zip(beats, beats[1:]):
                same = float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))
                (self.assertGreater if alike else self.assertLess)(same, 0.99, kit)

    def test_a_closed_hat_stops_the_open_one(self):
        for kit in ("played-studio", "house"):
            ring = lambda y: _rms(y[int(0.40 * SR):int(0.48 * SR)])
            alone = ring(_play([_note(OPEN)], kit))
            stopped = ring(_play([_note(OPEN), _note(CLOSED, 0.4, 60)], kit))
            self.assertLess(stopped, 0.35 * alone, kit)

    def test_a_beat_leaves_the_low_end_of_the_next_kick_alone(self):
        fast = [_note(KICK, i * 0.25, 118) for i in range(16)]
        one = np.abs(_play([_note(KICK, 0.0, 118)], "played-studio")).max()
        self.assertLess(np.abs(_play(fast, "played-studio")).max(), 1.25 * one)

    def test_an_unknown_kit_or_key_still_plays(self):
        self.assertGreater(np.abs(_play([_note(KICK)], "no such kit")).max(), 0.1)
        self.assertGreater(np.abs(_play([_note(99)], "house")).max(), 0.01)


class AsAnInstrument(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        home = mock.patch.object(DS, "home", lambda: Path(self.dir.name))
        home.start()
        self.addCleanup(home.stop)

    @staticmethod
    def zones(data):
        """[(low key, high key, low velocity, high velocity, stops group)] of a SoundFont's instrument."""
        def chunk(tag):
            i = data.index(tag, data.index(b"pdta")) + 4
            return data[i + 4:i + 4 + struct.unpack("<I", data[i:i + 4])[0]]
        bags = [b[0] for b in struct.iter_unpack("<HH", chunk(b"ibag"))]
        gens = list(struct.iter_unpack("<HH", chunk(b"igen")))
        out = []
        for a, b in zip(bags, bags[1:]):
            zone = gens[a:b]
            assert zone[0][0] == 43 and zone[1][0] == 44 and zone[-1][0] == 53, "the order the format asks for"
            g = dict(zone)
            out.append((g[43] & 255, g[43] >> 8, g[44] & 255, g[44] >> 8, g[57]))
        return out

    def test_every_key_answers_every_velocity_once(self):
        for kit in ("played-vintage", "halftime"):
            info = DS.kit_file("gen:drums:" + kit)
            self.assertEqual((info["kit"], info["name"], info["instrument"]), (kit, K.kit_name(kit), DS.KIT_PLAYER))
            data = Path(info["path"]).read_bytes()
            self.assertLess(len(data), 6_000_000)
            zones = self.zones(data)
            for voice, keys in K.VOICE_KEYS.items():
                for key in keys:
                    ranges = sorted(z[2:4] for z in zones if z[0] == z[1] == key)
                    self.assertEqual([v for lo, hi in ranges for v in range(lo, hi + 1)], list(range(1, 128)), f"{kit} {voice}")
                    self.assertEqual({z[4] for z in zones if z[0] == key}, {1 if "hat" in voice else 0}, voice)

    def test_it_is_written_once_and_the_librarys_kits_stay_as_they_were(self):
        first = DS.kit_file("gen:drums:played-pop")["path"]
        stamp = os.stat(first).st_mtime_ns
        self.assertEqual(DS.kit_file("gen:drums:played-pop")["path"], first)
        self.assertEqual(os.stat(first).st_mtime_ns, stamp)
        self.assertNotEqual(DS.kit_file("gen:kit:house")["path"], DS.kit_file("gen:drums:house")["path"])

    def test_only_kits_that_exist(self):
        for bad in ("gen:drums:", "gen:drums:../../etc/x", "gen:drums:played-", "gen:drums:played-studio/..", "gen:kit:played-studio"):
            with self.assertRaises(ValueError, msg=bad):
                DS.kit_file(bad)


if __name__ == "__main__":
    unittest.main()
