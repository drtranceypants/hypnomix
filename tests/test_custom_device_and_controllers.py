"""Tests for dynamic Store AI Registry, Custom Instrument/FX Builder, and MIDI Controller Auto-Mapping."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from hypnomix.app import daw_app_tools as DAT
from hypnomix.app import daw_chains as FXC
from hypnomix.app import daw_custom_device as DCD
from hypnomix.store import ai_registry as AIR


class _FakeEngine:
    def __init__(self, connected: bool = True) -> None:
        self._connected = connected
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._next_idx = 0

    def connected(self) -> bool:
        return self._connected

    def tools(self) -> list[dict[str, Any]]:
        return [{"name": "plugin_list_available", "description": "list plugins"}]

    def call(self, method: str, payload: dict[str, Any], timeout: float = 20.0) -> dict[str, Any]:
        assert method == "tools/call"
        name = payload["name"]
        args = dict(payload.get("arguments") or {})
        self.calls.append((name, args))

        if name == "plugin_list_available":
            return {"structuredContent": {"plugins": [
                {"name": "HypnoBass", "uniqueId": "urn:hypnomix:bass", "type": "clap"},
                {"name": "HypnoMix Dubstep", "uniqueId": "HypnoMix Dubstep", "type": "lua"},
                {"name": "ACE EQ", "uniqueId": "urn:ardour:a-eq", "type": "lv2"},
                {"name": "ACE Delay", "uniqueId": "urn:ardour:a-delay", "type": "lv2"},
                {"name": "ACE Reverb", "uniqueId": "urn:ardour:a-reverb", "type": "lv2"},
            ]}}
        if name == "track_add_midi":
            return {"structuredContent": {"id": "401", "name": args.get("name", "MIDI 1")}}
        if name == "instrument_set":
            self._next_idx = 0
            return {"structuredContent": {"pluginIndex": 0}}
        if name in ("plugin_add_by_unique_id", "plugin_add"):
            self._next_idx += 1
            return {"structuredContent": {"pluginIndex": self._next_idx}}
        if name == "plugin_get_description":
            pidx = int(args.get("pluginIndex", 0))
            if pidx == 0:
                return {"structuredContent": {"parameters": [
                    {"index": 0, "label": "Drive", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 1, "label": "Sub", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 2, "label": "Cutoff", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 3, "label": "Resonance", "lower": 0.0, "upper": 1.0, "isInput": True},
                ]}}
            if pidx == 1:
                return {"structuredContent": {"parameters": [
                    {"index": 0, "label": "Wobble", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 1, "label": "Formant", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 2, "label": "Vowel", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 3, "label": "Grit", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 4, "label": "OTT", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 5, "label": "Sub Weight", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 6, "label": "Comb", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 7, "label": "Dub Delay", "lower": 0.0, "upper": 1.0, "isInput": True},
                    {"index": 8, "label": "Mix", "lower": 0.0, "upper": 1.0, "isInput": True},
                ]}}
            return {"structuredContent": {"parameters": [
                {"index": 0, "label": "High Pass", "lower": 0.0, "upper": 1.0, "isInput": True},
                {"index": 1, "label": "High Pass Frequency", "lower": 20.0, "upper": 500.0, "isInput": True},
                {"index": 2, "label": "Gain 1", "lower": -12.0, "upper": 12.0, "isInput": True},
                {"index": 3, "label": "Gain 3", "lower": -12.0, "upper": 12.0, "isInput": True},
            ]}}
        if name == "plugin_set_parameter_by_index_value":
            return {"structuredContent": {"ok": True}}
        if name == "rack_create":
            return {"structuredContent": {"rack_id": "rack-401"}}
        if name == "macro_map":
            return {"structuredContent": {"ok": True}}
        if name == "track_set_rec_enable":
            return {"structuredContent": {"ok": True}}
        return {"structuredContent": {"ok": True}}


def test_store_ai_registry_quality_gate_and_dynamic_catalogue(tmp_path: Path) -> None:
    # 1. Live catalogue returns top-rated synths for dubstep growl
    res = AIR.recommend_for_intent(
        "heavy dubstep growl wavetable bass",
        feature="custom_instrument",
        installed_names=[],
        platform="macos_arm64",
    )
    assert res["ok"] is True
    assert res["total_catalogue_items"] >= 50
    assert len(res["recommended"]) >= 1
    for item in res["recommended"]:
        assert item["rating"] >= AIR.DEFAULT_MIN_RATING
        assert item["popularity"] >= AIR.DEFAULT_MIN_POPULARITY
        assert item["installed"] is False

    # 2. Deduplicates already-installed plugins
    top_name = res["recommended"][0]["name"]
    res_inst = AIR.recommend_for_intent(
        "heavy dubstep growl wavetable bass",
        feature="custom_instrument",
        installed_names=[top_name],
        platform="macos_arm64",
    )
    rec_names = [x["name"] for x in res_inst["recommended"]]
    already_names = [x["name"] for x in res_inst["already_installed_matches"]]
    assert top_name not in rec_names
    assert top_name in already_names

    # 3. Dynamically reflects new high-rated items & blocks low-rated / incompatible items
    cat_file = tmp_path / "catalogue.json"
    cat_file.write_text(
        json.dumps({
            "schema": 1,
            "version": "2026.12.21",
            "items": [
                {
                    "id": "nova-wavetable",
                    "name": "Nova Wavetable",
                    "kind": "synth",
                    "vendor": "OpenDSP",
                    "licence": "MIT",
                    "open_source": True,
                    "formats": ["CLAP", "VST3"],
                    "macos_arm64": True,
                    "homepage": "https://example.org/nova",
                    "about": "High-definition wavetable synth for dubstep growl basses.",
                    "source": {"type": "url", "url": "https://example.org/nova.zip", "version": "1.0"},
                    "method": "bundles",
                    "tags": ["synth", "wavetable", "dubstep"],
                    "rating": 4.9,
                    "popularity": 94,
                },
                {
                    "id": "mediocre-synth",
                    "name": "Mediocre Synth",
                    "kind": "synth",
                    "vendor": "Demo",
                    "licence": "MIT",
                    "open_source": True,
                    "formats": ["VST3"],
                    "macos_arm64": True,
                    "homepage": "https://example.org/med",
                    "about": "Wavetable dubstep synth.",
                    "source": {"type": "url", "url": "https://example.org/med.zip", "version": "1.0"},
                    "method": "bundles",
                    "tags": ["synth", "wavetable", "dubstep"],
                    "rating": 3.8,
                    "popularity": 45,
                },
                {
                    "id": "intel-only-synth",
                    "name": "Intel Only Synth",
                    "kind": "synth",
                    "vendor": "Legacy",
                    "licence": "MIT",
                    "open_source": True,
                    "formats": ["VST3"],
                    "macos_arm64": False,
                    "homepage": "https://example.org/intel",
                    "about": "Wavetable dubstep synth.",
                    "source": {"type": "url", "url": "https://example.org/intel.zip", "version": "1.0"},
                    "method": "bundles",
                    "tags": ["synth", "wavetable", "dubstep"],
                    "rating": 4.9,
                    "popularity": 95,
                },
            ],
        }),
        encoding="utf-8",
    )
    dyn = AIR.recommend_for_intent(
        "dubstep wavetable bass",
        feature="custom_instrument",
        platform="macos_arm64",
        catalogue_path=cat_file,
    )
    ids = [x["id"] for x in dyn["recommended"]]
    assert ids == ["nova-wavetable"]


def test_custom_device_plan_build_and_library_persistence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HYPNOMIX_APP_HOME", str(tmp_path))

    # Quality priority prompts for top-rated Store upgrades
    plan_q = DCD.plan_custom_device(
        "Create a dirty Skrillex dubstep wobble bass",
        kind="instrument_rack",
        installed_plugins=[],
        quality_priority="quality",
        key="F minor",
    )
    assert plan_q["ok"] is True
    assert plan_q["archetype_id"] == "dubstep_growl"
    assert len(plan_q["macros"]) == 8
    assert len(plan_q["audition_notes"]) >= 4
    assert plan_q["store_upgrade"]["prompt_user"] is True
    assert all(o["rating"] >= 4.6 for o in plan_q["store_upgrade"]["offers"])

    # Fast priority declines Store prompt automatically
    plan_fast = DCD.plan_custom_device(
        "Create a dirty Skrillex dubstep wobble bass",
        kind="instrument_rack",
        installed_plugins=[],
        quality_priority="fast",
    )
    assert plan_fast["store_upgrade"]["prompt_user"] is False

    # Build against fake live engine
    eng = _FakeEngine(connected=True)
    res = DCD.build_custom_device({"plan": plan_q}, engine=eng, save_to_library=True)
    assert res["ok"] is True
    assert res["applied_to_engine"] is True
    assert res["track_id"] == "401"
    assert res["created_track"] is True
    assert res["rack_id"] == "rack-401"
    assert len(res["added_devices"]) == 3
    assert all(d["loaded"] for d in res["added_devices"])
    assert sum(1 for m in res["mapped_macros"] if m["mapped"]) >= 7

    # Persisted in daw_chains with kind + macros + audition_notes
    saved = res["saved_chain"]
    assert saved is not None
    assert saved["kind"] == "instrument_rack"
    assert len(saved["macros"]) == 8
    assert len(saved["audition_notes"]) >= 4

    listed = FXC.list_chains()
    found = [c for c in listed["chains"] if c["id"] == saved["id"]]
    assert len(found) == 1
    assert found[0]["kind"] == "instrument_rack"
    assert len(found[0]["macros"]) == 8

    # Studio control actions route cleanly
    sc_rec = DAT.execute("store_recommend_tools", {"prompt": "warm vintage tape reverb", "feature": "custom_fx"}, engine=eng)
    assert sc_rec["ok"] is True
    assert len(sc_rec["recommended"]) >= 1

    sc_plan = DAT.execute("custom_device_plan", {"prompt": "classic 80s analog poly synth"}, engine=eng)
    assert sc_plan["ok"] is True
    assert sc_plan["archetype_id"] == "classic_analog_synth"


def test_verify_and_refine_metrics() -> None:
    ok_res = DCD.verify_and_refine_metrics({"rms_db": -16.0, "peak_db": -3.2})
    assert ok_res["status"] == "pass"
    quiet_res = DCD.verify_and_refine_metrics({"rms_db": -68.0, "peak_db": -55.0})
    assert quiet_res["status"] == "refine"
    assert quiet_res["adjustments"][0]["action"] == "raise_filter_and_gain"
    clip_res = DCD.verify_and_refine_metrics({"rms_db": -6.0, "peak_db": 0.4})
    assert clip_res["status"] == "refine"
    assert clip_res["adjustments"][0]["action"] == "trim_output_headroom"


def _playwright_ready() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _playwright_ready(), reason="Playwright not installed in this Python env")
def test_custom_device_builder_and_controller_profiles_real_browser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Real-Chrome Playwright E2E + geometry + hit-test check at 1440x900 and 1280x800."""
    import functools
    import http.server
    import os
    import threading
    from playwright.sync_api import sync_playwright

    monkeypatch.setenv("HYPNOMIX_APP_HOME", str(tmp_path))
    daw_dir = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"
    eng = _FakeEngine(connected=True)

    class _Handler(http.server.SimpleHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_bytes(self, status: int, data: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            self._send_bytes(status, json.dumps(data).encode("utf-8"), "application/json")

        def do_GET(self) -> None:
            if self.path.startswith("/api/daw/custom-device/"):
                r = DCD.handle("GET", self.path.split("?", 1)[0], {}, engine=eng)
                self._send_json(*(r or (404, {"error": "not found"})))
                return
            if self.path in ("/voice.js", "/setup.js"):
                self._send_bytes(200, b"/* stub */\n", "application/javascript")
                return
            super().do_GET()

        def do_POST(self) -> None:
            ln = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(ln).decode("utf-8")) if ln else {}
            if self.path.startswith("/api/daw/custom-device/"):
                r = DCD.handle("POST", self.path.split("?", 1)[0], body, engine=eng)
                self._send_json(*(r or (404, {"error": "not found"})))
                return
            self._send_json(200, {"ok": True})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Handler, directory=str(daw_dir)))
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    shot_dir = os.environ.get("CDB_SHOT_DIR")
    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True, channel="chrome")
            except Exception:
                browser = p.chromium.launch(headless=True)
            for vp in ({"width": 1440, "height": 900}, {"width": 1280, "height": 800}):
                ctx = browser.new_context(viewport=vp)
                page = ctx.new_page()
                page_errors: list[str] = []
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.goto(f"http://127.0.0.1:{port}/index.html", wait_until="domcontentloaded", timeout=60000)
                page.wait_for_function("() => !!(window.HX && window.HX.customDeviceBuilder && window.HX.controllerProfiles)", timeout=20000)

                # Verify controller profile matching across Push 2/3 & major hardware
                profile_check = page.evaluate("""() => {
                    const cp = window.HX.controllerProfiles;
                    const names = [
                        'Ableton Push 3 Live Port',
                        'Ableton Push 2 User Port',
                        'MPK mini 3',
                        'KeyLab Essential 49',
                        'Launchkey MK3 49 MIDI',
                        'nanoKONTROL2 SLIDER/KNOB',
                        'MIDI Fighter Twister',
                        'Komplete Kontrol A49',
                        'X-TOUCH MINI',
                    ];
                    return {
                        totalProfiles: cp.PROFILES.length,
                        matched: names.map((n) => ({ input: n, id: (cp.matchPortName(n) || {}).id || null })),
                    };
                }""")
                assert profile_check["totalProfiles"] >= 20
                assert all(m["id"] is not None for m in profile_check["matched"]), profile_check["matched"]

                # Open Custom Device Builder modal & wait for plan + Store upgrade card + Surge XT wtscript card
                page.evaluate("() => window.HX.customDeviceBuilder.open({ kind: 'instrument_rack', prompt: 'Heavy Skrillex dubstep growl wobble bass' })")
                page.wait_for_selector("#customDeviceBuilderModal")
                page.wait_for_selector("#cdbStoreOfferCard", timeout=5000)
                page.wait_for_selector("#cdbWtscriptCard", timeout=5000)
                page.click("#cdbBtnWtPreview")
                page.wait_for_selector("#cdbWtLuaPreview", timeout=3000)
                assert "function generate(wt)" in page.locator("#cdbWtLuaPreview").inner_text()
                page.click("#cdbBtnWtPreview")

                if shot_dir:
                    Path(shot_dir).mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(Path(shot_dir) / f"custom_device_builder_{vp['width']}x{vp['height']}.png"))

                # Geometry, SVG visibility, text-clipping & elementFromPoint hit-test gate
                geom = page.evaluate("""() => {
                    const modal = document.getElementById('customDeviceBuilderModal');
                    const mRect = modal.getBoundingClientRect();
                    const clipped = [];
                    const collapsedSvgs = [];
                    const blocked = [];
                    const btns = Array.from(modal.querySelectorAll('button, select'));
                    for (const b of btns) {
                        const r = b.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0) continue;
                        if (b.tagName === 'BUTTON' && b.scrollWidth > b.clientWidth + 2) {
                            clipped.push({ id: b.id || b.textContent.trim().slice(0, 24), sw: b.scrollWidth, cw: b.clientWidth });
                        }
                        for (const svg of b.querySelectorAll('svg')) {
                            const sr = svg.getBoundingClientRect();
                            if (sr.width < 4 || sr.height < 4) {
                                collapsedSvgs.push({ id: b.id || b.textContent.trim(), w: sr.width, h: sr.height });
                            }
                        }
                        if (b.closest('.cdb-body')) {
                            b.scrollIntoView({ block: 'center', inline: 'nearest' });
                        }
                        const r2 = b.getBoundingClientRect();
                        if (r2.top >= 0 && r2.bottom <= window.innerHeight && r2.left >= 0 && r2.right <= window.innerWidth) {
                            const hit = document.elementFromPoint(r2.left + r2.width / 2, r2.top + r2.height / 2);
                            if (!hit || (!b.contains(hit) && hit !== b)) {
                                blocked.push({ id: b.id || b.textContent.trim().slice(0, 24), hit: hit ? hit.tagName + '#' + hit.id : 'null' });
                            }
                        }
                    }
                    return {
                        withinViewport: mRect.left >= 0 && mRect.top >= 0 && mRect.right <= window.innerWidth + 1 && mRect.bottom <= window.innerHeight + 1,
                        clipped,
                        collapsedSvgs,
                        blocked,
                    };
                }""")
                assert geom["withinViewport"], geom
                assert geom["clipped"] == [], f"Clipped buttons at {vp}: {geom['clipped']}"
                assert geom["collapsedSvgs"] == [], f"Collapsed SVGs at {vp}: {geom['collapsedSvgs']}"
                assert geom["blocked"] == [], f"Blocked hit-targets at {vp}: {geom['blocked']}"

                # Select Akai MPK Mini, decline store download for speed, build custom device, verify bindings & Audition button
                page.select_option("#cdbControllerSelect", "akai_mpk_mini")
                page.click("#cdbBtnDeclineStore")
                assert page.locator("#cdbStoreOfferCard").count() == 0
                page.click("#cdbBtnBuild")
                page.wait_for_selector("#cdbBtnAudition", timeout=5000)

                bindings = page.evaluate("""() => {
                    const list = window.HX.midiMap.listBindings();
                    return {
                        total: list.length,
                        macros: list.filter((b) => String(b.label || '').includes('[Auto-Macro]')).length,
                        dj: list.filter((b) => String(b.label || '').includes('[Auto-DJ]')).length,
                        takeover: window.HX.midiMap.getTakeoverMode(),
                    };
                }""")
                assert bindings["macros"] == 8, bindings
                assert bindings["dj"] == 8, bindings
                assert bindings["takeover"] == "pickup", bindings

                # Test 10-second Quick Learn flow on an unlisted controller
                ql = page.evaluate("""() => {
                    let doneRes = null;
                    const s = window.HX.controllerProfiles.startQuickLearn('Unlisted Boutique Box', {
                        count: 4,
                        onDone: (r) => { doneRes = r; },
                    });
                    [102, 103, 104, 105].forEach((cc) => s.feedCc(0, cc));
                    return { ok: !!(doneRes && doneRes.profile), ccs: doneRes && doneRes.profile.knobCCs };
                }""")
                assert ql["ok"] is True and ql["ccs"] == [102, 103, 104, 105], ql

                page.click("#cdbBtnClose")
                assert page.locator("#customDeviceBuilderModal").count() == 0
                assert page_errors == [], f"Console pageerrors at {vp}: {page_errors}"
                ctx.close()
            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_surge_wtscript_generation_validation_and_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from hypnomix.app import surge_wtscript as SWT

    monkeypatch.setenv("HYPNOMIX_SURGE_WAVETABLES_DIR", str(tmp_path / "surge_wt"))

    # 1. Style list and prompt routing across all 8 archetypes
    styles = SWT.list_wtscript_styles()
    assert len(styles) >= 8
    for prompt, want_style in (
        ("filthy dubstep growl wobble bass", "dubstep_growl"),
        ("euphoric trance supersaw lead", "trance_supersaw"),
        ("glassy crystal metallic FM bell", "glassy_bell"),
        ("dark dnb reese bass", "reese_morph"),
        ("squelchy 303 acid hard sync", "acid_sync"),
        ("warm vintage analog pad", "analog_warm_pad"),
        ("talking vocal formant vowel choir", "vocal_formant"),
        ("cinematic ambient drone texture", "ambient_drone"),
    ):
        res = SWT.generate_surge_wtscript(prompt, save=False)
        assert res["ok"] is True
        assert res["style"] == want_style, (prompt, res["style"])
        assert res["surge_min_version"] == "1.4.0"
        assert res["frames"] == SWT.DEFAULT_FRAMES
        assert res["res_base"] == SWT.DEFAULT_RES_BASE
        assert res["sample_count"] == 1024
        # Exact XML schema + base64 round-trip
        parsed = SWT.parse_wtscript_xml(res["wtscript_xml"])
        assert parsed["frames"] == res["frames"]
        assert parsed["res_base"] == res["res_base"]
        assert parsed["sample_count"] == 1024
        assert "function init(wt)" in parsed["lua"]
        assert "function generate(wt)" in parsed["lua"]
        assert "surge.mod.normalize_peaks(res)" in parsed["lua"]

    # 2. HQ mode (4096 samples/frame, res_base=7) + safe save to disk
    hq_res = SWT.generate_surge_wtscript(
        "glassy trance supersaw studio hq",
        name="../../Evil: Glassy? Supersaw!",
        frames=100,
        save=True,
    )
    assert hq_res["res_base"] == 7
    assert hq_res["sample_count"] == 4096
    assert hq_res["frames"] == 100
    assert ".." not in hq_res["filename"]
    assert hq_res["filename"].endswith(".wtscript")
    saved = Path(hq_res["saved_path"])
    assert saved.is_file()
    assert saved.parent == (tmp_path / "surge_wt").resolve()
    assert SWT.parse_wtscript_xml(saved.read_text(encoding="utf-8"))["sample_count"] == 4096

    # 3. Safety validator blocks unsafe Lua and malformed scripts
    for bad_lua in (
        "function init(wt) os.execute('rm -rf /') return wt end\nfunction generate(wt) return {} end",
        "function init(wt) io.open('/etc/passwd') return wt end\nfunction generate(wt) return {} end",
        "function init(wt) return wt end",
    ):
        with pytest.raises(ValueError):
            SWT.generate_surge_wtscript("custom", custom_lua=bad_lua, save=False)


def test_custom_device_builder_and_assistant_wtscript_integration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HYPNOMIX_SURGE_WAVETABLES_DIR", str(tmp_path / "surge_wt"))

    # 1. Plan attaches surge_wtscript when Surge XT is installed or wavetable is requested
    plan = DCD.plan_custom_device(
        "glassy evolving trance supersaw wavetable lead",
        kind="instrument_rack",
        installed_plugins=["Surge XT"],
    )
    assert plan["ok"] is True
    assert plan["upgraded_with_installed"] == "Surge XT"
    assert isinstance(plan["surge_wtscript"], dict)
    assert plan["surge_wtscript"]["filename"].endswith(".wtscript")
    assert plan["surge_wtscript"]["wtscript_xml"].startswith("<?xml ")

    # 2. Build writes .wtscript cleanly to wtscript_output_dir
    out_dir = tmp_path / "custom_wt_out"
    built = DCD.build_custom_device(
        {
            "plan": plan,
            "save_wtscript": True,
            "wtscript_output_dir": str(out_dir),
        },
        engine=None,
        save_to_library=False,
    )
    assert built["ok"] is True
    assert built["saved_wtscript"] is not None
    assert Path(built["saved_wtscript"]["saved_path"]).is_file()
    assert Path(built["saved_wtscript"]["saved_path"]).parent == out_dir.resolve()

    # 3. REST routes (/wtscript/styles and /wtscript)
    code, body = DCD.handle("GET", "/api/daw/custom-device/wtscript/styles")
    assert code == 200 and body["ok"] is True and len(body["styles"]) >= 8

    code2, body2 = DCD.handle("POST", "/api/daw/custom-device/wtscript", {
        "prompt": "vocal formant pad",
        "save": True,
        "output_dir": str(out_dir),
    })
    assert code2 == 200 and body2["ok"] is True
    assert body2["style"] == "vocal_formant"
    assert Path(body2["saved_path"]).is_file()

    # 4. AI Assistant studio_control action custom_device_wtscript
    assert "custom_device_wtscript" in DAT.ALL_ACTIONS
    res_ai = DAT.execute(
        "custom_device_wtscript",
        {"prompt": "heavy dubstep growl", "save": True, "output_dir": str(out_dir)},
    )
    assert res_ai["ok"] is True
    assert res_ai["style"] == "dubstep_growl"
    assert Path(res_ai["saved_path"]).is_file()


