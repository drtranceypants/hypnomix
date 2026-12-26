"""Genre mastering presets with "Preserve Human Dynamics", quick status checks, steady note generation,
and the phone page's Light / Dark / Auto colours."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from hypnomix.app import daw_generate as DG
from hypnomix.app import daw_stems as DS
from hypnomix.app import masterchain as MC
from hypnomix.ears import separate as ES
from hypnomix.store.human_profile import HumanFeelProfile
from tests import _timeouts
from tests._fixtures import Patches

REPO = Path(__file__).resolve().parent.parent
MOBILE = REPO / "hypnomix" / "app" / "daw" / "mobile"
GENRES = [
    "indie-folk", "acoustic-songwriter", "modern-rock", "classic-rock", "hip-hop-boom-bap", "modern-trap",
    "trance-uplifting", "house-club", "techno-dark", "dubstep-bass", "pop-radio", "rnb-neo-soul", "jazz-trio",
    "lofi-tape", "country-americana", "metal-heavy", "ambient-cinematic", "funk-groove", "punk-garage",
    "orchestral-score",
]


class OwnHome(unittest.TestCase):
    """Nothing here reads or writes the real ~/.hypnomix. `self.mp` undoes every change it makes."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.mp = Patches()
        self.addCleanup(self.forget)
        self.mp.setenv("HYPNOMIX_HOME", str(self.home))
        self.mp.setattr(MC, "home", lambda: self.home / "master-chains")
        for name in ("HYPNOMIX_STEMS_BIN", "HYPNOMIX_STEMS_MODELS_DIR", "HYPNOMIX_STEMS_BACKEND"):
            self.mp.delenv(name, raising=False)
        DS.clear_backend_cache()
        DG.clear_model_cache()

    def forget(self) -> None:
        self.mp.undo()
        DS.clear_backend_cache()
        DG.clear_model_cache()


def settings(genre: str, human: float = 0.8, guidance: object = None) -> dict:
    return MC.resolve_automix_preset(genre, human, guidance)["settings"]


def values(preset: dict, stage: str) -> dict:
    s = next(s for s in preset["stages"] if s["name"] == stage)
    return {row[0][0]: row[1] for row in s["set"]}


# ---------------------------------------------------------------- the genre presets
class GenrePresets(OwnHome):
    def test_all_twenty_genres_are_listed_in_order_with_plain_words(self) -> None:
        menu = MC.list_automix_genres()
        assert [g["id"] for g in menu] == GENRES
        assert len({g["label"] for g in menu}) == 20
        for g in menu:
            assert g["human_dynamics"] == 0.80 and 30 <= len(g["description"]) <= 90 and g["family"]
            words = (g["label"] + " " + g["description"]).lower()
            for jargon in ("lufs", "dbtp", "ratio", "threshold", "transient", "saturat", "compress", "_"):
                assert jargon not in words, (g["id"], jargon)

    def test_every_genre_builds_the_stock_devices_with_gentle_settings(self) -> None:
        for genre in GENRES:
            with self.subTest(genre=genre):
                for human in (0.0, 0.8, 1.0):
                    p = MC.resolve_automix_preset(genre, human)
                    json.dumps(p, allow_nan=False)
                    assert [s["device"] for s in p["stages"]] == [s["device"] for s in MC.STOCK["stages"]]
                    for mine, stock in zip(p["stages"], MC.STOCK["stages"]):
                        known = {n for row in stock["set"] for n in row[0]} | {"Ceiling"}
                        for names, value, how in mine["set"]:
                            assert set(names) <= known and how in ("raw", "disp", "item") and value is not None
                    s, glue = p["settings"], values(p, "Glue")
                    assert glue["Ratio"] in (2, 4, 10) and glue["Attack"] in (0.01, 0.1, 0.3, 1, 3, 10, 30)
                    assert 0 < glue["Dry/Wet"] <= 100
                    assert 1.0 < s["compression_ratio"] <= 4.0 and 0 < s["max_squeeze_db"] <= 4.0
                    assert -1.5 <= s["limiter_ceiling_db"] <= -1.0, "room for the peaks an AAC or MP3 copy adds"
                    assert 0 <= s["limiter_drive_db"] <= 6.0 and -21 <= s["target_lufs"] <= -8
                    assert max(abs(s[k]) for k in ("low_shelf_db", "low_mid_db", "presence_db", "high_shelf_db")) <= 2.0
                    assert all(abs(p["mix"][k]) <= 1.5 for k in ("vocals_db", "drums_db", "bass_db", "music_db"))

    def test_more_human_dynamics_is_always_gentler(self) -> None:
        for genre in GENRES:
            with self.subTest(genre=genre):
                for guidance in (None, {"tag_counts": {"too_robotic": 2}, "dsp_params": {"dynamics_preserve": 0.9, "warmth_tilt_db": 1.5}}):
                    runs = [MC.resolve_automix_preset(genre, i / 20, guidance) for i in range(21)]
                    for a, b in zip(runs, runs[1:]):
                        x, y = a["settings"], b["settings"]
                        for falls in ("compression_ratio", "max_squeeze_db", "limiter_drive_db"):
                            assert y[falls] < x[falls], falls
                        for falls in ("limiter_ceiling_db", "target_lufs"):
                            assert y[falls] <= x[falls], falls
                        for rises in ("transient_preservation", "threshold_db", "attack_ms"):
                            assert y[rises] >= x[rises], rises
                        # The same in what Live is told: how firmly the blended Glue Compressor holds on
                        slope = [(1 - 1 / v["Ratio"]) * v["Dry/Wet"] for v in (values(a, "Glue"), values(b, "Glue"))]
                        assert slope[1] <= slope[0] + 0.06
                    assert runs[-1]["settings"]["limiter_ceiling_db"] < runs[0]["settings"]["limiter_ceiling_db"]

    def test_default_and_unreadable_amounts(self) -> None:
        default = MC.resolve_automix_preset("pop-radio")
        assert default["human_dynamics"] == 0.80
        assert MC.apply_human_profile_to_master("pop-radio", 0.80) == default
        for odd in (None, "loads", float("nan"), float("inf"), [], {}):
            assert MC.resolve_automix_preset("pop-radio", odd) == default
        assert settings("pop-radio", 7) == settings("pop-radio", 1) and settings("pop-radio", -3) == settings("pop-radio", 0)
        assert settings("pop-radio", "0.5") == settings("pop-radio", 0.5)

    def test_names_are_forgiving_and_unknown_ones_are_refused(self) -> None:
        for name in ("rnb-neo-soul", "R&B & Neo-Soul", "RNB_neo soul", " rnb-neo-soul "):
            assert MC.resolve_automix_preset(name)["id"] == "rnb-neo-soul", name
        for name in ("polka", "", None, "../../etc", 5):
            with self.assertRaises(KeyError):
                MC.resolve_automix_preset(name)

    def test_each_answer_is_a_copy(self) -> None:
        p = MC.resolve_automix_preset("jazz-trio")
        p["stages"][0]["set"][0][1] = p["mix"]["vocals_db"] = p["settings"]["high_shelf_db"] = 99
        MC.list_automix_genres()[0]["label"] = "changed"
        again = MC.resolve_automix_preset("jazz-trio")
        assert again["stages"][0]["set"][0][1] == 1 and again["mix"]["vocals_db"] == 0.5
        assert MC.list_automix_genres()[0]["label"] == "Indie Folk"

    def test_genre_list_includes_exact_target_lufs_and_ui_avoids_n_plus_1(self) -> None:
        menu = MC.list_automix_genres()
        assert len(menu) == 20
        for g in menu:
            assert isinstance(g["target_lufs"], (int, float))
            status, detail = MC.handle_get("/api/master/chain/genre", {"genre_id": g["id"]})
            assert status == 200
            assert g["target_lufs"] == detail["settings"]["target_lufs"], g["id"]

        js_path = REPO / "hypnomix" / "app" / "daw" / "js" / "automix_genres.js"
        js_text = js_path.read_text(encoding="utf-8")
        assert "g.target_lufs" in js_text
        if shutil.which("node"):
            script = r"""
const fs = require('fs');
const genres = JSON.parse(process.argv[2]);
const gets = [], posts = [];
class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.dataset = {}; this.hidden = false; this.options = []; this.textContent = ''; this.value = ''; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k.startsWith('data-')) this.dataset[k.slice(5)] = String(v); }
  getAttribute(k) { return this.attrs[k] || null; }
  append(...kids) { for (const k of kids) if (k && typeof k === 'object') this.children.push(k); }
  replaceChildren(...kids) { this.children = []; this.append(...kids); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  focus() {}
  contains() { return false; }
  classList = { toggle() {}, add() {}, remove() {} };
}
const document = {
  body: new El('body'), activeElement: null,
  createElement: (t) => new El(t),
  createElementNS: (_, t) => new El(t),
  addEventListener() {}, removeEventListener() {},
};
globalThis.document = document;
globalThis.window = globalThis;
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.HX = {
  S: {},
  h: (spec, attrs, ...kids) => {
    const tag = String(spec).split(/[.#]/)[0] || 'div';
    const el = new El(tag);
    if (attrs) Object.keys(attrs).forEach((k) => { if (k === 'hidden') el.hidden = !!attrs[k]; else if (typeof attrs[k] !== 'function') el.setAttribute(k, attrs[k]); });
    el.append(...kids);
    return el;
  },
  api: {
    get: (url) => {
      gets.push(url);
      if (url === '/api/master/chain/genres') return Promise.resolve({ genres, human_dynamics: 0.8 });
      return Promise.resolve({ settings: { target_lufs: -14.0 } });
    },
    post: (url, body) => {
      posts.push(url);
      return Promise.resolve({
        id: body.genre_id, label: 'Indie Folk', human_dynamics: 0.8, learned: [], mix: {},
        settings: { compression_ratio: 1.4, threshold_db: -10, max_squeeze_db: 1.0, limiter_ceiling_db: -1.4, limiter_drive_db: 1.0, transient_preservation: 0.88, attack_ms: 25, target_lufs: -15.6, low_cut_hz: 28, low_shelf_db: 0, low_mid_db: 0, presence_db: 0, high_shelf_db: 0, warmth_drive_db: 0.5, warmth_wet_pct: 20, width_pct: 100, bass_mono_hz: 100 },
      });
    },
  },
};
(0, eval)(fs.readFileSync(process.argv[1], 'utf8'));
HX.automixGenres.open();
const deadline = Date.now() + 2000;
(function wait() {
  if (posts.length > 0 || Date.now() >= deadline) {
    console.log(JSON.stringify({ gets, posts }));
    return;
  }
  setTimeout(wait, 15);
})();
"""
            run = subprocess.run(
                ["node", "-e", script, str(js_path), json.dumps(menu)],
                capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30), check=True,
            )
            out = json.loads(run.stdout)
            assert out["gets"] == ["/api/master/chain/genres"], f"expected 0 per-genre GETs, got {out['gets']}"
            assert out["posts"] == ["/api/master/chain/genre"], out["posts"]


# ---------------------------------------------------------------- what the artist's feedback does
def profile(folder: Path, *tags: str, feel: float | None = None) -> HumanFeelProfile:
    prof = HumanFeelProfile(artist_id="ana", project_id="song", base_dir=folder)
    if feel is not None:
        prof.update_preferences(human_feel_preserve=feel)
    for i, tag in enumerate(tags):
        prof.record_feedback(tool="automix", action_id=f"a{i}", rating="keep", tags=[tag])
    return prof


class ArtistFeedback(OwnHome):
    def test_warmer_tone_softens_the_highs_a_little(self) -> None:
        for genre in GENRES:
            with self.subTest(genre=genre):
                plain, warm = settings(genre), settings(genre, 0.8, profile(self.tmp / genre, "warmer_tone").compute_prompt_guidance("automix"))
                assert 0 < plain["high_shelf_db"] - warm["high_shelf_db"] <= 1.5
                assert 0 <= plain["presence_db"] - warm["presence_db"] <= 0.6
                assert warm["low_shelf_db"] == plain["low_shelf_db"]

    def test_too_robotic_eases_the_compression(self) -> None:
        for genre in GENRES:
            with self.subTest(genre=genre):
                guidance = profile(self.tmp / genre, "too_robotic", "too_robotic").compute_prompt_guidance("automix")
                plain, eased = settings(genre), settings(genre, 0.8, guidance)
                assert 1.0 < eased["compression_ratio"] < plain["compression_ratio"]
                assert plain["max_squeeze_db"] * 0.5 < eased["max_squeeze_db"] < plain["max_squeeze_db"]

    def test_feedback_never_makes_a_master_firmer_and_stays_gentle(self) -> None:
        tags = ["warmer_tone", "too_robotic", "too_loud", "too_bright", "keep_my_timing"] * 12
        p = MC.resolve_automix_preset("dubstep-bass", 0.2, profile(self.tmp, *tags).compute_prompt_guidance("automix"))
        plain = settings("dubstep-bass", 0.2)
        for key in ("compression_ratio", "max_squeeze_db", "limiter_drive_db", "target_lufs", "high_shelf_db"):
            assert p["settings"][key] < plain[key], key
        assert plain["high_shelf_db"] - p["settings"]["high_shelf_db"] <= 1.51
        assert p["settings"]["limiter_drive_db"] > plain["limiter_drive_db"] * 0.4
        assert len(p["learned"]) == 4 and all(len(line) < 110 for line in p["learned"])

    def test_an_untouched_profile_or_odd_guidance_changes_nothing(self) -> None:
        fresh = profile(self.tmp).compute_prompt_guidance("automix")
        for human in (0.0, 0.8):
            plain = MC.resolve_automix_preset("indie-folk", human)
            for nothing in (fresh, {}, [], "warm", {"dsp_params": None, "tag_counts": "x"}, {"tags": 3},
                            {"tag_counts": {"too_robotic": "x", "warmer_tone": float("nan")}}):
                assert MC.resolve_automix_preset("indie-folk", human, nothing) == plain
        assert plain["learned"] == []

    def test_a_human_feel_the_artist_chose_counts_even_before_any_feedback(self) -> None:
        chosen = profile(self.tmp, feel=0.95).compute_prompt_guidance("automix")
        plain, eased = settings("modern-rock", 0.4), settings("modern-rock", 0.4, chosen)
        assert eased["compression_ratio"] < plain["compression_ratio"]
        assert eased["transient_preservation"] > plain["transient_preservation"]
        assert settings("modern-rock", 1.0, chosen) == settings("modern-rock", 1.0), "never firmer than asked"

    def test_guidance_can_be_the_profile_itself_or_plain_tags(self) -> None:
        prof = profile(self.tmp, "warmer_tone")
        assert settings("pop-radio", 0.8, prof) == settings("pop-radio", 0.8, prof.compute_prompt_guidance("automix"))
        assert settings("pop-radio", 0.8, {"tags": ["too_robotic"]})["compression_ratio"] < settings("pop-radio")["compression_ratio"]


# ---------------------------------------------------------------- everything that was there before
class NothingElseChanged(OwnHome):
    def test_the_stock_chain_and_saved_templates_work_as_before(self) -> None:
        assert MC.names() == ["HypnoMix stock"] and MC.load("hypnomix STOCK") is MC.STOCK
        assert MC.handle_get("/api/master/chains", {}) == (200, {"chains": ["HypnoMix stock"]})
        assert MC.handle_get("/api/master/chain", {})[1] is MC.STOCK
        assert MC.handle_get("/api/master/chain", {"name": "polka"})[0] == 404
        assert MC.handle_get("/api/other", {}) is None and MC.handle_post("/api/other", {}) is None
        eq = values(MC.STOCK, "Tone")
        MC.resolve_automix_preset("lofi-tape")
        assert values(MC.STOCK, "Tone") == eq and all(eq[f"{i} Gain A"] == 0 for i in range(1, 6))
        # A template saved under a genre's name is still the one you get
        mine = {"devices": [{"cls": "Limiter", "params": []}]}
        assert MC.handle_post("/api/master/chain", {"name": "pop-radio", "chain": mine})[0] == 200
        assert MC.load("pop-radio")["devices"] == mine["devices"] and MC.names() == ["HypnoMix stock", "pop-radio"]
        assert MC.handle_post("/api/master/chain/delete", {"name": "pop-radio"}) == (200, {"deleted": True})
        assert MC.load("pop-radio")["id"] == "pop-radio"

    def test_the_app_can_list_and_fetch_genres(self) -> None:
        status, menu = MC.handle_get("/api/master/chain/genres", {})
        assert status == 200 and [g["id"] for g in menu["genres"]] == GENRES and menu["human_dynamics"] == 0.8
        got = MC.handle_get("/api/master/chain/genre", {"id": "jazz-trio", "human_dynamics": "0.5"})
        assert got == (200, MC.resolve_automix_preset("jazz-trio", 0.5))
        assert MC.handle_post("/api/master/chain/genre", {"genre_id": "jazz-trio", "human_dynamics": 0.5}) == got
        warm = {"tags": ["warmer_tone"]}
        assert MC.handle_post("/api/master/chain/genre", {"genre_id": "jazz-trio", "profile_guidance": warm})[1]["learned"]
        status, error = MC.handle_get("/api/master/chain/genre", {"id": "polka"})
        assert status == 404 and error["genres"] == GENRES
        assert MC.handle_get("/api/master/chain/genre", {})[0] == 404
        # The artist's saved feedback is used only when asked for
        from hypnomix.store import human_profile as HP
        prof = profile(self.home, "warmer_tone")
        self.mp.setattr(HP, "get_profile", lambda *a, **k: prof)
        ask = {"id": "jazz-trio", "use_profile": "1"}
        assert MC.handle_get("/api/master/chain/genre", ask)[1]["learned"]
        assert not MC.handle_get("/api/master/chain/genre", {"id": "jazz-trio"})[1]["learned"]
        self.mp.setattr(HP, "get_profile", lambda *a, **k: 1 / 0)
        assert MC.handle_get("/api/master/chain/genre", ask) == (200, MC.resolve_automix_preset("jazz-trio"))

    def test_the_command_line_lists_and_shows_genres(self) -> None:
        def said(*argv: str) -> str:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                MC.main(list(argv))
            return out.getvalue()

        assert [line.split()[0] for line in said("genres").splitlines()] == GENRES
        firm = said("show", "Radio Pop", "--human", "0")
        assert "Radio Pop" in firm and "Glue Compressor" in firm
        assert firm != said("show", "pop-radio", "--human", "1")
        assert said("list").startswith("HypnoMix stock   (built in)\n\nsaved templates")
        with self.assertRaises(SystemExit):
            said("show", "polka")


# ---------------------------------------------------------------- status checks: quick, and never out of date
def counted(mp: Patches, module: object, name: str, answer: object) -> list:
    calls: list = []
    mp.setattr(module, name, lambda *a, **k: calls.append(a) or (answer(*a) if callable(answer) else answer))
    return calls


class StatusChecks(OwnHome):
    def test_repeated_stem_checks_look_once(self) -> None:
        calls = counted(self.mp, ES, "native_available", True)
        for _ in range(50):
            status, body = DS.handle_get("/api/daw/separate-stems", {})
            assert (status, body["backend"], body["ml_available"]) == (200, "stems.cpp", True)
        assert len(calls) == 1
        DS.active_backend("4stem")
        assert len(calls) == 2, "each mode has its own answer"
        DS.active_backend(fresh=True)
        assert len(calls) == 3, "a split itself always looks again"

    def test_stem_answer_is_dropped_when_anything_it_depends_on_changes(self) -> None:
        self.mp.setattr(ES.tools, "bundled_bin", lambda: None)
        self.mp.setattr(ES.shutil, "which", lambda *a, **k: None)
        self.mp.setattr(importlib.util, "find_spec", lambda *a, **k: None)
        self.mp.setattr(DS, "BACKEND_CACHE_S", 3600.0)   # so only a noticed change can explain a new answer
        assert DS.active_backend() == "none"
        (self.home / "bin").mkdir()
        (self.home / "bin" / ("stems-split.exe" if sys.platform == "win32" else "stems-split")).write_bytes(b"x")
        assert DS.active_backend() == "none"
        models = self.home / "models" / "stems"
        models.mkdir(parents=True)
        (models / ES.NATIVE_MODEL_CANDIDATES["4stem"][0]).write_bytes(b"x")
        assert DS.active_backend() == "stems.cpp", "a model installed a moment ago"
        self.mp.setenv("HYPNOMIX_STEMS_BACKEND", "python")
        assert DS.active_backend() == "none", "a setting changed"
        self.mp.setattr(importlib.util, "find_spec", lambda name, *a: object() if name == "demucs" else None)
        assert DS.active_backend() == "audio-separator"

    def test_a_package_installed_a_moment_ago_is_seen(self) -> None:
        site = self.tmp / "site"
        site.mkdir()
        self.mp.syspath_prepend(str(site))
        self.mp.setattr(ES, "native_available", lambda *a: False)
        self.mp.setattr(DS, "BACKEND_CACHE_S", 3600.0)
        self.mp.setattr(DG, "MODEL_CACHE_S", 3600.0)
        if DS.active_backend() == "none":
            (site / "demucs").mkdir()
            (site / "demucs" / "__init__.py").write_text("", encoding="utf-8")
            assert DS.active_backend() == "audio-separator"
        if not DG.local_models()["musicgen"]:
            (site / "audiocraft").mkdir()
            (site / "audiocraft" / "__init__.py").write_text("", encoding="utf-8")
            assert DG.local_models()["musicgen"] is True

    def test_a_kept_answer_runs_out(self) -> None:
        clock = [100.0]
        self.mp.setattr(DS.time, "monotonic", lambda: clock[0])
        calls = counted(self.mp, ES, "native_available", True)
        DS.active_backend()
        clock[0] += DS.BACKEND_CACHE_S - 0.01
        DS.active_backend()
        assert len(calls) == 1
        clock[0] += 0.02
        DS.active_backend()
        assert len(calls) == 2

    def test_generator_status_looks_once_and_sees_new_weights(self) -> None:
        self.mp.setattr(importlib.util, "find_spec", lambda *a, **k: None)
        self.mp.setattr(DG, "MODEL_CACHE_S", 3600.0)
        ready = lambda: {e["id"]: e["ready"] for e in DG.get_status()["engines"]}
        assert ready().get("ace-step", False) is False
        real, calls = DG._detect_local_model, []
        self.mp.setattr(DG, "_detect_local_model", lambda n, p: calls.append(p) or real(n, p))
        for _ in range(20):
            ready()
        assert len(calls) == len(DG._LOCAL_MODELS)
        weights = self.home / "models" / "ace-step"
        weights.mkdir(parents=True)
        assert ready().get("ace-step", False) is False, "an empty folder is not a model"
        was = weights.stat()
        (weights / "model.safetensors").write_bytes(b"x")
        os.utime(weights, ns=(was.st_atime_ns, was.st_mtime_ns))   # as on Windows, where the clock ticks slowly
        assert ready().get("ace-step", False) is True
        DG.local_models()["ace_step"] = False
        assert ready().get("ace-step", False) is True, "callers get a copy"

    def test_a_model_is_seen_when_the_folder_time_did_not_move(self) -> None:
        """Windows' clock can tick as slowly as every 16 ms: a file written right after its folder leaves the folder's
        time as it was. The kept answer then has to go by what is in the folder, both ways."""
        self.mp.setattr(importlib.util, "find_spec", lambda *a, **k: None)
        self.mp.setattr(DG, "MODEL_CACHE_S", 3600.0)
        weights = self.home / "models" / "ace-step"
        weights.mkdir(parents=True)
        before = os.stat(weights)
        same_time = lambda: os.utime(weights, ns=(before.st_atime_ns, before.st_mtime_ns))
        same_time()
        assert DG.local_models()["ace_step"] is False
        (weights / "model.safetensors").write_bytes(b"x")
        same_time()
        assert DG.local_models()["ace_step"] is True
        (weights / "model.safetensors").unlink()
        same_time()
        assert DG.local_models()["ace_step"] is False

    def test_kept_answers_are_quicker_than_looking(self) -> None:
        def median_ms(fn: object, n: int = 150) -> float:
            times = []
            for _ in range(n):
                t = time.perf_counter()
                fn()
                times.append((time.perf_counter() - t) * 1000)
            return statistics.median(times)

        # Compared with each other, not with a clock: this also has to pass on a busy build machine
        assert median_ms(DS.active_backend) < median_ms(lambda: DS._detect_backend(None))
        assert median_ms(lambda: DS.handle_get("/api/daw/separate-stems", {})) < 25


# ---------------------------------------------------------------- note generation: quicker, the same notes
def plain_fill(notes: list, thinned: list, *, role_id: str, bars: int, beats_per_bar: float) -> list:
    """The rule for a bar's last beat, written the slow and obvious way."""
    drums = role_id in ("drums", "percussion")
    out = [dict(n) for n in notes]
    for b in range(bars):
        end = (b + 1) * beats_per_bar
        beat = max(b * beats_per_bar, end - 1.0)
        if any(n["start"] < end - 0.01 and (n["start"] >= beat - 0.06 or (not drums and n["start"] + n["dur"] > beat + 0.05))
               for n in out):
            continue
        spare = next((n for n in thinned if beat - 0.01 <= n["start"] < end - 0.01), None)
        held = None if drums else max((n for n in out if n["start"] < beat), key=lambda n: n["start"], default=None)
        if spare is not None:
            out.append({**spare, "vel": max(24, int(spare["vel"] * 0.85))})
        elif held is not None:
            held["dur"] = round(end - held["start"], 4)
        elif drums:
            out.append({"pitch": 70 if role_id == "percussion" else 42, "start": round(beat, 4), "dur": 0.15, "vel": 44})
    return sorted(out, key=lambda n: (n["start"], n["pitch"]))


class NoteGeneration(OwnHome):
    def test_last_beats_are_filled_as_the_plain_rule_says(self) -> None:
        rng = random.Random(11)
        for _ in range(1500):
            bars, bpb = rng.randint(1, 12), rng.choice([1.0, 1.5, 2.5, 3.0, 4.0, 7.0])
            notes = sorted(({"pitch": rng.randint(36, 80), "start": round(rng.uniform(0, bars * bpb) * 4) / 4,
                             "dur": rng.choice([0.1, 0.5, 2.0, 6.0]), "vel": rng.randint(30, 120)}
                            for _ in range(rng.randint(0, bars * 3))), key=lambda n: n["start"])
            kept = [n for n in notes if rng.random() < 0.6]
            thinned = [n for n in notes if not any(n is k for k in kept)]
            before = json.dumps([kept, thinned])
            want = dict(role_id=rng.choice(["drums", "percussion", "bass", "keys"]), bars=bars, beats_per_bar=bpb)
            assert DG._fill_trailing_beats(kept, thinned, **want) == plain_fill(kept, thinned, **want)
            assert json.dumps([kept, thinned]) == before, "the notes passed in are left alone"

    def test_velocity_draw_is_the_same_as_randint(self) -> None:
        notes = [{"pitch": 60, "start": float(i), "dur": 0.5, "vel": 70} for i in range(64)]
        guidance = {"dsp_params": {"velocity_jitter": 9, "dynamics_preserve": 0.8, "humanize_ms": 0.0, "density_cap": 1.0}}
        got = DG._apply_human_guidance_to_notes(notes, guidance, bpm=120, rng=random.Random(3), start_beat_offset=0.0,
                                                length_beats=64.0, follow_human_groove=True, role_id="keys")
        rng, span = random.Random(3), int(round(9 * (0.6 + 0.5 * 0.8)))
        assert [n["vel"] for n in got] == [70 + rng.randint(-span, span) for _ in range(64)]

    def test_long_selections_do_not_slow_down_out_of_proportion(self) -> None:
        def ms(bars: int) -> float:
            times = []
            for _ in range(9):
                t = time.perf_counter()
                for role in DG.SELECTION_ROLES:
                    out = DG.generate_selection_part({"start_bar": 1, "end_bar": bars, "role": role, "seed": "x"}, base_dir=self.tmp)
                    assert len(out["take_lanes"]) == 3
                times.append((time.perf_counter() - t) * 1000)
            return min(times)

        assert ms(64) < ms(8) * 8 * 1.6


# ---------------------------------------------------------------- the phone page
def declarations(block: str) -> dict[str, str]:
    return dict(re.findall(r"([\w-]+):\s*([^;]+);", re.sub(r"/\*.*?\*/", "", block, flags=re.S)))


def stylesheet() -> str:
    return (MOBILE / "mobile.css").read_text(encoding="utf-8")


def themes(css: str) -> tuple[dict, dict, dict]:
    dark = re.search(r"\n:root \{(.*?)\n\}", css, re.S).group(1)
    auto = re.search(r'prefers-color-scheme: light\) \{\s*:root:not\(\[data-theme="dark"\]\) \{(.*?)\}', css, re.S).group(1)
    chosen = re.search(r'\n:root\[data-theme="light"\] \{(.*?)\n\}', css, re.S).group(1)
    return declarations(dark), declarations(auto), declarations(chosen)


def rgb(value: str, under: tuple = (0, 0, 0)) -> tuple:
    if value.startswith("#"):
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))
    r, g, b, a = (float(x) for x in re.search(r"\((.*)\)", value).group(1).split(","))
    return tuple(c * a + u * (1 - a) for c, u in zip((r, g, b), under))


def contrast(a: tuple, b: tuple) -> float:
    def light(c: tuple) -> float:
        r, g, b = ((v / 255 / 12.92) if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in c)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class PhonePage(OwnHome):
    def test_light_is_the_same_chosen_or_automatic_and_covers_every_colour(self) -> None:
        css = stylesheet()
        dark, auto, chosen = themes(css)
        assert auto == chosen
        shared = {"--m-acc", "--m-cyan", "--m-on-fill", "--m-font", "--m-mono"}
        assert set(dark) - set(chosen) == shared and set(chosen) <= set(dark)
        assert (dark["color-scheme"], chosen["color-scheme"]) == ("dark", "light")
        rest = css[css.index("* {\n"):]
        used = set(re.findall(r"var\((--m-[\w-]+)\)", rest))
        assert used <= set(dark), "every colour used has a value"
        stray = [c for c in re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)", rest) if c not in (
            "rgba(245, 166, 35, 0.7)", "rgba(0, 0, 0, 0.5)")]     # the brand dot's glow, the toast's shadow
        assert stray == [], "colours belong in the theme lists"

    def test_text_is_readable_in_both_themes(self) -> None:
        for which in [0, 2]:
            with self.subTest(which=which):
                css = stylesheet()
                dark = themes(css)[0]
                t = {**dark, **themes(css)[which]}
                plain = {k: rgb(t[k]) for k in ("--m-bg", "--m-surface", "--m-elev", "--m-field", "--m-well", "--m-key")}
                for ground, colour in plain.items():
                    for text in ("--m-tx0", "--m-tx1", "--m-tx2", "--m-acc-tx", "--m-cyan-tx"):
                        assert contrast(rgb(t[text]), colour) >= 4.5, (text, ground)
                    for soft, text in (("--m-acc-soft", "--m-acc-tx"), ("--m-cyan-soft", "--m-cyan-tx"), ("--m-rec-soft", "--m-tx2")):
                        if ground in ("--m-surface", "--m-elev", "--m-bg"):
                            assert contrast(rgb(t[text]), rgb(t[soft], colour)) >= 4.5, (text, soft, ground)
                assert contrast(rgb(t["--m-error"]), plain["--m-surface"]) >= 4.5
                for fill in ("--m-acc", "--m-cyan"):
                    assert contrast(rgb(t["--m-on-fill"]), rgb(t[fill])) >= 4.5
                for text in ("--m-tx0", "--m-tx1"):
                    for ground in ("--m-rec-hi", "--m-rec-lo", "--m-rec-on-hi", "--m-rec-on-lo"):
                        assert contrast(rgb(t[text]), rgb(t[ground])) >= 4.5, (text, ground)
                assert contrast(rgb(t["--m-field-line"]), plain["--m-field"]) >= 3.0, "the edge of a field can be seen"

    def test_phone_page_has_the_theme_button_ring_and_song_details(self) -> None:
        css = stylesheet()
        html = (MOBILE / "mobile.html").read_text(encoding="utf-8")
        js = (MOBILE / "mobile.js").read_text(encoding="utf-8")
        ids = re.findall(r'\bid="([^"]+)"', html)
        assert len(ids) == len(set(ids))
        asked = set(re.findall(r"getElementById\('([^']+)'\)", js))
        assert asked <= set(ids), asked - set(ids)
        assert {"mBtnTheme", "mRecRing", "mInfoBpm", "mInfoKey", "mInfoSig"} <= asked and "Human-First" in html
        head = html[:html.index("</head>")]
        assert re.search(r'<script type="module" src="\./mobile\.js" blocking="render">', head), "no flash of the other theme"
        assert not re.search(r"<script(?![^>]*\bsrc=)", html), "the site's security policy blocks scripts in the page"
        bars = dict(re.findall(r'<meta name="theme-color" content="(#\w+)" media="\(prefers-color-scheme: (\w+)\)"', html))
        dark, _, light = themes(css)
        assert bars == {dark["--m-bg"]: "dark", light["--m-bg"]: "light"}
        assert f"light: '{light['--m-bg']}', dark: '{dark['--m-bg']}'" in js
        assert "prefers-reduced-motion: reduce" in css and "prefers-reduced-motion: reduce" in js
        assert re.search(r"font-size: 16px; /\* smaller and iOS zooms", css)
        named = js[js.index("field.addEventListener('change'"):js.index("const barAt")]
        assert "syncPresenceAndComments();" in named, "a name just typed is shown to the others at once"
        for side in ("top", "right", "bottom", "left"):
            assert css.count(f"safe-area-inset-{side}") >= 2

    def test_saved_copy_is_renewed_and_the_two_copies_match(self) -> None:
        assert "'hypnodaw-mobile-shell-v8'" in (MOBILE / "sw.js").read_text(encoding="utf-8")
        run = subprocess.run([sys.executable, str(REPO / "scripts" / "sync_mobile_pwa.py"), "--check"], capture_output=True,
                             text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"}, check=False)
        assert run.returncode == 0, run.stdout + run.stderr


if __name__ == "__main__":
    unittest.main()
