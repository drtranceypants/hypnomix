"""v2.4.0 integration: every new DAW route, the Live Restoration Clip Swap, and the Studio panels on the page.

- daw.handle_get / daw.handle_post dispatch the PhaseIt status (both paths), the five Synth Patch Agent routes,
  countermelody, Scala .scl and the restoration swap-live route.
- daw_restoration.handle_swap_live stays inside the song's restored folder (symlinks, ``..``, missing and non-audio
  files refused), answers ``swapped_live: False`` honestly with no engine, and uses only the engine's real tools
  (session_import_audio, region_mute) when one is connected.
- index.html links the Style-DNA and Synth Patch Agent assets; the Command Palette opens both panels.
- The Audio Restoration drawer's Apply offers the take to swap-live and says which of the two things happened.

No sound is played: the WAVs here are a few hundred samples of silence, written and never sent to a device.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw
from hypnomix.app import daw_countermelody as DCM
from hypnomix.app import daw_restoration as R
from hypnomix.app import daw_synth_ipc as DSI
from hypnomix.app import daw_tempo_map as DTM
from tests import _pagejs, _timeouts

ROOT = Path(__file__).resolve().parents[1]
DAW_DIR = ROOT / "hypnomix" / "app" / "daw"
JS_DIR = DAW_DIR / "js"
INDEX = DAW_DIR / "index.html"
WIKI = ROOT / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html"
RESTORE_JS = JS_DIR / "audio_restoration.js"
PALETTE_JS = JS_DIR / "command_palette.js"
TOOLS = json.loads((ROOT / "tests" / "fixtures" / "engine_tools_0.6.2.json").read_text(encoding="utf-8"))
SHAPE = {t["name"] for t in json.loads((ROOT / "tests" / "data" / "engine_tools_shape.json").read_text(encoding="utf-8"))["tools"]}


def _reply(obj):
    return {"content": [{"type": "text", "text": json.dumps(obj)}]}


class FakeEngine:
    """The bits of daw.Engine the swap uses: an open session folder, connected(), tools() and call()."""

    def __init__(self, session_dir=None, connected=True, tools=R.SWAP_TOOLS + ("session_get_info",), answers=None):
        self.session_dir = str(session_dir) if session_dir else None
        self._connected = connected
        self._tools = [{"name": n} for n in tools]
        self.answers = dict(answers or {})
        self.calls: list[tuple[str, dict]] = []

    def connected(self):
        return self._connected

    def tools(self, ttl=30.0):
        return list(self._tools) if self._connected else []

    def call(self, method, params=None, timeout=None):
        assert method == "tools/call", method
        name, args = params["name"], params["arguments"]
        self.calls.append((name, args))
        answer = self.answers.get(name)
        if callable(answer):
            answer = answer(args)
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            answer = {"ok": True}
        return answer if isinstance(answer, dict) and ("content" in answer or "isError" in answer) else _reply(answer)

    def names(self):
        return [n for n, _a in self.calls]


def _silence(path: Path, frames: int = 480) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.zeros((frames, 1), dtype=np.float32), 48000, format="WAV", subtype="FLOAT")
    return path


# ---------------------------------------------------------------- routes in daw.py
class V240RouteDispatch(unittest.TestCase):
    def _get(self, path, q=None):
        return daw.handle_get(path, q or {}, "tok")

    def _post(self, path, body):
        return daw.handle_post(path, body)

    def test_phaseit_status_answers_on_both_paths(self):
        st = {"ok": True, "ready": False, "available": False, "reason": "not installed in this test"}
        with mock.patch.object(DTM, "phaseit_status", return_value=dict(st)) as ps:
            code, res = self._get("/api/daw/tempo-map/phaseit/status")
        self.assertEqual(code, 200)
        self.assertEqual(res, st)
        ps.assert_called_once_with()
        code, res = self._get("/api/daw/phaseit/status")
        self.assertEqual(code, 200)
        self.assertIn("available", res)
        self.assertTrue(res["ok"])

    def test_the_tempo_map_dispatcher_still_answers_it_too(self):
        with mock.patch.object(DTM, "phaseit_status", return_value={"ok": True, "ready": True}):
            self.assertEqual(DTM.handle("GET", "/api/daw/tempo-map/phaseit/status", {}), (200, {"ok": True, "ready": True}))

    def test_every_synth_patch_route_is_dispatched_with_its_method(self):
        self.assertEqual(set(DSI.ROUTES), {"list", "get", "tweak", "save", "delete"})
        seen = {}
        with mock.patch.object(DSI, "handle_list", side_effect=lambda: seen.setdefault("list", {"ok": True, "presets": []})), \
                mock.patch.object(DSI, "handle_get", side_effect=lambda pid: seen.setdefault("get", {"ok": True, "id": pid})), \
                mock.patch.object(DSI, "handle_tweak", side_effect=lambda b: seen.setdefault("tweak", {"ok": True, "body": b})), \
                mock.patch.object(DSI, "handle_save", side_effect=lambda b: seen.setdefault("save", {"ok": True, "body": b})), \
                mock.patch.object(DSI, "handle_delete", side_effect=lambda b: seen.setdefault("delete", {"ok": True, "body": b})):
            for name, (method, path) in DSI.ROUTES.items():
                body = {"id": "my_patch", "delta": {"filter": {"cutoff": 0.4}}}
                if method == "GET":
                    code, res = self._get(path, {"id": ["reese_neuro"]} if name == "get" else {})
                else:
                    code, res = self._post(path, body)
                self.assertEqual(code, 200, (name, res))
                self.assertTrue(res["ok"], name)
        self.assertEqual(sorted(seen), ["delete", "get", "list", "save", "tweak"])
        self.assertEqual(seen["get"]["id"], "reese_neuro")
        self.assertEqual(seen["tweak"]["body"]["delta"], {"filter": {"cutoff": 0.4}})

    def test_a_synth_patch_refusal_keeps_its_status_and_a_wrong_method_is_405(self):
        with mock.patch.object(DSI, "handle_get", return_value={"ok": False, "error": "no such patch", "status": 404}):
            code, res = self._get("/api/daw/synth-patches/get", {"id": "missing"})
        self.assertEqual((code, res["error"]), (404, "no such patch"))
        with mock.patch.object(DSI, "handle_delete", return_value={"ok": False, "error": "built-in", "status": 403}):
            self.assertEqual(self._post("/api/daw/synth-patches/delete", {"id": "reese_neuro"})[0], 403)
        self.assertEqual(self._get("/api/daw/synth-patches/tweak")[0], 405)
        self.assertEqual(self._post("/api/daw/synth-patches", {})[0], 405)
        self.assertEqual(self._post("/api/daw/synth-patches/get", {})[0], 405)

    def test_the_real_synth_patch_get_of_a_built_in_answers(self):
        pid = next(iter(DSI.BUILTIN_PATCHES))
        code, res = self._get("/api/daw/synth-patches/get", {"id": pid})
        self.assertEqual(code, 200, res)
        self.assertTrue(res["builtin"])
        self.assertIn("hypnobass", res)

    def test_countermelody_and_scala_routes(self):
        with mock.patch.object(DCM, "handle_generate", return_value=(200, {"ok": True, "notes": []})) as gen:
            self.assertEqual(self._post("/api/daw/countermelody/generate", {"melody_notes": []}), (200, {"ok": True, "notes": []}))
        gen.assert_called_once_with({"melody_notes": []})
        with mock.patch.object(DCM, "handle_scala_parse", return_value=(200, {"ok": True})) as scl:
            self.assertEqual(self._post("/api/daw/scala/parse", {"preset": "x"})[0], 200)
        scl.assert_called_once_with({"preset": "x"})
        code, res = self._post("/api/daw/scala/parse", {"list_presets": True})   # the real handler, no mock
        self.assertEqual(code, 200, res)
        self.assertTrue(res["presets"])
        code, res = self._post("/api/daw/countermelody/generate", {})
        self.assertEqual(code, 400, res)
        self.assertFalse(res["ok"])

    def test_swap_live_route_reaches_the_restoration_handler_with_the_engine(self):
        with mock.patch.object(R, "handle_swap_live", return_value=(200, {"ok": True, "swapped_live": False})) as h:
            code, res = self._post("/api/daw/restoration/swap-live", {"restored_path": "restored/a.wav"})
        self.assertEqual((code, res["swapped_live"]), (200, False))
        h.assert_called_once_with({"restored_path": "restored/a.wav"}, engine=daw.ENGINE)
        with mock.patch.object(R, "handle_swap_live", return_value=(200, {"ok": True})) as h2:
            self.assertEqual(R.handle_post("/api/daw/restoration/swap-live", {"x": 1})[0], 200)
        h2.assert_called_once()

    def test_the_routes_are_written_in_daw_py(self):
        src = (ROOT / "hypnomix" / "app" / "daw.py").read_text(encoding="utf-8")
        for needle in ('"/api/daw/tempo-map/phaseit/status"', '"/api/daw/phaseit/status"', '"/api/daw/synth-patches"',
                       '"/api/daw/countermelody/generate"', '"/api/daw/scala/parse"', "DR.SWAP_ROUTE",
                       "DCM.handle_generate", "DCM.handle_scala_parse", "DTM.phaseit_status()", "DR.handle_swap_live"):
            self.assertIn(needle, src)
        self.assertEqual(R.SWAP_ROUTE, "/api/daw/restoration/swap-live")


# ---------------------------------------------------------------- the swap itself
class SwapLiveSecurityAndHonesty(unittest.TestCase):
    def setUp(self):
        td = tempfile.mkdtemp(prefix="hypnomix-swap-")
        self.addCleanup(shutil.rmtree, td, True)
        self.base = Path(os.path.realpath(td))
        self.song = self.base / "song"
        self.original = _silence(self.song / "audio" / "take.wav")
        self.take = _silence(self.song / "restored" / "take-restored.wav")

    def swap(self, engine=None, **body):
        body.setdefault("session_dir", str(self.song))
        body.setdefault("restored_path", str(self.take))
        return R.handle_swap_live(body, engine=engine)

    @staticmethod
    def _info(**extra):
        return dict({"regionId": "r1", "startSample": 192000, "lengthSamples": 96000, "sourceStartSamples": 0}, **extra)

    def _live(self, **extra):
        answers = {"session_import_audio": {"imported": [{"regionId": "r-restored", "trackId": "t1"}]},
                   "region_get_info": self._info()}
        answers.update(extra)
        return FakeEngine(self.song, answers=answers)

    # -- honest offline answers
    def test_no_engine_is_an_honest_local_take(self):
        code, res = self.swap(original_path=str(self.original), track_id="t1", region_id="r1", start_beat=8, length_beats=4)
        self.assertEqual(code, 200, res)
        self.assertTrue(res["ok"])
        self.assertIs(res["swapped_live"], False)
        self.assertEqual(res["mode"], "local_take")
        self.assertEqual(res["restored_path"], str(self.take))
        self.assertEqual(res["original_path"], str(self.original))
        self.assertIn("No engine is connected", res["note"])
        self.assertNotIn("restored_region_id", res)

    def test_a_disconnected_engine_is_not_called(self):
        eng = FakeEngine(self.song, connected=False)
        code, res = self.swap(eng, track_id="t1", region_id="r1")
        self.assertEqual((code, res["swapped_live"], res["mode"]), (200, False, "local_take"))
        self.assertEqual(eng.calls, [])

    def test_an_engine_without_the_import_and_mute_tools_is_not_asked(self):
        eng = FakeEngine(self.song, tools=("tracks_list", "session_get_info"))
        code, res = self.swap(eng, track_id="t1", region_id="r1")
        self.assertEqual((code, res["swapped_live"]), (200, False))
        self.assertIn("session_import_audio", res["note"])
        self.assertEqual(eng.calls, [])

    def test_without_the_clip_ids_or_its_place_nothing_is_placed(self):
        eng = self._live()
        self.assertFalse(self.swap(eng)[1]["swapped_live"])
        self.assertFalse(self.swap(eng, track_id="t1")[1]["swapped_live"])
        self.assertEqual(eng.calls, [])
        for info in ({"ok": True}, self._info(sourceStartSamples=None), self._info(lengthSamples=0), RuntimeError("no such region")):
            eng = self._live(region_get_info=info)
            code, res = self.swap(eng, track_id="t1", region_id="r1")
            self.assertEqual((code, res["swapped_live"]), (200, False), info)
            self.assertLessEqual(set(eng.names()), {"region_get_info", "region_get_warp"})

    def test_a_clip_a_plain_region_cannot_match_is_left_alone_and_said(self):
        for extra, warp, why in (({}, {"warped": True}, "warped"), ({}, {"followTempo": True}, "tempo"),
                                 ({"warped": True}, {}, "warped"), ({"fx_count": 1}, {}, "effects"),
                                 ({"envelopeActive": True}, {}, "gain line"), ({"muted": True}, {}, "muted")):
            eng = self._live(region_get_info=self._info(**extra), region_get_warp=dict({"ok": True}, **warp))
            code, res = self.swap(eng, track_id="t1", region_id="r1")
            self.assertEqual((code, res["swapped_live"]), (200, False), extra)
            self.assertIn(why, res["note"])
            self.assertEqual(eng.names(), ["region_get_info", "region_get_warp"])

    # -- the live swap, with the engine's real tools only
    def test_a_connected_engine_places_the_take_and_mutes_the_original(self):
        eng = self._live()
        code, res = self.swap(eng, track_id="t1", region_id="r1", start_beat=8, length_beats=4,
                              original_path=str(self.original))
        self.assertEqual(code, 200, res)
        self.assertIs(res["swapped_live"], True)
        self.assertEqual(res["mode"], "engine")
        self.assertEqual(res["restored_region_id"], "r-restored")
        self.assertTrue(res["original_muted"])
        self.assertEqual(res["position_samples"], 192000)
        self.assertEqual(eng.calls, [
            ("region_get_info", {"regionId": "r1"}),
            ("region_get_warp", {"region_id": "r1"}),
            ("session_import_audio", {"paths": [str(self.take)], "mode": "to_track", "track_id": "t1", "position_samples": 192000}),
            ("region_resize_samples", {"regionId": "r-restored", "startSample": 192000, "endSample": 288000}),
            ("region_mute", {"region_id": "r1", "muted": True}),
        ])
        self._real_tools(eng)
        self.assertTrue(self.original.is_file())   # never removed
        self.assertTrue(self.take.is_file())

    def _real_tools(self, eng):
        for name, args in eng.calls:
            self.assertIn(name, TOOLS)
            self.assertIn(name, SHAPE)
            self.assertLessEqual(set(args), set(TOOLS[name]["args"]))
            self.assertLessEqual(set(TOOLS[name]["required"]), set(args))

    def test_a_trimmed_clip_plays_the_same_part_of_the_take_with_its_gain_and_fades(self):
        eng = self._live(region_get_info=self._info(sourceStartSamples=48000, audio={"gainDb": -6.0, "polarityInverted": True},
                                                    fadeInSamples=100, fadeOutSamples=200, fadeOutActive=False))
        code, res = self.swap(eng, track_id="t1", region_id="r1")
        self.assertTrue(res["swapped_live"], res)
        self.assertEqual(res["position_samples"], 192000)
        self.assertEqual(eng.calls[2:], [       # the file starts 48000 samples before the clip does
            ("session_import_audio", {"paths": [str(self.take)], "mode": "to_track", "track_id": "t1", "position_samples": 144000}),
            ("region_resize_samples", {"regionId": "r-restored", "startSample": 192000, "endSample": 288000}),
            ("region_set_gain_db", {"regionId": "r-restored", "db": -6.0, "invertPolarity": True}),
            ("region_set_fades", {"region_id": "r-restored", "fade_in_samples": 100, "fade_out_samples": 0}),
            ("region_mute", {"region_id": "r1", "muted": True}),
        ])
        self._real_tools(eng)

    def test_a_trimmed_clip_near_the_song_start_is_trimmed_and_then_moved(self):
        eng = self._live(region_get_info=self._info(startSample=1000, sourceStartSamples=48000))
        code, res = self.swap(eng, track_id="t1", region_id="r1")
        self.assertTrue(res["swapped_live"], res)
        self.assertEqual(eng.calls[2][1]["position_samples"], 0)
        self.assertEqual(eng.calls[3:5], [
            ("region_resize_samples", {"regionId": "r-restored", "startSample": 48000, "endSample": 144000}),
            ("region_move_to_sample", {"regionId": "r-restored", "sample": 1000}),
        ])
        self._real_tools(eng)

    def test_a_take_that_cannot_be_trimmed_is_silenced_and_the_original_still_plays(self):
        eng = self._live(region_resize_samples=RuntimeError("locked"))
        code, res = self.swap(eng, track_id="t1", region_id="r1")
        self.assertEqual((code, res["swapped_live"]), (200, False))
        self.assertIn("locked", res["note"])
        self.assertEqual([a for n, a in eng.calls if n == "region_mute"], [{"region_id": "r-restored", "muted": True}])

    def test_a_refused_import_is_said_and_nothing_is_muted(self):
        eng = self._live(session_import_audio={"isError": True, "content": [{"type": "text", "text": "track not found"}]})
        code, res = self.swap(eng, track_id="t9", region_id="r1")
        self.assertEqual((code, res["swapped_live"], res["mode"]), (200, False, "local_take"))
        self.assertIn("track not found", res["note"])
        self.assertEqual(eng.names(), ["region_get_info", "region_get_warp", "session_import_audio"])

    def test_an_import_that_adds_nothing_is_not_a_swap(self):
        eng = self._live(session_import_audio={"imported": []})
        self.assertFalse(self.swap(eng, track_id="t1", region_id="r1")[1]["swapped_live"])
        self.assertNotIn("region_mute", eng.names())

    def test_when_the_original_cannot_be_muted_the_new_region_is_silenced(self):
        def mute(args):
            return RuntimeError("region gone") if args["region_id"] == "r1" else {"ok": True}
        eng = self._live(region_mute=mute)
        code, res = self.swap(eng, track_id="t1", region_id="r1")
        self.assertEqual((code, res["swapped_live"]), (200, False))
        self.assertEqual(res["restored_region_id"], "r-restored")
        self.assertIn("nothing plays twice", res["note"])
        self.assertEqual(eng.calls[-1], ("region_mute", {"region_id": "r-restored", "muted": True}))

    def test_the_open_session_folder_is_the_root_and_a_relative_take_works(self):
        eng = self._live()
        code, res = R.handle_swap_live({"restored_path": "restored/take-restored.wav", "track_id": "t1",
                                        "region_id": "r1"}, engine=eng)
        self.assertEqual(code, 200, res)
        self.assertTrue(res["swapped_live"])
        self.assertEqual(res["restored_path"], str(self.take))

    # -- refusals
    def test_a_symlinked_take_is_refused(self):
        link = self.song / "restored" / "link.wav"
        try:
            os.symlink(self.take, link)
        except (OSError, NotImplementedError):
            self.skipTest("this system cannot make a symlink")
        code, res = self.swap(restored_path=str(link))
        self.assertEqual(code, 400, res)
        self.assertIn("symlink", res["error"])

    def test_a_symlinked_restored_folder_is_refused(self):
        other = self.base / "other"
        _silence(other / "take-restored.wav")
        song2 = self.base / "song2"
        song2.mkdir()
        try:
            os.symlink(other, song2 / "restored", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("this system cannot make a symlink")
        code, res = R.handle_swap_live({"session_dir": str(song2), "restored_path": str(song2 / "restored" / "take-restored.wav")})
        self.assertEqual(code, 400, res)
        self.assertIn("symlink", res["error"])

    def test_traversal_is_refused_before_the_disk(self):
        for bad in ("restored/../audio/take.wav", str(self.song / "restored" / ".." / "audio" / "take.wav"),
                    "restored/%2e%2e/audio/take.wav", "restored/a\x00.wav"):
            code, res = self.swap(restored_path=bad)
            self.assertEqual(code, 400, (bad, res))
            self.assertFalse(res["ok"])

    def test_missing_outside_preview_and_non_audio_files_are_refused(self):
        self.assertEqual(self.swap(restored_path=str(self.song / "restored" / "nope.wav"))[0], 404)
        self.assertEqual(self.swap(restored_path=str(self.song / "restored" / "deeper" / "nope.wav"))[0], 404)
        self.assertEqual(self.swap(restored_path=str(self.original))[0], 400)           # not the restored folder
        outside = _silence(self.base / "elsewhere" / "take.wav")
        self.assertEqual(self.swap(restored_path=str(outside))[0], 400)
        preview = _silence(self.song / "restored" / "preview" / "take-restored.wav")
        code, res = self.swap(restored_path=str(preview))
        self.assertEqual(code, 400)
        self.assertIn("preview", res["error"])
        notes = self.song / "restored" / "notes.txt"
        notes.write_text("not audio", encoding="utf-8")
        self.assertEqual(self.swap(restored_path=str(notes))[0], 400)
        folder = self.song / "restored" / "dir.wav"
        folder.mkdir()
        self.assertEqual(self.swap(restored_path=str(folder))[0], 400)
        self.assertEqual(self.swap(restored_path="")[0], 400)
        self.assertEqual(self.swap(restored_path=123)[0], 400)

    def test_no_session_folder_is_refused(self):
        code, res = R.handle_swap_live({"restored_path": str(self.take)})
        self.assertEqual(code, 400, res)
        code, res = R.handle_swap_live({"restored_path": str(self.take), "session_dir": "/"})
        self.assertEqual(code, 400, res)

    def test_bad_ids_numbers_and_originals_are_refused(self):
        for extra in ({"track_id": "../t1"}, {"region_id": "r 1"}, {"region_id": True}, {"track_id": ["t1"]},
                      {"start_beat": -1}, {"start_beat": "nan"}, {"start_beat": True}, {"length_beats": 0},
                      {"original_path": str(self.take)},
                      {"original_path": str(self.base / "elsewhere.wav")}, {"original_path": 7},
                      {"original_path": "audio/../restored/take-restored.wav"}):
            code, res = self.swap(**extra)
            self.assertEqual(code, 400, (extra, res))
        self.assertEqual(self.swap(original_path=str(self.song / "audio" / "gone.wav"))[0], 404)

    def test_a_body_that_is_not_an_object_is_400(self):
        self.assertEqual(R.handle_swap_live("[1, 2]")[0], 400)
        self.assertEqual(R.handle_swap_live(b"{not json")[0], 400)

    def test_through_daw_post_with_the_engine_offline(self):
        with mock.patch.object(daw, "ENGINE", FakeEngine(None, connected=False)):
            code, res = daw.handle_post("/api/daw/restoration/swap-live",
                                        {"restored_path": str(self.take), "session_dir": str(self.song)})
        self.assertEqual(code, 200, res)
        self.assertEqual((res["swapped_live"], res["mode"]), (False, "local_take"))


# ---------------------------------------------------------------- the page
class StudioPanelsOnThePage(unittest.TestCase):
    ASSETS = ('<link rel="stylesheet" href="css/style_dna_panel.css">', '<link rel="stylesheet" href="css/synth_patch_agent.css">',
              '<script src="js/style_dna_panel.js"></script>', '<script src="js/synth_patch_agent.js"></script>')

    def test_index_links_each_panel_asset_once_and_the_files_exist(self):
        html = INDEX.read_text(encoding="utf-8")
        for tag in self.ASSETS:
            self.assertEqual(html.count(tag), 1, tag)
            rel = re.search(r'(?:href|src)="([^"]+)"', tag).group(1)
            self.assertTrue((DAW_DIR / rel).is_file(), rel)
        self.assertLess(html.index('src="js/audio_restoration.js"'), html.index('src="js/style_dna_panel.js"'))
        self.assertLess(html.index('src="js/synth_patch_agent.js"'), html.index('src="js/app.js"'))
        scripts = re.findall(r'<script src="([^"]+)"', html)
        links = re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)
        self.assertEqual(len(scripts), len(set(scripts)))
        self.assertEqual(len(links), len(set(links)))

    def test_the_server_serves_them(self):
        for rel in ("css/style_dna_panel.css", "css/synth_patch_agent.css", "js/style_dna_panel.js", "js/synth_patch_agent.js"):
            got = daw.handle_get("/daw/" + rel, {}, "tok")
            self.assertEqual(got[0], 200, rel)
            self.assertTrue(got[1], rel)
        js = daw.handle_get("/daw/js/bundle.js", {}, "tok")
        self.assertEqual(js[0], 200)
        self.assertIn(b"HX.synthPatchAgent", js[1])
        self.assertIn(b"HX.styleDna", js[1])

    def test_the_wiki_documents_the_v240_tools(self):
        t = WIKI.read_text(encoding="utf-8")
        for words in ("Style-DNA", "PhaseIt", "Synth Patch Agent", "Scala", ".scl", "Live Restoration Clip Swap",
                      "Swapped live in engine (original muted)", "Saved restored take &amp; updated clip"):
            self.assertIn(words, t)

    def test_the_two_palette_commands_are_written_once(self):
        src = PALETTE_JS.read_text(encoding="utf-8")
        self.assertEqual(src.count("'act:styleDna'"), 1)
        self.assertEqual(src.count("'act:synthPatchAgent'"), 1)
        self.assertIn("HX.styleDna.open()", src)
        self.assertIn("HX.synthPatchAgent.open()", src)

    def test_the_palette_opens_both_panels_with_no_duplicate_ids(self):
        r = _pagejs.run(self, r"""
P.load(['util.js', 'store.js', 'command_palette.js', 'style_dna_panel.js', 'synth_patch_agent.js']);
const real = { styleDna: typeof (HX.styleDna && HX.styleDna.open), synth: typeof (HX.synthPatchAgent && HX.synthPatchAgent.open) };
const calls = [];
HX.styleDna = Object.assign({}, HX.styleDna, { open: () => { calls.push('styleDna'); } });
HX.synthPatchAgent = Object.assign({}, HX.synthPatchAgent, { open: () => { calls.push('synthPatchAgent'); } });
run(async () => {
  const items = HX.commandPalette.buildItems();
  const ids = items.map((x) => x.id);
  const dupes = ids.filter((id, i) => ids.indexOf(id) !== i);
  const pick = (id) => { const it = items.find((x) => x.id === id); return it ? { cat: it.cat, title: it.title, keywords: it.keywords } : null; };
  const ran = [HX.commandPalette.run('act:styleDna'), HX.commandPalette.run('act:synthPatchAgent')];
  const found = HX.commandPalette.search ? HX.commandPalette.search('synth patch agent').slice(0, 5).map((x) => x.id || (x.item && x.item.id)) : [];
  out({ real, calls, dupes, ran, style: pick('act:styleDna'), synth: pick('act:synthPatchAgent'), found });
});""")
        self.assertEqual(r["real"], {"styleDna": "function", "synth": "function"})
        self.assertEqual(r["dupes"], [])
        self.assertEqual(r["ran"], [True, True])
        self.assertEqual(r["calls"], ["styleDna", "synthPatchAgent"])
        self.assertEqual(r["style"]["cat"], "Tools")
        self.assertEqual(r["style"]["title"], "Producer Style-DNA & PhaseIt (MUSIC.md)…")
        self.assertIn("ai", r["style"]["keywords"].split())
        self.assertEqual(r["synth"]["cat"], "Sound")
        self.assertEqual(r["synth"]["title"], "Synth Patch Agent (HypnoBass JSON IPC)…")
        self.assertIn("ai", r["synth"]["keywords"].split())

    def test_the_page_scripts_call_only_real_engine_tools(self):
        from tests.test_engine_tool_calls import faults

        for f in (RESTORE_JS, PALETTE_JS):
            src = f.read_text(encoding="utf-8")
            self.assertEqual(faults(src, f.name), [])
        names = set(re.findall(r"""\.call\(\s*['"]([a-z_]+)['"]""", RESTORE_JS.read_text(encoding="utf-8")))
        self.assertEqual(names, {"region_mute"})
        self.assertLessEqual(names, SHAPE)


DRAWER = r"""
var posts = [], history = [], future = [], mcpCalls = [], n = 0;
var SWAP = __SWAP__, release, answered = new Promise(function (r) { release = r; });
HX.mcp = { connected: __CONNECTED__, call: function (name, args) { mcpCalls.push([name, args]); return Promise.resolve({}); } };
HX.log = function () {};
var REPORT = { ok: true, clip_fix: { clipped_samples: 8, suggested: true }, declick: { clicks: 0, suggested: false },
  dehiss: { noise_floor_dbfs: -40, suggested: true }, deplosive: { bursts: 0, suggested: false },
  dereverb: { suggested: false, model_installed: false } };
HX.api = { post: function (url, body) {
  posts.push({ url: url, body: JSON.parse(JSON.stringify(body)) });
  if (url.indexOf('analyze') >= 0) return Promise.resolve(REPORT);
  if (url.indexOf('swap-live') >= 0) return answered.then(function () { if (SWAP === 'throw') throw new Error('offline'); return SWAP; });
  n++;
  return Promise.resolve({ ok: true, output_path: '/song/restored/take-restored-' + n + '.wav' });
} };
function hd(o) { return HX.opHandlers[o.param]; }
HX.commit = function (label, ops) {
  ops.forEach(function (o) { hd(o).apply(o, o.after); hd(o).send(o, o.after); });
  history.push({ label: label, ops: ops }); future = [];
  return Promise.resolve();
};
function undo() { var e = history.pop(); e.ops.forEach(function (o) { hd(o).apply(o, o.before); hd(o).send(o, o.before); }); future.push(e); }
function redo() { var e = future.pop(); e.ops.forEach(function (o) { hd(o).apply(o, o.after); hd(o).send(o, o.after); }); history.push(e); }
var ORIG = '/song/audio/take.wav';
var clip = { id: 'c1', kind: 'audio', name: 'Vocal take', path: ORIG, sourcePath: ORIG, start: 8, len: 4, pos: 192000 };
var track = { id: 't1', name: 'Vox', clips: [clip] };
HX.S = { session: { path: '/song', tempo: 120, tracks: [track] }, ui: { clipId: 'c1', trackId: 't1' } };
HX.findClip = function (id) { return id === 'c1' ? { clip: clip, track: track } : null; };
function pair() { return { path: clip.path, sourcePath: clip.sourcePath }; }
function status() { var s = document.body.querySelector('.hx-restore-status'); return s ? s.textContent : ''; }
(async function () {
  await HX.restoration.open({ clip: clip, track: track });
  var applying = HX.restoration.apply();
  if (__EARLY_UNDO__) {
    while (!history.length) await null;
    undo();
    release();
    await applying;
    return { path: clip.path, calls: mcpCalls, swappedLive: HX.restoration.state().swappedLive, said: status() };
  }
  release();
  await applying;
  var applied = pair(), st = HX.restoration.state(), said = status(), afterApplyCalls = mcpCalls.slice();
  undo();
  var undone = pair(), undoCalls = mcpCalls.slice(afterApplyCalls.length);
  redo();
  var redoCalls = mcpCalls.slice(afterApplyCalls.length + undoCalls.length);
  var swaps = posts.filter(function (p) { return p.url.indexOf('swap-live') >= 0; });
  return { applied: applied, undone: undone, redone: pair(), said: said, swappedLive: st.swappedLive, history: history.length,
    swaps: swaps.map(function (p) { return p.body; }), afterApplyCalls: afterApplyCalls, undoCalls: undoCalls, redoCalls: redoCalls };
})().then(function (o) { console.log(JSON.stringify(o)); }).catch(function (err) { console.error(err && err.stack || err); process.exit(1); });
"""


class RestorationApplySwapsLive(unittest.TestCase):
    def _run(self, swap, connected=True, early_undo=False) -> dict:
        from tests.test_daw_keys import FAKE_DOM

        stubs = DRAWER.replace("__SWAP__", json.dumps(swap)).replace("__CONNECTED__", "true" if connected else "false")
        stubs = stubs.replace("__EARLY_UNDO__", "true" if early_undo else "false")
        script = FAKE_DOM + "\ndocument.body = document.createElement('body');\n" + RESTORE_JS.read_text(encoding="utf-8") + "\n" + stubs
        proc = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8",
                              timeout=_timeouts.scaled(30))
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        return json.loads([ln for ln in proc.stdout.splitlines() if ln.startswith("{")][-1])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_live_swap_is_said_and_undo_flips_the_two_regions(self):
        got = self._run({"ok": True, "swapped_live": True, "mode": "engine", "restored_region_id": "r9"})
        take = "/song/restored/take-restored-1.wav"
        self.assertEqual(got["applied"], {"path": take, "sourcePath": take})
        self.assertEqual(got["history"], 1)
        self.assertTrue(got["swappedLive"])
        self.assertTrue(got["said"].startswith("Swapped live in engine (original muted)"), got["said"])
        self.assertEqual(got["swaps"], [{"restored_path": take, "session_dir": "/song", "original_path": "/song/audio/take.wav",
                                         "track_id": "t1", "region_id": "c1", "start_beat": 8, "length_beats": 4}])
        self.assertEqual(got["afterApplyCalls"], [])          # the server made the swap: nothing sent twice
        self.assertEqual(got["undone"], {"path": "/song/audio/take.wav", "sourcePath": "/song/audio/take.wav"})
        self.assertEqual(got["undoCalls"], [["region_mute", {"region_id": "c1", "muted": False}],
                                            ["region_mute", {"region_id": "r9", "muted": True}]])
        self.assertEqual(got["redoCalls"], [["region_mute", {"region_id": "c1", "muted": True}],
                                            ["region_mute", {"region_id": "r9", "muted": False}]])
        self.assertEqual(got["redone"], {"path": take, "sourcePath": take})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_an_undo_before_the_engine_answers_puts_the_engine_back_too(self):
        got = self._run({"ok": True, "swapped_live": True, "restored_region_id": "r9"}, early_undo=True)
        self.assertEqual(got["path"], "/song/audio/take.wav")
        self.assertEqual(got["calls"], [["region_mute", {"region_id": "c1", "muted": False}],
                                        ["region_mute", {"region_id": "r9", "muted": True}]])
        self.assertFalse(got["swappedLive"])
        self.assertFalse(got["said"].startswith("Swapped live"), got["said"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_no_engine_is_said_plainly_and_nothing_is_sent_to_it(self):
        for swap in ({"ok": True, "swapped_live": False, "mode": "local_take", "note": "No engine is connected"},
                     {"ok": False, "error": "restored_path must stay inside the session's restored folder"},
                     "throw"):
            got = self._run(swap, connected=False)
            self.assertFalse(got["swappedLive"], swap)
            self.assertTrue(got["said"].startswith("Saved restored take & updated clip"), (swap, got["said"]))
            self.assertEqual(got["history"], 1)
            self.assertEqual(got["undone"]["path"], "/song/audio/take.wav")
            self.assertEqual(got["afterApplyCalls"] + got["undoCalls"] + got["redoCalls"], [])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_claimed_swap_without_a_region_is_not_believed(self):
        got = self._run({"ok": True, "swapped_live": True})
        self.assertFalse(got["swappedLive"])
        self.assertTrue(got["said"].startswith("Saved restored take & updated clip"))
        self.assertEqual(got["undoCalls"], [])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_consecutive_applies_target_the_active_restored_region(self):
        from tests.test_daw_keys import FAKE_DOM

        script = (
            FAKE_DOM
            + "\ndocument.body = document.createElement('body');\n"
            + RESTORE_JS.read_text(encoding="utf-8")
            + r"""
var clip = { id: 'c1', kind: 'audio', path: '/song/audio/take.wav', sourcePath: '/song/audio/take.wav', start: 0, len: 4 };
var track = { id: 't1', clips: [clip] };
var history = [], mcpCalls = [], swaps = [], n = 0;
HX.S = { session: { path: '/song', tempo: 120, tracks: [track] }, ui: { trackId: 't1', clipId: 'c1' } };
HX.findClip = function (id) { return id === 'c1' ? { clip: clip, track: track } : null; };
HX.commit = function (label, ops) {
  ops.forEach(function (op) { HX.opHandlers[op.param].apply(op, op.after); });
  history.push(ops);
};
HX.mcp = { connected: true, call: function (name, args) { mcpCalls.push([name, args]); return Promise.resolve({}); } };
HX.api = { post: function (url, body) {
  if (url.indexOf('analyze') >= 0) return Promise.resolve({ ok: true, clip_fix: { clipped_samples: 4, suggested: true } });
  if (url.indexOf('swap-live') >= 0) {
    swaps.push(JSON.parse(JSON.stringify(body)));
    return Promise.resolve({ ok: true, swapped_live: true, restored_region_id: 'r-' + swaps.length });
  }
  n++;
  return Promise.resolve({ ok: true, output_path: '/song/restored/take-restored-' + n + '.wav' });
} };
(async function () {
  await HX.restoration.open({ clip: clip, track: track });
  await HX.restoration.apply();
  await HX.restoration.apply();
  var op2 = history[1][0];
  HX.opHandlers[op2.param].apply(op2, op2.before);
  HX.opHandlers[op2.param].send(op2, op2.before);
  console.log(JSON.stringify({ swapRegions: swaps.map(function (s) { return s.region_id; }), undoCalls: mcpCalls }));
})().catch(function (e) { console.error(e); process.exit(1); });
"""
        )
        proc = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8",
                              timeout=_timeouts.scaled(30))
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        got = json.loads([ln for ln in proc.stdout.splitlines() if ln.startswith("{")][-1])
        self.assertEqual(got["swapRegions"], ["c1", "r-1"])
        self.assertEqual(got["undoCalls"], [
            ["region_mute", {"region_id": "r-1", "muted": False}],
            ["region_mute", {"region_id": "r-2", "muted": True}],
        ])


class V240SecurityAndHardeningRegressions(unittest.TestCase):
    def test_synth_patch_id_rejects_trailing_newline_bypass_and_sets_warp_off(self):
        from hypnomix.app import daw_synth_ipc as DSI

        for bad in ("warm_sub\n", "con\n", "ok_id\n", "nul\r\n"):
            with self.assertRaises(DSI.PatchError):
                DSI.check_patch_id(bad)
        hb = DSI.to_hypnobass_params(DSI.builtin_patch("warm_sub"))["params"]
        self.assertEqual(hb["osc1.warp_mode"], 0)
        self.assertEqual(hb["osc1.warp_amt"], 0.0)

    def test_huge_int_overflow_returns_400_across_all_v240_routes(self):
        from hypnomix.app import daw as DW

        huge = 10 ** 400
        code, res = DW.handle_post("/api/daw/synth-patches/tweak", {"patch_id": "warm_sub", "delta": {"filter": {"cutoff_hz": huge}}})
        self.assertEqual(code, 400, res)
        code, res = DW.handle_post("/api/daw/countermelody/generate", {
            "melody_notes": [{"pitch": 60, "start_beat": 0, "duration_beats": 1, "velocity": 80}],
            "beats_per_bar": huge,
        })
        self.assertEqual(code, 400, res)
        code, res = DW.handle_post("/api/daw/scala/parse", {"preset": "12tet", "root_hz": huge})
        self.assertEqual(code, 400, res)
        td = tempfile.mkdtemp(prefix="hx-ovf-")
        self.addCleanup(shutil.rmtree, td, True)
        song = Path(os.path.realpath(td)) / "song"
        take = _silence(song / "restored" / "t.wav")
        code, res = R.handle_swap_live({"session_dir": str(song), "restored_path": str(take), "start_beat": huge})
        self.assertEqual(code, 400, res)

    def test_restoration_swap_refuses_uppercase_preview_and_fake_wav_and_missing_dir_404(self):
        td = tempfile.mkdtemp(prefix="hx-sec-")
        self.addCleanup(shutil.rmtree, td, True)
        song = Path(os.path.realpath(td)) / "song"
        song.mkdir(parents=True)
        # Missing restored/ folder gives friendly 404 without raw OS path leak
        code, res = R.handle_swap_live({"session_dir": str(song), "restored_path": str(song / "restored" / "missing.wav")})
        self.assertEqual(code, 404, res)
        self.assertNotIn("Errno", res["error"])
        # Case-insensitive PREVIEW refusal
        prev = _silence(song / "restored" / "PREVIEW" / "p.wav")
        code, res = R.handle_swap_live({"session_dir": str(song), "restored_path": str(prev)})
        self.assertEqual(code, 400, res)
        self.assertIn("preview", res["error"].lower())
        # Non-audio text masquerading as .wav refused via sf.info
        fake = song / "restored" / "notaudio.wav"
        fake.write_text("hello world not a wav", encoding="utf-8")
        code, res = R.handle_swap_live({"session_dir": str(song), "restored_path": str(fake)})
        self.assertEqual(code, 400, res)
        self.assertIn("could not be read", res["error"].lower())

    def test_wrong_http_methods_return_405_and_chords_cap_and_ascii_scala(self):
        from hypnomix.app import daw as DW
        from hypnomix.app import daw_tempo_map as DTM
        from hypnomix.create import countermelody as CM
        from hypnomix.create import scala_tuning as ST

        for path in ("/api/daw/countermelody/generate", "/api/daw/scala/parse",
                     "/api/daw/style-dna/scan", "/api/daw/style-dna/save-profile",
                     "/api/daw/restoration/swap-live"):
            code, _ = DW.handle_get(path, {}, "tok")
            self.assertEqual(code, 405, path)
        for path in ("/api/daw/phaseit/status", "/api/daw/restoration/status"):
            code, _ = DW.handle_post(path, {})
            self.assertEqual(code, 405, path)
        code, _ = DTM.handle("POST", "/api/daw/tempo-map/phaseit/status", {})
        self.assertEqual(code, 405)

        # MAX_CHORDS cap
        code, res = DW.handle_post("/api/daw/countermelody/generate", {
            "melody_notes": [{"pitch": 60, "start_beat": 0, "duration_beats": 1, "velocity": 80}],
            "chords": ["C"] * (CM.MAX_CHORDS + 1),
        })
        self.assertEqual(code, 400, res)
        # Non-ASCII digits rejected in Scala .scl
        with self.assertRaises(ValueError):
            ST.parse_scl("Arabic digits\n 1\n ١٢٠٠.٠\n")


if __name__ == "__main__":
    unittest.main()
