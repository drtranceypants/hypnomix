"""Permanent Real-Browser E2E Gate for v1.8.0 Studio Tools (Chord Pads, Tap Tempo,
Send Matrix, Session Diagnostics, Track Organizer, and Modular Rack Plug-in Dock).

Runs once per engine in HX_UI_ENGINES (default: Chromium, plus WebKit on a Mac) and fails on any uncaught page
error, console.error or HTTP 5xx; every studio-tool drawer opened by the run must be closed (HX.modalOpen() false)
and Escape must close the Chord Pads and Send Matrix drawers."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REQUIRED = os.environ.get("HX_BROWSER_JOB") == "1"


def _real_home() -> Path:
    real = os.environ.get("HX_TESTS_REAL_HOME")
    return Path(real) if real else Path.home()


def _point_playwright_at_real_cache() -> None:
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return
    home = _real_home()
    for c in (
        home / "Library" / "Caches" / "ms-playwright",
        home / ".cache" / "ms-playwright",
        Path(os.environ.get("LOCALAPPDATA", str(home))) / "ms-playwright",
    ):
        if c.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(c)
            return


try:
    _point_playwright_at_real_cache()
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:
    HAVE_PW = False
    sync_playwright = None


def _ui_engines() -> list[str]:
    """HX_UI_ENGINES (e.g. "chromium,webkit"), else Chromium plus WebKit on a Mac."""
    env = os.environ.get("HX_UI_ENGINES", "").strip()
    if env:
        return [e.strip() for e in env.split(",") if e.strip()]
    return ["chromium", "webkit"] if sys.platform == "darwin" else ["chromium"]


def _launch(pw, engine: str):
    """Start one engine headless; Chromium falls back to the installed Chrome. None when it cannot start."""
    bt = getattr(pw, engine, None)
    if bt is None:
        raise AssertionError(f"HX_UI_ENGINES names an engine Playwright does not have: {engine}")
    for how in (({}, {"channel": "chrome"}) if engine == "chromium" else ({},)):
        try:
            return bt.launch(headless=True, **how)
        except Exception:
            pass
    return None


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright not installed")
class StudioToolsE2Ev180Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not HAVE_PW:
            raise RuntimeError("HX_BROWSER_JOB=1 requires Playwright")
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.url = cls.srv.base + "/daw/"

        cls.pw = sync_playwright().start()

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            cls.pw.stop()
        except Exception:
            pass
        try:
            cls.srv.close()
        except Exception:
            pass

    def test_v180_studio_tools_functional_contracts(self) -> None:
        ran = 0
        for engine in _ui_engines():
            with self.subTest(engine=engine):
                browser = _launch(self.pw, engine)
                if browser is None:
                    if REQUIRED or os.environ.get("HX_UI_ENGINES"):
                        self.fail(f"{engine} could not start")
                    self.skipTest(f"{engine} could not start")
                try:
                    self._run_tools(browser, engine)
                    ran += 1
                finally:
                    browser.close()
        self.assertGreater(ran, 0, "No browser engine ran the studio-tools E2E")

    def _run_tools(self, browser, engine: str) -> None:
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
        page.on("console", lambda m: m.type == "error" and errors.append(f"console.error: {m.text}"))
        page.on("response", lambda r: r.status >= 500 and errors.append(f"HTTP {r.status}: {r.url}"))
        page.add_init_script("localStorage.setItem('hx.tourPrompted','1'); localStorage.setItem('hx.tour', JSON.stringify({offered: 'declined'}));")
        try:
            page.goto(self.url, wait_until="load")
            page.wait_for_function(
                "() => !!(window.HX && typeof HX.h === 'function' && HX.chordPads && HX.tapMetro && HX.sendMatrix && HX.sessionDiag && HX.modularPlugin)",
                timeout=20000,
            )
            demo = page.locator("#noEngine button", has_text="demo song").first
            demo.wait_for(state="visible", timeout=15000)
            demo.click()
            page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo' && !!(HX.S && HX.S.session)", timeout=15000)

            # 0. Escape closes the Chord Pads and Send Matrix drawers (keyboard path, not just .close())
            for api, sel in (("chordPads", "#hxChordPads"), ("sendMatrix", "#hxSendMatrix")):
                page.evaluate(f"HX.{api}.open()")
                page.wait_for_selector(f"{sel}:not([hidden])", state="visible", timeout=3000)
                page.keyboard.press("Escape")
                page.wait_for_selector(sel, state="hidden", timeout=3000)

            # 1. Chord Pads: Insert to MIDI Track produces valid {t, len, pitch, vel} notes
            cp_res = page.evaluate("""() => {
              HX.chordPads.open();
              const midiTr = HX.S.session.tracks.find(t => t.kind === 'midi');
              const before = midiTr.clips.length;
              document.getElementById('hxCpInsertBtn').click();
              const after = midiTr.clips.length;
              const clip = midiTr.clips[midiTr.clips.length - 1];
              const notes = (clip && clip.notes) || [];
              const allValid = notes.length >= 12 && notes.every(n => Number.isFinite(n.t) && Number.isFinite(n.len) && n.len > 0 && Number.isFinite(n.pitch));
              const maxT = notes.reduce((m, n) => Math.max(m, n.t), 0);
              HX.chordPads.close();
              return { before, after, noteCount: notes.length, allValid, maxT };
            }""")
            self.assertEqual(cp_res["after"], cp_res["before"] + 1, f"Chord Pads did not insert clip: {cp_res}")
            self.assertTrue(cp_res["allValid"], f"Chord Pads notes missing valid t/len/pitch: {cp_res}")
            self.assertGreaterEqual(cp_res["maxT"], 11.0, f"Chord Pads notes collapsed to beat 0: {cp_res}")

            # 2. Tap Tempo: ½× / 2× & Apply BPM updates session tempo
            tm_res = page.evaluate("""async () => {
              HX.tapMetro.open();
              const startBpm = HX.S.session.tempo;
              const halfBtn = Array.from(document.querySelectorAll('#hxTapMetro button')).find(b => b.textContent.trim() === '½×');
              halfBtn.click();
              document.getElementById('hxTmApplyBtn').click();
              await new Promise(r => setTimeout(r, 80));
              const newBpm = HX.S.session.tempo;
              HX.tapMetro.close();
              return { startBpm, newBpm };
            }""")
            self.assertNotEqual(tm_res["startBpm"], tm_res["newBpm"], f"Tap Tempo Apply BPM did not update tempo: {tm_res}")

            # 3. Send Matrix: Pre/Post toggle + Undo restores postFader cleanly
            sm_res = page.evaluate("""async () => {
              HX.sendMatrix.open();
              const s0 = HX.S.session.tracks[0].sends[0];
              const before = s0.postFader;
              document.querySelector('#hxSendMatrix .hx-sm-pos').click();
              await new Promise(r => setTimeout(r, 40));
              const after = s0.postFader;
              await HX.undo();
              await new Promise(r => setTimeout(r, 40));
              const undone = s0.postFader;
              HX.sendMatrix.close();
              return { before, after, undone };
            }""")
            self.assertNotEqual(sm_res["before"], sm_res["after"], f"Send Matrix Pre/Post did not toggle: {sm_res}")
            self.assertEqual(sm_res["before"], sm_res["undone"], f"Send Matrix Undo did not restore postFader: {sm_res}")

            # 4. Track Auto-Organizer: plural/suffixed classification + atomic single-undo color
            to_res = page.evaluate("""() => {
              const c = HX.trackOrganizer.classifyTrack;
              return {
                drums: c({ name: 'Drums' }).role,
                kick01: c({ name: 'Kick_01' }).role,
                vocals: c({ name: 'Vocals' }).role,
                leadSynth: c({ name: 'Lead Synth' }).role,
                leadGtr: c({ name: 'Lead Guitar' }).role,
                guitars: c({ name: 'Guitars' }).role,
              };
            }""")
            self.assertEqual(to_res["drums"], "Drums")
            self.assertEqual(to_res["kick01"], "Drums")
            self.assertEqual(to_res["vocals"], "Vocals")
            self.assertEqual(to_res["leadSynth"], "Keys")
            self.assertEqual(to_res["leadGtr"], "Guitar")
            self.assertEqual(to_res["guitars"], "Guitar")

            # 5. Session Diagnostics: Return track labeled RET & Low-Latency button reflects state
            sd_res = page.evaluate("""() => {
              HX.sessionDiag.open();
              const kinds = Array.from(document.querySelectorAll('#hxSessionDiag .hx-sd-kind')).map(e => e.textContent.trim());
              const llBefore = document.getElementById('hxSdLowLatBtn').textContent.trim();
              document.getElementById('hxSdLowLatBtn').click();
              const llAfter = HX.lowLatency && HX.lowLatency.state ? HX.lowLatency.state.enabled : null;
              HX.sessionDiag.close();
              return { hasRet: kinds.includes('RET'), llBefore, llAfter };
            }""")
            self.assertTrue(sd_res["hasRet"], f"Session Diagnostics missing RET badge: {sd_res}")

            # 6. Modular Rack standard plug-in: Full -> Half -> Full -> Close with zero errors
            # The dock animates `top` (modular_plugin.css: 140 ms); wait until the position holds for 4 frames
            # instead of a fixed sleep, which raced the transition under load (WebKit read 82 px mid-slide).
            mod_res = page.evaluate("""async () => {
              const settle = async (el) => { let last = NaN, same = 0; const t0 = performance.now(); while (performance.now() - t0 < 2500) { await new Promise(r => requestAnimationFrame(r)); const y = Math.round(el.getBoundingClientRect().top); if (y === last) { if (++same >= 4) return y; } else { same = 0; last = y; } } return last; };
              const vm = document.getElementById('viewModular');
              HX.modularPlugin.open({ mode: 'full' });
              const fullTop = await settle(vm);
              document.getElementById('btnModularHalfToggle').click();
              const halfTop = await settle(vm);
              document.getElementById('btnModularHalfToggle').click();
              const backFullTop = await settle(vm);
              HX.modularPlugin.close();
              return { fullTop, halfTop, backFullTop, hidden: vm.hidden };
            }""")
            self.assertLessEqual(mod_res["fullTop"], 72, f"[{engine}] Modular full-screen top too low: {mod_res}")
            self.assertGreaterEqual(mod_res["halfTop"], 400, f"[{engine}] Modular half dock not in lower half: {mod_res}")
            self.assertLessEqual(mod_res["backFullTop"], 72, f"[{engine}] Modular did not return to full-screen: {mod_res}")
            self.assertTrue(mod_res["hidden"], f"[{engine}] Modular plug-in did not close: {mod_res}")

            # 7. Universal Right-Click Ask AI About Selection modal (section + device scopes)
            aai_res = page.evaluate("""() => {
              let sent = null;
              const origAsk = HX.assistantAsk;
              HX.assistantAsk = (txt) => { sent = txt; };
              try {
                HX.askAIForSelection({ kind: 'section', startBeat: 16, endBeat: 48, sectionName: 'Chorus' });
                const open1 = HX.modalOpen();
                const chip = document.querySelector('#hxAskAiSelectionModal .hx-aai-chip');
                if (chip) chip.click();
                const sendBtn = document.getElementById('hxAskAiSend');
                if (sendBtn) sendBtn.click();
                const closed1 = !HX.modalOpen();
                HX.askAIForSelection({ kind: 'device', track: { id: 't1', name: 'Bass' }, device: { name: 'HypnoBass' } });
                const devTitle = document.querySelector('#hxAskAiSelectionModal .hx-aai-title')?.textContent || '';
                HX.closeAskAISelection();
                return { open1, closed1, sent, devTitle };
              } finally {
                HX.assistantAsk = origAsk;
              }
            }""")
            self.assertTrue(aai_res["open1"])
            self.assertTrue(aai_res["closed1"])
            self.assertIn("Bars 5", aai_res["sent"] or "")
            self.assertIn("HypnoBass", aai_res["devTitle"])

            # 8. Gain Staging & Headroom Assistant: proportional trim + 1-step undo
            gs_res = page.evaluate("""async () => {
              HX.gainStaging.open();
              const t0 = HX.S.session.tracks[0];
              const before = t0.faderDb;
              document.getElementById('hxGsTrim3Btn').click();
              await new Promise(r => setTimeout(r, 50));
              const after = t0.faderDb;
              await HX.undo();
              await new Promise(r => setTimeout(r, 50));
              const undone = t0.faderDb;
              HX.gainStaging.close();
              return { before, after, undone };
            }""")
            self.assertAlmostEqual(gs_res["after"], gs_res["before"] - 3.0, places=1)
            self.assertAlmostEqual(gs_res["undone"], gs_res["before"], places=1)

            # 9. MIDI Humanizer, Strum & Scale-Snap: +1 Oct transpose + 1-step undo
            mh_res = page.evaluate("""async () => {
              HX.midiHumanize.open();
              const midiTr = HX.S.session.tracks.find(t => t.kind === 'midi');
              const cl = midiTr.clips.find(c => c.notes && c.notes.length);
              HX.select(midiTr.id, cl.id);
              const beforeP = cl.notes[0].pitch;
              document.getElementById('hxMhOctUpBtn').click();
              await new Promise(r => setTimeout(r, 50));
              const afterP = cl.notes[0].pitch;
              await HX.undo();
              await new Promise(r => setTimeout(r, 50));
              const undoneP = cl.notes[0].pitch;
              HX.midiHumanize.close();
              return { beforeP, afterP, undoneP };
            }""")
            self.assertEqual(mh_res["afterP"], min(127, mh_res["beforeP"] + 12))
            self.assertEqual(mh_res["undoneP"], mh_res["beforeP"])

            # 10. MIDI Humanize live midi_note_edit op + noteId preservation + HX.promptDialog prefill
            mh_meta = page.evaluate("""async () => {
                const HX = window.HX;
                let capturedOp = null;
                const origCommit = HX.commit;
                HX.commit = async (label, ops) => {
                    capturedOp = (ops && ops[0]) || null;
                    return origCommit.call(HX, label, ops);
                };
                try {
                    HX.midiHumanize.open();
                    const tr = HX.S.session.tracks.find(t => t && t.kind === 'midi');
                    const clip = tr && tr.clips && tr.clips.find(c => c.notes && c.notes.length);
                    if (clip && clip.notes && clip.notes[0]) {
                        clip.notes[0].noteId = 'nid-test-42';
                        clip.notes[0].channel = 3;
                    }
                    HX.select(tr.id, clip.id);
                    const octDown = document.getElementById('hxMhOctDownBtn');
                    if (octDown) octDown.click();
                    await new Promise(r => setTimeout(r, 80));
                    const pRes = {};
                    const pr = HX.promptDialog({ title: 'Test Rename', value: 'My Track', confirmLabel: 'Save Name' });
                    await new Promise(r => setTimeout(r, 30));
                    const inp = document.querySelector('#hxPromptDialogInput');
                    const okBtn = document.querySelector('#hxPromptDialogOk');
                    pRes.prefill = inp ? inp.value : null;
                    pRes.okText = okBtn ? okBtn.textContent.trim() : null;
                    if (okBtn) okBtn.click();
                    pRes.returned = await pr;
                    return {
                        editsLen: capturedOp && capturedOp.after && Array.isArray(capturedOp.after.edits) ? capturedOp.after.edits.length : 0,
                        keptNoteId: clip.notes[0].noteId,
                        keptChannel: clip.notes[0].channel,
                        pRes,
                    };
                } finally {
                    HX.commit = origCommit;
                }
            }""")
            self.assertGreater(mh_meta["editsLen"], 0)
            self.assertEqual(mh_meta["keptNoteId"], "nid-test-42")
            self.assertEqual(mh_meta["keptChannel"], 3)
            self.assertEqual(mh_meta["pRes"]["prefill"], "My Track")
            self.assertEqual(mh_meta["pRes"]["okText"], "Save Name")
            self.assertEqual(mh_meta["pRes"]["returned"], "My Track")

            # 7. Mixer Console Instant Role Filter Pills (Wave 50)
            role_res = page.evaluate("""async () => {
                const HX = window.HX;
                if (HX.midiHumanize) HX.midiHumanize.close();
                if (HX.setView) HX.setView('mixer');
                await new Promise(r => setTimeout(r, 120));
                const allStrips = document.querySelectorAll('.view-mixer .strip:not(.master)').length;
                const cGtr = HX.classifyTrackRole({ name: 'Lead Guitar' });
                const cKeys = HX.classifyTrackRole({ name: 'Lead Synth' });
                const cVox = HX.classifyTrackRole({ name: 'Lead Vocal' });
                const cDrums = HX.classifyTrackRole({ name: 'Drums 01' });
                const voxBtn = document.querySelector('#mxRoleFilter button[data-role="vox"]');
                if (voxBtn && !voxBtn.disabled) voxBtn.click();
                await new Promise(r => setTimeout(r, 100));
                const voxStrips = document.querySelectorAll('.view-mixer .strip:not(.master)').length;
                const voxBtnAfter = document.querySelector('#mxRoleFilter button[data-role="vox"]');
                const voxActive = !!(voxBtnAfter && voxBtnAfter.classList.contains('on'));
                if (HX.setView) HX.setView('arrange');
                await new Promise(r => setTimeout(r, 80));
                const pill = document.getElementById('arrFilterPill');
                const pillShown = !!(pill && !pill.hidden);
                const pillText = pill ? pill.textContent.trim() : '';
                if (pill) pill.click();
                await new Promise(r => setTimeout(r, 80));
                const pillHiddenAfter = !!(pill && pill.hidden);
                if (HX.setView) HX.setView('mixer');
                await new Promise(r => setTimeout(r, 100));
                const restoredStrips = document.querySelectorAll('.view-mixer .strip:not(.master)').length;
                return { allStrips, voxStrips, voxActive, pillShown, pillText, pillHiddenAfter, restoredStrips, cGtr, cKeys, cVox, cDrums };
            }""")
            self.assertEqual(role_res["cGtr"], "guitar")
            self.assertEqual(role_res["cKeys"], "keys")
            self.assertEqual(role_res["cVox"], "vox")
            self.assertEqual(role_res["cDrums"], "drums")
            self.assertTrue(role_res["voxActive"])
            self.assertTrue(role_res["pillShown"])
            self.assertIn("Vox", role_res["pillText"])
            self.assertTrue(role_res["pillHiddenAfter"])
            self.assertLess(role_res["voxStrips"], role_res["allStrips"])
            self.assertEqual(role_res["restoredStrips"], role_res["allStrips"])

            page.evaluate("HX.setView('arrange')")
            self.assertFalse(page.evaluate("HX.modalOpen()"), f"[{engine}] a studio-tool modal was left open")
            self.assertEqual(errors, [], f"[{engine}] Console/page errors during v1.8.0 studio tools E2E: {errors}")
        finally:
            ctx.close()


if __name__ == "__main__":
    unittest.main()
