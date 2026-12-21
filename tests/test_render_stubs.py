"""A plug-in the headless engine loaded switched off (a blocklisted or watchdog-bypassed stub) does nothing in a render.
The app must say so, name each one, and say when it could not check; the Release Gate and the Remix self-check carry the
list; a sampler whose filter is Off under cutoff automation is flagged. Everything runs on fake engine answers."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import render_stubs as RS


def _engine_answers(blocklist=None, bypassed=None, tracks=None, infos=None, descs=None, autos=None, missing=(), fail=()):
    """call(tool, args) with canned answers; `missing` tools raise as an engine without them would, `fail` too."""
    def call(tool, args):
        if tool in missing:
            raise RuntimeError(f"unknown tool {tool}")
        if tool in fail:
            raise RuntimeError(f"{tool} failed")
        if tool == "plugin_blocklist":
            return {"ok": True, "action": "list", "entries": list(blocklist or [])}
        if tool == "plugin_scan_status":
            return {"scanning": False, "failed": [], "bypassed": list(bypassed or [])}
        if tool == "tracks_list":
            return {"tracks": list(tracks or [])}
        if tool == "track_get_info":
            return dict((infos or {})[args["id"]])
        if tool == "plugin_get_description":
            return dict((descs or {})[(args["id"], args["pluginIndex"])])
        if tool == "automation_list":
            return dict((autos or {}).get(args["track_id"], {"controls": []}))
        raise AssertionError(tool)
    return call


TRACKS = [
    {"id": "1", "name": "Vocal Bus", "isBus": True},
    {"id": "2", "name": "Lead Vocal"},
    {"id": "3", "name": "Old Guitar"},
    {"id": "9", "name": "Master", "isMaster": True},
]
# shaped like engine 0.6.1: track_get_info lists no uniqueId; plugin_get_description holds it under "plugin"
INFOS = {
    "1": {"name": "Vocal Bus", "plugins": [{"index": 0, "name": "ACE EQ", "displayName": "ACE EQ", "enabled": False},
                                           {"index": 1, "name": "ACE Compressor", "displayName": "ACE Compressor"}]},
    "2": {"name": "Lead Vocal", "plugins": [{"index": 0, "name": "Hypnomix Utility", "displayName": "Hypnomix Utility"}]},
    "3": {"name": "Old Guitar", "mute": True, "plugins": [{"index": 0, "name": "ACE EQ", "displayName": "ACE EQ"}]},
    "9": {"name": "Master", "isMaster": True, "plugins": [{"index": 0, "name": "Master Limiter",
                                                           "displayName": "Master Limiter"}]},
}
DESCS = {(t, i): {"plugin": {"index": i, "name": n, "uniqueId": u}, "parameters": []} for t, i, n, u in (
    ("1", 0, "ACE EQ", "urn:ace:eq"), ("1", 1, "ACE Compressor", "urn:ace:comp"), ("2", 0, "Hypnomix Utility", "urn:hx:util"),
    ("3", 0, "ACE EQ", "urn:ace:eq"), ("9", 0, "Master Limiter", "vst3:mlim"))}
BLOCK = [{"id": "urn:ace:eq", "reason": "Hung the audio thread (watchdog)"},
         {"id": "vst3:mlim", "reason": "Crashed engine during previous load"}]


class StubsOnTheRenderPath(unittest.TestCase):
    def test_each_stub_on_the_path_is_named_with_its_track_and_why(self):
        r = RS.check_render_stubs(_engine_answers(blocklist=BLOCK, tracks=TRACKS, infos=INFOS, descs=DESCS))
        self.assertTrue(r["checked"], r)
        self.assertEqual(sorted(RS.stub_names(r)), ["ACE EQ on Vocal Bus", "Master Limiter on Master"])
        msg = r["message"]
        self.assertIn("2 plug-ins did nothing in this render (loaded switched off)", msg)
        self.assertIn("ACE EQ on Vocal Bus (it froze the audio earlier)", msg)
        self.assertIn("Master Limiter on Master (it crashed HypnoDAW when it was loaded before)", msg)

    def test_a_blocklist_entry_is_matched_by_the_unique_id_the_description_holds(self):
        # the blocklist names only an id, and the track's plug-in list has none: without plugin_get_description no
        # blocklisted plug-in could ever be found
        r = RS.check_render_stubs(_engine_answers(blocklist=[BLOCK[0]], tracks=TRACKS, infos=INFOS, descs=DESCS))
        self.assertEqual(RS.stub_names(r), ["ACE EQ on Vocal Bus"])

    def test_a_description_that_fails_is_said_and_name_matches_still_work(self):
        r = RS.check_render_stubs(_engine_answers(
            blocklist=[BLOCK[0]], bypassed=[{"id": "urn:ace:comp", "name": "ACE Compressor", "reason": "stalled"}],
            tracks=TRACKS, infos=INFOS, fail=("plugin_get_description",)))
        self.assertTrue(r["checked"])
        self.assertEqual(RS.stub_names(r), ["ACE Compressor on Vocal Bus"])
        self.assertIn("Only part of the plug-in check could be made", r["message"])

    def test_a_muted_track_is_not_on_the_render_path(self):
        r = RS.check_render_stubs(_engine_answers(blocklist=BLOCK, tracks=TRACKS, infos=INFOS, descs=DESCS))
        self.assertFalse(any("Old Guitar" in n for n in RS.stub_names(r)))

    def test_a_watchdog_bypassed_plugin_counts_too(self):
        r = RS.check_render_stubs(_engine_answers(
            bypassed=[{"id": "urn:ace:comp", "name": "ACE Compressor", "reason": "Process call stalled"}],
            tracks=TRACKS, infos=INFOS, descs=DESCS))
        self.assertEqual(RS.stub_names(r), ["ACE Compressor on Vocal Bus"])

    def test_nothing_held_off_says_nothing(self):
        r = RS.check_render_stubs(_engine_answers(tracks=TRACKS, infos=INFOS, descs=DESCS))
        self.assertTrue(r["checked"])
        self.assertEqual((r["stubs"], r["message"]), ([], ""))
        self.assertEqual(RS.render_report_lines(r), [])

    def test_a_blocklisted_plugin_that_is_not_in_the_session_is_not_a_warning(self):
        r = RS.check_render_stubs(_engine_answers(blocklist=[{"id": "au:somebody-else", "reason": "crash"}],
                                                  tracks=TRACKS, infos=INFOS, descs=DESCS))
        self.assertEqual(r["stubs"], [])

    def test_an_engine_without_the_tools_says_the_check_could_not_be_made(self):
        r = RS.check_render_stubs(_engine_answers(missing=("plugin_blocklist", "plugin_scan_status")))
        self.assertFalse(r["checked"])
        self.assertIn("Could not check whether any plug-in loaded switched off", r["message"])
        self.assertEqual(RS.render_report_lines(r), [r["message"]])

    def test_a_failing_track_read_says_so_too(self):
        r = RS.check_render_stubs(_engine_answers(blocklist=BLOCK, fail=("tracks_list",)))
        self.assertFalse(r["checked"])
        self.assertIn("Could not check", r["message"])

    def test_one_of_two_tools_missing_still_checks_and_says_it_was_partial(self):
        r = RS.check_render_stubs(_engine_answers(blocklist=BLOCK, tracks=TRACKS, infos=INFOS, descs=DESCS,
                                                  missing=("plugin_scan_status",)))
        self.assertTrue(r["checked"])
        self.assertIn("ACE EQ on Vocal Bus", r["message"])
        self.assertIn("Only part of the plug-in check could be made", r["message"])


class TheRenderEntryPointsReportThem(unittest.TestCase):
    def test_measure_render_result_carries_the_warning(self):
        from hypnomix.app import daw_measure_render as DMR
        from tests.test_feat_render_measure_and_routes import _FakeExportEngine, _sine

        s = _sine(440.0, 2.0, sr=48000, amp=0.25)
        eng = _FakeExportEngine(np.column_stack([s, s]), sr=48000, bpm=120.0)
        answers = _engine_answers(blocklist=BLOCK, tracks=TRACKS, infos=INFOS, descs=DESCS)
        real_call = eng.call

        def call(method, params=None, timeout=None):
            name = (params or {}).get("name")
            if name in ("plugin_blocklist", "plugin_scan_status", "tracks_list", "track_get_info", "plugin_get_description"):
                sc = answers(name, (params or {}).get("arguments") or {})
                return {"structuredContent": sc, "content": [{"type": "text", "text": json.dumps(sc)}]}
            return real_call(method, params, timeout)
        eng.call = call
        code, res = DMR.render_and_measure({"start_sec": 0.0, "end_sec": 1.0}, engine=eng)
        self.assertEqual(code, 200, res)
        self.assertEqual(len(res["render_warnings"]), 1)
        self.assertIn("ACE EQ on Vocal Bus", res["render_warnings"][0])

    def test_scan_report_lines_name_the_stubs_and_survive_a_broken_engine(self):
        from hypnomix.app import dawreview as DRV

        class Eng:
            def __init__(self, answers):
                self.answers = answers

            def call(self, method, params, timeout=None):
                sc = self.answers(params["name"], params.get("arguments") or {})
                return {"structuredContent": sc}
        rep = DRV.render_stub_report(Eng(_engine_answers(blocklist=BLOCK, tracks=TRACKS, infos=INFOS, descs=DESCS)))
        self.assertEqual(sorted(rep["stubs"]), ["ACE EQ on Vocal Bus", "Master Limiter on Master"])
        self.assertEqual(len(rep["lines"]), 1)
        broken = DRV.render_stub_report(Eng(_engine_answers(missing=("plugin_blocklist", "plugin_scan_status"))))
        self.assertEqual(len(broken["lines"]), 1)
        self.assertIn("Could not check", broken["lines"][0])


class TheReleaseGateFlagsThem(unittest.TestCase):
    def _wav(self, d):
        t = np.arange(48000 * 3) / 48000
        x = 0.2 * np.sin(2 * np.pi * 220 * t)
        p = Path(d) / "m.wav"
        sf.write(str(p), np.stack([x, x], 1).astype("float32"), 48000, subtype="FLOAT")
        return p

    def test_a_stub_list_adds_one_finding_and_leaves_the_verdict(self):
        from hypnomix.ears.release_gate import evaluate_audio_release_gate as gate
        with tempfile.TemporaryDirectory() as d:
            p = self._wav(d)
            base = gate(str(p), profile="remix")
            with_ctx = gate(str(p), profile="remix", stubbed_plugins=["ACE EQ on Vocal Bus"])
        self.assertNotIn("stubbed_plugins", base)
        self.assertEqual(with_ctx["stubbed_plugins"], ["ACE EQ on Vocal Bus"])
        self.assertEqual((with_ctx["ok"], with_ctx["failed_checks"]), (base["ok"], base["failed_checks"]))
        self.assertIn("ACE EQ on Vocal Bus", with_ctx["listen"][0]["note"])
        self.assertTrue(with_ctx["warnings"][0].startswith("[plug-ins]"))
        self.assertEqual(with_ctx["listen"][1:], base["listen"])

    def test_no_context_or_an_empty_one_is_exactly_the_old_output(self):
        from hypnomix.ears.release_gate import evaluate_audio_release_gate as gate
        with tempfile.TemporaryDirectory() as d:
            p = self._wav(d)
            a = gate(str(p), profile="remix")
            b = gate(str(p), profile="remix", stubbed_plugins=[])
            c = gate(str(p), profile="remix", stubbed_plugins=None)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(c, sort_keys=True))

    def test_the_remix_self_check_passes_the_list_through(self):
        from hypnomix.app import daw_remix as DR, daw_render as DREN
        sr = 48000
        t = np.arange(sr * 6) / sr

        def wav(name, f, amp):
            x = amp * np.sin(2 * np.pi * f * t)
            p = Path(d) / name
            sf.write(str(p), np.stack([x, x], 1).astype("float32"), sr, subtype="FLOAT")
            return str(p)
        with tempfile.TemporaryDirectory() as d:
            host = wav("host.wav", 220.0, 0.1)
            pad = wav("pad.wav", 330.0, 0.1)
            plain = DR.judge_remix_mix([{"role": "pad", "name": "pad", "path": pad}], render_mod=DREN,
                                       host_audio_paths=[host], sr=sr)
            flagged = DR.judge_remix_mix([{"role": "pad", "name": "pad", "path": pad}], render_mod=DREN,
                                         host_audio_paths=[host], sr=sr, stubbed_plugins=["Master Limiter on Master"])
        self.assertNotIn("stubbed_plugins", plain)
        self.assertEqual(flagged["stubbed_plugins"], ["Master Limiter on Master"])
        self.assertTrue(any("Master Limiter on Master" in f for f in flagged["findings"]), flagged["findings"])

    def test_remix_stub_check_says_so_when_there_is_no_engine_and_names_stubs_when_there_is(self):
        from hypnomix.app import daw_remix as DR

        class Down:
            def connected(self):
                return False
        off = DR.remix_stub_check(Down())
        self.assertEqual((off["checked"], off["names"], off["message"]), (False, [], ""))
        self.assertIn("not checked", off["note"])

        class Up:
            def connected(self):
                return True

            def call(self, method, params, timeout=None):
                return {"structuredContent": _engine_answers(blocklist=BLOCK, tracks=TRACKS, infos=INFOS, descs=DESCS)(
                    params["name"], params.get("arguments") or {})}
        on = DR.remix_stub_check(Up())
        self.assertEqual(sorted(on["names"]), ["ACE EQ on Vocal Bus", "Master Limiter on Master"])


SAMPLER_TRACKS = [{"id": "5", "name": "Pad Sampler"}, {"id": "6", "name": "Bass Sampler"}]
SAMPLER_INFOS = {
    "5": {"name": "Pad Sampler", "plugins": [{"index": 0, "name": "HypnoMix Sampler", "displayName": "HypnoMix Sampler"},
                                              {"index": 1, "name": "ACE Delay", "displayName": "ACE Delay"}]},
    "6": {"name": "Bass Sampler", "plugins": [{"index": 0, "name": "HypnoMix Sampler", "displayName": "HypnoMix Sampler"}]},
}


def _desc(filter_type):
    # hx-sampler.ttl: port 20 "Filter Type" (0 Off), port 21 "Filter Cutoff"
    return {"plugin": {"index": 0, "uniqueId": "urn:hypnomix:sampler"},
            "parameters": [{"index": 20, "label": "Filter Type", "currentValue": filter_type},
                           {"index": 21, "label": "Filter Cutoff", "currentValue": 4200.0}]}


def _lane(plugin_index, param_index, points=12, state="play"):
    # automation_list's plug-in lane fields (engine 0.6.1)
    return {"control": f"plugin:77{plugin_index}:{param_index}", "kind": "plugin", "pluginIndex": plugin_index,
            "parameterIndex": param_index, "points": points, "state": state}


class SamplerFilterOff(unittest.TestCase):
    def test_cutoff_automation_with_the_filter_off_is_flagged(self):
        r = RS.sampler_filter_warnings(_engine_answers(
            tracks=SAMPLER_TRACKS, infos=SAMPLER_INFOS,
            descs={("5", 0): _desc(0), ("6", 0): _desc(2)},
            autos={"5": {"controls": [_lane(0, 21)]}, "6": {"controls": [_lane(0, 21)]}}))
        self.assertTrue(r["checked"], r)
        self.assertEqual(len(r["warnings"]), 1, r)
        self.assertIn("The sampler on Pad Sampler has its filter switched Off", r["warnings"][0])

    def test_filter_off_without_cutoff_automation_is_fine(self):
        r = RS.sampler_filter_warnings(_engine_answers(
            tracks=SAMPLER_TRACKS[:1], infos=SAMPLER_INFOS, descs={("5", 0): _desc(0)},
            autos={"5": {"controls": [_lane(0, 21, points=0, state="manual")]}}))
        self.assertEqual(r["warnings"], [])

    def test_automation_on_another_parameter_is_not_the_cutoff(self):
        r = RS.sampler_filter_warnings(_engine_answers(
            tracks=SAMPLER_TRACKS[:1], infos=SAMPLER_INFOS, descs={("5", 0): _desc(0)},
            autos={"5": {"controls": [_lane(0, 9, points=5)]}}))
        self.assertEqual(r["warnings"], [])

    def test_the_same_parameter_number_on_another_plugin_is_not_the_cutoff(self):
        r = RS.sampler_filter_warnings(_engine_answers(
            tracks=SAMPLER_TRACKS[:1], infos=SAMPLER_INFOS, descs={("5", 0): _desc(0)},
            autos={"5": {"controls": [_lane(1, 21)]}}))          # ACE Delay's parameter 21, not the sampler's
        self.assertEqual(r["warnings"], [])


class PluginsTheEngineLeftOut(unittest.TestCase):
    """Checked against a real engine on 2026-12-20: on reopening a session, engine 0.6.1 leaves a blocklisted plug-in out
    of track_get_info's "plugins" altogether (it keeps an empty placeholder), so a blocklist match there never fires.
    Newer engines list the placeholders as "missingPlugins"."""
    TRACKS = [{"id": "1", "name": "Vocal Bus", "isBus": True}, {"id": "3", "name": "Old Guitar"},
              {"id": "9", "name": "Master", "isMaster": True}]

    def _infos(self, missing_key=True):
        mp = (lambda v: {"missingPlugins": v}) if missing_key else (lambda v: {})
        return {
            "1": {"name": "Vocal Bus", "plugins": [], **mp([{"position": 6, "name": "ACE EQ", "type": "lv2",
                                                              "uniqueId": "urn:ardour:a-eq", "blocklisted": True,
                                                              "reason": "Hung audio thread past watchdog limit"}])},
            "3": {"name": "Old Guitar", "mute": True, "plugins": [],
                  **mp([{"position": 5, "name": "Gone Synth", "type": "vst3", "uniqueId": "vst3:gone",
                         "blocklisted": False, "reason": ""}])},
            "9": {"name": "Master", "isMaster": True, "plugins": [],
                  **mp([{"position": 7, "name": "Big Limiter", "type": "audiounit", "uniqueId": "aufx-LIMT-ACME",
                         "blocklisted": False, "reason": ""}])},
        }

    def test_a_placeholder_is_named_with_its_reason_or_as_not_installed(self):
        r = RS.check_render_stubs(_engine_answers(
            blocklist=[{"id": "urn:ardour:a-eq", "reason": "Hung audio thread past watchdog limit"}],
            tracks=self.TRACKS, infos=self._infos()))
        self.assertTrue(r["checked"], r)
        self.assertEqual(sorted(RS.stub_names(r)), ["ACE EQ on Vocal Bus", "Big Limiter on Master"])
        self.assertIn("ACE EQ on Vocal Bus (it froze the audio earlier)", r["message"])
        self.assertIn("Big Limiter on Master (it is not installed or did not load", r["message"])
        self.assertNotIn("Gone Synth", r["message"])  # its track is muted: not on the render path
        self.assertNotIn("cannot list", r["message"])
        self.assertEqual(r["unverified"], [])

    def test_a_placeholder_is_found_even_with_an_empty_blocklist(self):
        r = RS.check_render_stubs(_engine_answers(tracks=self.TRACKS, infos=self._infos()))
        self.assertEqual(sorted(RS.stub_names(r)), ["ACE EQ on Vocal Bus", "Big Limiter on Master"])

    def test_an_engine_that_cannot_list_placeholders_says_the_check_is_incomplete(self):
        r = RS.check_render_stubs(_engine_answers(
            blocklist=[{"id": "urn:ardour:a-eq", "reason": "Hung audio thread past watchdog limit"},
                       {"id": "aufx-ZBOZ-iZtp", "reason": "Crashed engine during previous load"}],
            tracks=self.TRACKS, infos=self._infos(missing_key=False)))
        self.assertTrue(r["checked"], r)
        self.assertEqual(r["stubs"], [])
        self.assertIn("can't say which plug-ins it left out of the session", r["message"])
        self.assertIn("It keeps 2 plug-ins switched off", r["message"])
        self.assertIn("Update the engine in Setup → Extras", r["message"])
        self.assertEqual(r["unverified"], ["aufx-ZBOZ-iZtp", "urn:ardour:a-eq"])
        self.assertEqual(RS.render_report_lines(r), [r["message"]])

    def test_an_old_engine_with_an_empty_blocklist_stays_quiet(self):
        r = RS.check_render_stubs(_engine_answers(tracks=self.TRACKS, infos=self._infos(missing_key=False)))
        self.assertEqual((r["stubs"], r["message"]), ([], ""))


class TheWarningIsInPlainWords(unittest.TestCase):
    """Beginners read these in a render's report: no engine words (audio thread, blocklist, watchdog, placeholder)."""
    JARGON = ("audio thread", "blocklist", "watchdog", "placeholder", "HypnoMix Studio", "engine version")

    def test_every_reason_and_note_is_plain(self):
        texts = [RS._why(r, b) for r in ("Hung audio thread past watchdog limit", "Crashed engine during previous load",
                                         "", "odd reason") for b in (False, True)]
        stubs = PluginsTheEngineLeftOut.TRACKS
        t = PluginsTheEngineLeftOut()
        for missing_key in (True, False):
            r = RS.check_render_stubs(_engine_answers(
                blocklist=[{"id": "urn:ardour:a-eq", "reason": "Hung audio thread past watchdog limit"},
                           {"id": "aufx-ZBOZ-iZtp", "reason": "Crashed engine during previous load"}],
                tracks=stubs, infos=t._infos(missing_key=missing_key)))
            self.assertTrue(r["message"], r)
            texts.append(r["message"])
        for text in texts:
            for word in self.JARGON:
                self.assertNotIn(word.lower(), text.lower(), text)


if __name__ == "__main__":
    unittest.main()
