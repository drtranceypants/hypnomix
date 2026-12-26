"""A new or resized MIDI clip lasts the bars it was asked for, also in a song whose tempo changes
(app/daw_midi_clip_length.py, and its use by Engine._fit_midi_clip, _rpc_send and _rpc_send_batch in app/daw.py).

The audio engine turns the time of a clip into beats at the tempo of the song's start: the end that is sent is moved so the
beats come out right. Every expected number below was worked out by hand (quarter notes, seconds)."""
import json
import math
import unittest
from unittest import mock

from hypnomix.app import daw as DW
from hypnomix.app import daw_midi_clip_length as MCL

RATE = 48000
FOUR_FOUR = [{"bbt": {"bar": 1}, "noteValue": 4, "divisionsPerBar": 4}]


def point(quarters, seconds, bpm, ramp_to=None):
    p = {"quarters": quarters, "time": seconds, "bpm": bpm, "quarterBpm": bpm, "sample": int(round(seconds * RATE))}
    if ramp_to:
        p.update(ramped=True, bpmEnd=ramp_to)
    return p


def tmap(*tempos, meters=None):
    return {"tempos": list(tempos), "meters": meters or FOUR_FOUR}


# 120 quarters a minute for 8 quarters (4 s), then half as fast
SLOWS_DOWN = tmap(point(0, 0.0, 120), point(8, 4.0, 60))
# 120, then twice as fast
SPEEDS_UP = tmap(point(0, 0.0, 120), point(8, 4.0, 240))
STEADY = tmap(point(0, 0.0, 120))
STEADY_TWICE = tmap(point(0, 0.0, 120), point(8, 4.0, 120))
# a ramp from 120 to 240 over 8 quarters (4 * ln 2 seconds), then 240
RAMP_END = 4.0 * math.log(2.0)
RAMPS_UP = tmap(point(0, 0.0, 120, ramp_to=240), point(8, RAMP_END, 240))


def bars(sb, sbeat, eb, ebeat, **more):
    return {"startBar": sb, "startBeat": sbeat, "endBar": eb, "endBeat": ebeat, **more}


def quarters_of(args, whole=4.0):
    """The end of a request in quarters, in 4/4."""
    return (args["endBar"] - 1) * whole + (args["endBeat"] - 1.0)


class OneTempoChangesNothing(unittest.TestCase):
    def test_a_song_with_one_tempo_gives_none(self):
        self.assertIsNone(MCL.fitted(bars(5, 1, 9, 1), STEADY))

    def test_two_points_at_the_same_tempo_give_none(self):
        self.assertIsNone(MCL.fitted(bars(5, 1, 9, 1), STEADY_TWICE))

    def test_samples_in_a_steady_song_give_none(self):
        self.assertIsNone(MCL.fitted({"startSample": 0, "endSample": 96000}, STEADY))


class AfterATempoChange(unittest.TestCase):
    def test_a_slower_part_moves_the_end_so_the_clip_lasts_its_bars(self):
        # bar 5 to bar 9 is 16 quarters; the engine counts them from time 0 (8 quarters in 4 s, 8 more in 8 s)
        out = MCL.fitted(bars(5, 1, 9, 1), SLOWS_DOWN)
        self.assertEqual((out["endBar"], out["endBeat"]), (8, 1.0))
        self.assertEqual((out["startBar"], out["startBeat"]), (5, 1))

    def test_a_faster_part_moves_the_end_later(self):
        out = MCL.fitted(bars(5, 1, 9, 1), SPEEDS_UP)
        self.assertEqual((out["endBar"], out["endBeat"]), (11, 1.0))

    def test_a_clip_before_the_change_keeps_its_end(self):
        out = MCL.fitted(bars(1, 1, 2, 1), SLOWS_DOWN)
        self.assertEqual((out["endBar"], out["endBeat"]), (2, 1.0))

    def test_a_clip_that_starts_on_the_beat_of_a_bar_in_the_middle(self):
        out = MCL.fitted(bars(5, 3, 7, 3), SLOWS_DOWN)        # 8 quarters from quarter 18
        # the start is at second 14; 8 quarters counted from 0 take 4 s: the end is at second 18, quarter 22
        self.assertEqual((out["endBar"], out["endBeat"]), (6, 3.0))

    def test_the_other_arguments_are_kept_and_the_request_is_not_changed(self):
        asked = bars(5, 1, 9, 1, trackId="7", name="x")
        before = json.dumps(asked, sort_keys=True)
        out = MCL.fitted(asked, SLOWS_DOWN)
        self.assertEqual((out["trackId"], out["name"]), ("7", "x"))
        self.assertEqual(json.dumps(asked, sort_keys=True), before)
        self.assertIsNot(out, asked)

    def test_numbers_as_text_count(self):
        out = MCL.fitted(bars("5", "1", "9", "1"), SLOWS_DOWN)
        self.assertEqual((out["endBar"], out["endBeat"]), (8, 1.0))


class WithARamp(unittest.TestCase):
    def test_a_clip_after_a_ramp(self):
        # asked: 8 quarters from quarter 8; the engine counts them as time from 0: the ramp takes 4 ln 2 s
        out = MCL.fitted(bars(3, 1, 5, 1), RAMPS_UP)
        want = 8.0 + 4.0 * RAMP_END                       # then 240 quarters a minute
        self.assertAlmostEqual(quarters_of(out), want, delta=1e-3)

    def test_a_clip_inside_a_ramp_is_a_little_longer_than_asked_in_time(self):
        out = MCL.fitted(bars(1, 1, 3, 1), RAMPS_UP)
        self.assertAlmostEqual(quarters_of(out), 8.0, delta=1e-3)        # it starts at 0: nothing to move

    def test_a_ramp_that_ends_where_it_starts_is_a_steady_tempo_after_all(self):
        flat = tmap(point(0, 0.0, 120, ramp_to=120), point(8, 4.0, 120))
        out = MCL.fitted(bars(3, 1, 5, 1), flat)
        self.assertEqual((out["endBar"], out["endBeat"]), (5, 1.0))


class OtherTimeSignatures(unittest.TestCase):
    def test_three_four_after_a_tempo_change(self):
        meters = [{"bbt": {"bar": 1}, "noteValue": 4, "divisionsPerBar": 4},
                  {"bbt": {"bar": 3}, "noteValue": 4, "divisionsPerBar": 3}]
        m = tmap(point(0, 0.0, 120), point(8, 4.0, 60), meters=meters)
        # bar 4 starts at quarter 11, bar 6 at 17: two bars of 3 quarters
        out = MCL.fitted(bars(4, 1, 6, 1), m)
        self.assertEqual((out["endBar"], out["endBeat"]), (5, 1.0))

    def test_six_eight_is_three_quarters_a_bar(self):
        meters = [{"bbt": {"bar": 1}, "noteValue": 8, "divisionsPerBar": 6}]
        m = tmap(point(0, 0.0, 120), point(6, 3.0, 60), meters=meters)    # the change at bar 3
        out = MCL.fitted(bars(3, 1, 5, 1), m)         # 6 quarters from quarter 6 (second 3)
        # 6 quarters counted from 0 take 3 s: the end is at second 6, quarter 9, which is the start of bar 4
        self.assertEqual((out["endBar"], out["endBeat"]), (4, 1.0))

    def test_a_beat_in_a_bar_of_eighths_counts_half_a_quarter(self):
        meters = [{"bbt": {"bar": 1}, "noteValue": 8, "divisionsPerBar": 6}]
        r = MCL.Ruler(tmap(point(0, 0.0, 120), meters=meters))
        self.assertEqual(r.at(1, 3.0), 1.0)           # the third eighth
        self.assertEqual(r.at(2, 1.0), 3.0)           # a bar is 3 quarters
        self.assertEqual(r.bbt(4.0), (2, 3.0))


class InSamples(unittest.TestCase):
    def test_the_end_sample_is_moved_like_the_end_bar(self):
        # quarter 16 is second 12 (576000); 16 quarters counted from 0 last 12 s
        out = MCL.fitted({"startSample": 576000, "endSample": 1344000}, SLOWS_DOWN)
        self.assertEqual(out["endSample"], 1152000)
        self.assertIsInstance(out["endSample"], int)
        self.assertEqual(out["startSample"], 576000)

    def test_a_clip_that_starts_at_zero_is_not_moved(self):
        out = MCL.fitted({"startSample": 0, "endSample": 16 * RATE}, SLOWS_DOWN)
        self.assertEqual(out["endSample"], 16 * RATE)

    def test_the_rate_is_read_from_the_tempo_list(self):
        self.assertEqual(MCL.Ruler(SLOWS_DOWN).rate(), RATE)
        self.assertIsNone(MCL.Ruler(STEADY).rate())

    def test_without_a_rate_nothing_is_moved(self):
        no_rate = tmap(point(0, 0.0, 120), {**point(8, 4.0, 60), "sample": 0})
        self.assertIsNone(MCL.fitted({"startSample": 0, "endSample": 1000}, no_rate))


class OddRequestsNeverRaise(unittest.TestCase):
    ODD = [
        {}, {"startBar": 1}, {"startBar": None, "startBeat": 1, "endBar": 2, "endBeat": 1},
        bars("x", 1, 2, 1), bars(1, 1, float("nan"), 1), bars(1, 1, float("inf"), 1),
        bars(5, 1, 5, 1), bars(9, 1, 5, 1), bars(-3, 1, 2, 1),
        {"startSample": 100, "endSample": 100}, {"startSample": 500, "endSample": 100},
        {"startSample": -5, "endSample": 100}, {"startSample": "a", "endSample": 5},
        {"startSample": float("nan"), "endSample": 1000}, {"startSample": 0},
        {"startBar": [1], "startBeat": {}, "endBar": (2,), "endBeat": 1},
    ]

    def test_none_of_them_raises_and_none_is_moved(self):
        for args in self.ODD:
            with self.subTest(args=args):
                self.assertIsNone(MCL.fitted(args, SLOWS_DOWN))

    def test_a_tempo_map_that_is_not_one_gives_none(self):
        bad = [None, {}, [], "text", 5, {"tempos": []}, {"tempos": [{"quarters": 0}]},
               {"tempos": SLOWS_DOWN["tempos"], "meters": []}, {"tempos": SLOWS_DOWN["tempos"]},
               tmap(point(0, 0.0, 0.0)), tmap(point(0, 0.0, -60)),
               {"tempos": SLOWS_DOWN["tempos"], "meters": [{"bbt": {"bar": 1}, "noteValue": 4, "divisionsPerBar": 0}]}]
        for m in bad:
            with self.subTest(tempo_map=m):
                self.assertIsNone(MCL.fitted(bars(5, 1, 9, 1), m))

    def test_a_request_that_is_not_a_dict_gives_none_or_a_clear_error_never_a_crash_in_the_ruler(self):
        self.assertIsNone(MCL.fitted({}, None))

    def test_the_ruler_refuses_a_map_it_cannot_use(self):
        with self.assertRaises(ValueError):
            MCL.Ruler(tmap(point(0, 0.0, 0.0)))


class FakeEngine:
    """The engine's tempo_get_map, region_get_info and the clip tools: remembers what reached it."""

    def __init__(self, tempo_map, region_type="midi", map_fails=False):
        self.tempo_map, self.region_type, self.map_fails, self.log = tempo_map, region_type, map_fails, []

    def post(self, url, payload, timeout=None):
        m = json.loads(payload) if isinstance(payload, (bytes, str)) else payload
        name, args = m["params"]["name"], m["params"].get("arguments") or {}
        self.log.append((name, args))
        if name == "tempo_get_map":
            if self.map_fails:
                return 200, json.dumps({"jsonrpc": "2.0", "id": m.get("id"), "result": {"isError": True, "content": []}}).encode()
            ok = self.tempo_map
        elif name == "region_get_info":
            ok = {"type": self.region_type}
        else:
            ok = {}
        body = {"content": [{"type": "text", "text": json.dumps(ok)}], "structuredContent": ok}
        return 200, json.dumps({"jsonrpc": "2.0", "id": m.get("id"), "result": body}).encode()

    def sent(self, name):
        return [a for n, a in self.log if n == name]


def message(name, args, ident=1):
    return {"jsonrpc": "2.0", "id": ident, "method": "tools/call", "params": {"name": name, "arguments": args}}


class TheProxyCorrectsTheRequest(unittest.TestCase):
    def setUp(self):
        self.eng = DW.Engine()
        self.eng.mode, self.eng.state, self.eng.port = "engine", "running", 49123
        self.fake = FakeEngine(SLOWS_DOWN)
        p = mock.patch.object(DW, "post_json", side_effect=self.fake.post)
        p.start()
        self.addCleanup(p.stop)

    def send(self, payload):
        return self.eng._rpc_send(self.eng.url(), payload, 8.0, 0)

    def test_a_new_clip_gets_the_corrected_end(self):
        code, _ = self.send(message("midi_region_add_bbt", bars(5, 1, 9, 1, trackId="3")))
        self.assertEqual(code, 200)
        (args,) = self.fake.sent("midi_region_add_bbt")
        self.assertEqual((args["endBar"], args["endBeat"], args["trackId"]), (8, 1.0, "3"))

    def test_the_four_tools_that_make_a_clip_are_all_corrected(self):
        for name in MCL.NEW:
            with self.subTest(tool=name):
                args = bars(5, 1, 9, 1) if name.endswith("bbt") else {"startSample": 576000, "endSample": 1344000}
                self.send(message(name, args))
                sent = self.fake.sent(name)[-1]
                if name.endswith("bbt"):
                    self.assertEqual(sent["endBar"], 8)
                else:
                    self.assertEqual(sent["endSample"], 1152000)

    def test_a_resized_midi_clip_is_corrected(self):
        self.send(message("region_resize_bbt", bars(5, 1, 9, 1, regionId="12")))
        (args,) = self.fake.sent("region_resize_bbt")
        self.assertEqual(args["endBar"], 8)
        self.assertEqual(self.fake.sent("region_get_info"), [{"regionId": "12"}])

    def test_a_resized_audio_clip_goes_as_it_is(self):
        self.fake.region_type = "audio"
        self.send(message("region_resize_bbt", bars(5, 1, 9, 1, regionId="12")))
        self.assertEqual(self.fake.sent("region_resize_bbt"), [bars(5, 1, 9, 1, regionId="12")])
        self.assertEqual(self.fake.sent("tempo_get_map"), [])

    def test_in_a_steady_song_the_request_goes_as_it_is(self):
        self.fake.tempo_map = STEADY
        self.send(message("midi_region_add_bbt", bars(5, 1, 9, 1)))
        self.assertEqual(self.fake.sent("midi_region_add_bbt"), [bars(5, 1, 9, 1)])

    def test_when_the_tempo_cannot_be_read_the_request_goes_as_it_is(self):
        self.fake.map_fails = True
        self.send(message("midi_region_add_bbt", bars(5, 1, 9, 1)))
        self.assertEqual(self.fake.sent("midi_region_add_bbt"), [bars(5, 1, 9, 1)])

    def test_other_tools_do_not_cost_a_read_of_the_tempo(self):
        self.send(message("tracks_list", {}))
        self.send(message("region_move", {"regionId": "1"}))
        self.assertEqual(self.fake.sent("tempo_get_map"), [])

    def test_arguments_that_are_not_an_object_go_as_they_are(self):
        self.send(message("midi_region_add_bbt", ["a"]))
        self.assertEqual(self.fake.sent("midi_region_add_bbt"), [["a"]])
        self.assertEqual(self.fake.sent("tempo_get_map"), [])

    def test_a_request_with_odd_numbers_goes_as_it_is(self):
        odd = {"startBar": "x", "startBeat": None, "endBar": 3}
        self.send(message("midi_region_add_bbt", odd))
        self.assertEqual(self.fake.sent("midi_region_add_bbt"), [odd])

    def test_the_form_of_the_message_is_kept(self):
        fit = self.eng._fit_midi_clip
        url = self.eng.url()
        asked = message("midi_region_add_bbt", bars(5, 1, 9, 1))
        as_dict = fit(url, asked)
        self.assertIsInstance(as_dict, dict)
        self.assertEqual(as_dict["params"]["arguments"]["endBar"], 8)
        self.assertEqual(asked["params"]["arguments"]["endBar"], 9)       # the caller's message is untouched
        as_bytes = fit(url, json.dumps(asked).encode())
        self.assertIsInstance(as_bytes, bytes)
        self.assertEqual(json.loads(as_bytes)["params"]["arguments"]["endBar"], 8)
        as_text = fit(url, json.dumps(asked))
        self.assertIsInstance(as_text, str)
        self.assertEqual(json.loads(as_text)["params"]["arguments"]["endBar"], 8)

    def test_text_that_is_not_json_goes_as_it_is(self):
        self.assertEqual(self.eng._fit_midi_clip(self.eng.url(), "region {not json"), "region {not json")
        self.assertEqual(self.eng._fit_midi_clip(self.eng.url(), b"region"), b"region")
        self.assertEqual(self.eng._fit_midi_clip(self.eng.url(), json.dumps({"params": "region"})),
                         json.dumps({"params": "region"}))

    def test_a_message_without_the_word_region_is_not_even_parsed(self):
        with mock.patch.object(DW.json, "loads", side_effect=AssertionError("parsed")):
            self.assertEqual(self.eng._fit_midi_clip(self.eng.url(), b'{"params": {}}'), b'{"params": {}}')
            self.assertEqual(self.eng._fit_midi_clip(self.eng.url(), '{"params": {}}'), '{"params": {}}')


class InABatch(unittest.TestCase):
    def setUp(self):
        self.eng = DW.Engine()
        self.eng.mode, self.eng.state, self.eng.port = "engine", "running", 49123
        self.fake = FakeEngine(SLOWS_DOWN)
        p = mock.patch.object(DW, "post_json", side_effect=self.fake.post)
        p.start()
        self.addCleanup(p.stop)

    def test_every_clip_in_a_batch_is_corrected_and_the_rest_goes_on(self):
        batch = [message("midi_region_add_bbt", bars(5, 1, 9, 1), 1),
                 message("tracks_list", {}, 2),
                 message("midi_region_add_bbt", bars(1, 1, 2, 1), 3),
                 message("midi_region_add_samples", {"startSample": 576000, "endSample": 1344000}, 4)]
        code, raw = self.eng._rpc_send(self.eng.url(), batch, 8.0, 0)
        self.assertEqual(code, 200)
        self.assertEqual([r["id"] for r in json.loads(raw)], [1, 2, 3, 4])
        bbt = self.fake.sent("midi_region_add_bbt")
        self.assertEqual([a["endBar"] for a in bbt], [8, 2])
        self.assertEqual(self.fake.sent("midi_region_add_samples")[0]["endSample"], 1152000)
        self.assertEqual(batch[0]["params"]["arguments"]["endBar"], 9)        # the caller's list is untouched

    def test_a_batch_sent_as_text_is_corrected_too(self):
        batch = [message("midi_region_add_bbt", bars(5, 1, 9, 1), 1)]
        self.eng._rpc_send(self.eng.url(), json.dumps(batch).encode(), 8.0, 0)
        self.assertEqual(self.fake.sent("midi_region_add_bbt")[0]["endBar"], 8)

    def test_a_batch_in_a_steady_song_goes_as_it_is(self):
        self.fake.tempo_map = STEADY
        batch = [message("midi_region_add_bbt", bars(5, 1, 9, 1), 1), message("region_resize_bbt", bars(5, 1, 9, 1, regionId="3"), 2)]
        self.eng._rpc_send(self.eng.url(), batch, 8.0, 0)
        self.assertEqual([a["endBar"] for a in self.fake.sent("midi_region_add_bbt") + self.fake.sent("region_resize_bbt")], [9, 9])

    def test_an_odd_item_in_a_batch_does_not_stop_the_others(self):
        batch = [message("midi_region_add_bbt", {"startBar": "x"}, 1), message("midi_region_add_bbt", bars(5, 1, 9, 1), 2)]
        code, _ = self.eng._rpc_send(self.eng.url(), batch, 8.0, 0)
        self.assertEqual(code, 200)
        self.assertEqual(self.fake.sent("midi_region_add_bbt")[1]["endBar"], 8)


if __name__ == "__main__":
    unittest.main()
