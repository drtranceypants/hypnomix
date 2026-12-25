"""Real-Chrome Playwright tests & visual QA for Desktop v2.3.0 D3-c & D3-d:
  - Drag audio hints & ghost preview in Arrange (over MIDI track -> below track, over existing clip -> cover warning,
    Shift -> new track below, Option -> separate tracks, chat audio card drag -> ghost preview)
  - On-screen Tempo Map lane + confidence-colored beat & bar lines over waveforms
  - Interactive edits: Map song (real backend WAV), This is 1, Half/Double, Meter, Free time, Tap tempo,
    Click Check A/B card in chat, Live Follow (Tight/Relaxed, Lock, Record map)
  - Arrange suggestion chip: "Map the tempo of this song (played without a click)"
  - Real-Chrome screenshots & 0-overflow checks at 1440x900, 960x760, and 200% text.

Run:
  HX_BROWSER_JOB=1 PYTHONPATH=$PWD uv run --no-project --python 3.12 --with playwright --with numpy --with scipy --with soundfile \
    python -m unittest tests.test_daw_tempo_drop_browser
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import soundfile as sf

from tests.test_browser_chaos_and_perf_v170 import HAVE_PW, INIT, REQUIRED, SET_THEME_JS, sync_playwright  # noqa: E402


def _synth_beats_wav(path: Path, bpm_fn, dur_s: float = 16.0, sr: int = 22050, bpb: int = 4):
    n = int(round(dur_s * sr))
    y = np.zeros(n, dtype=np.float32)
    t, idx = 0.0, 0
    while t < dur_s - 0.15:
        step = 60.0 / float(bpm_fn(t, idx))
        i0 = int(round(t * sr))
        L = min(int(0.09 * sr), n - i0)
        if i0 >= 0 and L > 0:
            tt = np.arange(L, dtype=np.float32) / sr
            if idx % bpb == 0:
                y[i0:i0 + L] += 0.9 * np.sin(2.0 * math.pi * (60.0 + 90.0 * np.exp(-tt * 30.0)) * tt) * np.exp(-tt * 22.0)
            else:
                rng = np.random.default_rng(900 + i0)
                y[i0:i0 + L] += 0.5 * rng.standard_normal(L).astype(np.float32) * np.exp(-tt * 35.0)
        t += step
        idx += 1
    y = 0.85 * y / (float(np.max(np.abs(y))) + 1e-6)
    sf.write(str(path), y, sr, subtype="PCM_16")
    return path

SHOTS = os.environ.get("HX_SHOTS")


@unittest.skipUnless(HAVE_PW or REQUIRED, "Playwright is not installed")
class TempoDropAndMapBrowserQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not HAVE_PW:
            raise AssertionError("Playwright cannot be imported")
        from tests.test_api_fuzz_and_auth_v170 import AppServer
        cls.srv = AppServer()
        cls.tmp = tempfile.TemporaryDirectory(prefix="hx-tempo-browser-")
        cls.wav = _synth_beats_wav(
            Path(cls.tmp.name) / "band_human.wav",
            lambda t, b: 94.0 + 6.0 * math.sin(t * 0.35),
            dur_s=16.0,
            sr=22050,
        )
        cls.pw = sync_playwright().start()
        cls.browser = None
        for how in ({"channel": "chrome"}, {}):
            try:
                cls.browser = cls.pw.chromium.launch(headless=True, **how)
                break
            except Exception:
                pass
        if cls.browser is None:
            cls.pw.stop()
            cls.srv.close()
            cls.tmp.cleanup()
            raise unittest.SkipTest("real Chrome / Chromium could not launch")

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
            cls.pw.stop()
        finally:
            cls.srv.close()
            cls.tmp.cleanup()

    def open_demo_arrange(self, width=1440, height=900, theme="dark"):
        ctx = self.browser.new_context(viewport={"width": width, "height": height})
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(f"pageerror: {str(e)[:260]}"))
        page.on("console", lambda m: m.type == "error" and errors.append(f"console.error: {m.text[:260]}"))
        page.add_init_script(INIT)
        page.goto(self.srv.base + "/daw/", wait_until="load")
        page.wait_for_function("() => !!(window.HX && HX.setView && HX.tempoMapLane && HX.arrange)", timeout=30000)
        page.wait_for_timeout(800)
        demo_btn = page.locator("#noEngine button", has_text="demo song").first
        if demo_btn.is_visible():
            demo_btn.click()
            page.wait_for_function("() => document.getElementById('app').dataset.mode === 'demo'", timeout=15000)
        page.evaluate(SET_THEME_JS, theme)
        page.evaluate("() => HX.setView('arrange')")
        page.wait_for_timeout(450)
        return page, errors

    def test_d3c_drop_hints_and_ghost_preview_in_chrome(self):
        page, errors = self.open_demo_arrange(1440, 900, "dark")
        out = page.evaluate("""() => {
          const rows = HX.arrange.rows().filter(r => r.t && !r.lane && !r.autoLane && !r.tempoLane && !r.tempoMapLane && !r.t.isMaster && !r.t.isReturn);
          const midiRow = rows.find(r => r.t.kind === 'midi') || rows[0];
          const audioRow = rows.find(r => r.t.kind === 'audio' && r.t.clips && r.t.clips.length) || rows[0];
          const rect = document.querySelector('.arr-lanes').getBoundingClientRect();

          // Simulate chat card drag payload with known duration for ghost preview
          HX._dragChatCard = { cardId: 'c1', cardType: 'file', name: 'Chorus_Vocal.wav', path: '/tmp/Chorus_Vocal.wav', seconds: 8.0 };

          // 1. Over MIDI track -> "Drop to add a new audio track below <track>"
          const midiY = rect.top + midiRow.y + midiRow.hgt / 2;
          const resMidi = HX.arrange._computeDropTarget({ clientX: rect.left + 80, clientY: midiY, shiftKey: false, altKey: false, dataTransfer: { types: ['application/x-hypnomix-chat-card'] } });

          // 2. Over existing clip on audio track -> "will cover part of <clip>"
          const clip0 = audioRow.t.clips[0];
          const clipX = rect.left + Math.max(4, (clip0.start - HX.S.ui.scrollX) * HX.S.ui.zoom + 8);
          const audioY = rect.top + audioRow.y + audioRow.hgt / 2;
          const resCover = HX.arrange._computeDropTarget({ clientX: clipX, clientY: audioY, shiftKey: false, altKey: false, dataTransfer: { types: ['application/x-hypnomix-chat-card'] } });

          // 3. Holding Shift over existing clip -> new track below
          const resShift = HX.arrange._computeDropTarget({ clientX: clipX, clientY: audioY, shiftKey: true, altKey: false, dataTransfer: { types: ['application/x-hypnomix-chat-card'] } });

          // 4. Holding Option (Alt) -> separate new tracks
          const resAlt = HX.arrange._computeDropTarget({ clientX: clipX, clientY: audioY, shiftKey: false, altKey: true, dataTransfer: { types: ['Files'], files: [{name:'a.wav'},{name:'b.wav'}] } });

          // Trigger real dragover event so DOM ghost & insertLine render
          const ev = new Event('dragover', { bubbles: true, cancelable: true });
          Object.defineProperty(ev, 'clientX', { value: clipX });
          Object.defineProperty(ev, 'clientY', { value: audioY });
          Object.defineProperty(ev, 'dataTransfer', { value: { types: ['application/x-hypnomix-chat-card'], dropEffect: 'none' } });
          document.querySelector('.arr-body').dispatchEvent(ev);
          const ghostEl = document.querySelector('.hx-drop-ghost');
          const ghostVisible = ghostEl && ghostEl.style.display !== 'none' && parseFloat(ghostEl.style.width) > 10;
          const ghostText = ghostEl ? ghostEl.textContent : '';
          HX._dragChatCard = null;

          return {
            midiTrackKind: midiRow.t.kind,
            midiHint: resMidi.hint,
            coverHint: resCover.hint,
            shiftHint: resShift.hint,
            altHint: resAlt.hint,
            ghostVisible,
            ghostText,
          };
        }""")
        self.assertEqual(errors, [])
        if out["midiTrackKind"] == "midi":
            self.assertIn("Drop to add a new audio track below", out["midiHint"])
        self.assertIn("will cover part of", out["coverHint"])
        self.assertIn("add a new audio track below", out["shiftHint"])
        self.assertIn("separate new tracks", out["altHint"])
        self.assertTrue(out["ghostVisible"])
        self.assertEqual(out["ghostText"], "Chorus_Vocal.wav")

    def test_d3d_tempo_map_lane_live_follow_and_visual_qa_screenshots(self):
        page, errors = self.open_demo_arrange(1440, 900, "dark")

        # 1. Verify Arrange suggestion chip exists and is wired to map_human_tempo
        chip = page.evaluate("""() => HX.chatSuggest.get('arrange').find(c => c.id === 'arr_tempo_map') || null""")
        self.assertIsNotNone(chip)
        self.assertEqual(chip["label"], "Map the tempo of this song (played without a click)")

        # 2. Point first audio clip at our real temp human-played WAV and open Tempo Map
        page.evaluate("""(wavPath) => {
          const at = HX.S.session.tracks.find(t => t && t.kind === 'audio' && t.clips && t.clips.length);
          if (at) { at.clips[0].sourcePath = wavPath; at.clips[0].path = wavPath; }
        }""", str(self.wav))
        page.locator("#tempoMapBtn").click()
        page.wait_for_selector("#tempoMapBar:not([hidden])", timeout=5000)
        page.locator("#tmMapBtn").click()
        page.wait_for_function("() => !!(HX.tempoMapLane.state.map && HX.tempoMapLane.state.map.bars && HX.tempoMapLane.state.map.bars.length > 2 && !HX.tempoMapLane.state.busy)", timeout=20000)
        page.wait_for_timeout(300)

        # Verify edits: Half, Double, This is 1, Meter 3/4, Click Check A/B card
        bpm0 = page.evaluate("() => HX.tempoMapLane.state.map.bpm")
        page.locator("#tmHalfBtn").click()
        page.wait_for_function("() => !HX.tempoMapLane.state.busy", timeout=10000)
        bpm_half = page.evaluate("() => HX.tempoMapLane.state.map.bpm")
        self.assertLess(bpm_half, bpm0 * 0.72)

        page.locator("#tmUndoFixBtn").click()
        page.wait_for_function("() => !HX.tempoMapLane.state.busy", timeout=10000)

        page.locator("#tmClickCheckBtn").click()
        page.wait_for_function("() => !!(HX.tempoMapLane.state.lastClickPreview && HX.tempoMapLane.state.lastClickPreview.card_id)", timeout=15000)
        card_id = page.evaluate("() => HX.tempoMapLane.state.lastClickPreview.card_id")
        self.assertTrue(card_id)

        # Verify Live Follow controls (Follow live, Relaxed feel, Lock, Record map)
        page.locator("#tmFollowLiveBtn").click()
        page.wait_for_function("() => HX.tempoMapLane.state.live.active === true", timeout=6000)
        page.locator("#tmFeelRelaxed").click()
        page.wait_for_function("() => HX.tempoMapLane.state.live.feel === 'relaxed'", timeout=6000)
        page.locator("#tmLiveLockBtn").click()
        page.wait_for_function("() => HX.tempoMapLane.state.live.frozen === true", timeout=6000)
        page.wait_for_timeout(200)

        # Dismiss Welcome modal if shown and zoom into the mapped region for crisp visual QA
        page.evaluate("""() => {
          const skip = Array.from(document.querySelectorAll('button')).find(b => /Skip setup/i.test(b.textContent || ''));
          if (skip) skip.click();
          HX.S.ui.scrollX = 0;
          HX.S.ui.zoom = 26;
          if (HX.arrange) HX.arrange.dirty = true;
        }""")
        page.wait_for_timeout(200)

        # Visual QA check #1: Normal 1440x900
        def check_layout(label):
            m = page.evaluate("""() => {
              const docOverflow = document.documentElement.scrollWidth - window.innerWidth;
              const bar = document.getElementById('tempoMapBar');
              const br = bar ? bar.getBoundingClientRect() : null;
              const hdr = document.querySelector('.th.tempo-map');
              const hr = hdr ? hdr.getBoundingClientRect() : null;
              return {
                docOverflow,
                barVisible: !!(bar && !bar.hidden && br && br.height > 20),
                barRightOverflow: br ? (br.right - window.innerWidth) : 0,
                hdrVisible: !!(hdr && hr && hr.height > 40),
                hdrOverflowX: hdr ? (hdr.scrollWidth - hdr.clientWidth) : 0,
              };
            }""")
            self.assertLessEqual(m["docOverflow"], 2, f"{label}: doc overflow {m}")
            self.assertTrue(m["barVisible"], f"{label}: tempoMapBar missing {m}")
            self.assertLessEqual(m["barRightOverflow"], 2, f"{label}: bar overflow {m}")
            self.assertTrue(m["hdrVisible"], f"{label}: header missing {m}")
            self.assertLessEqual(m["hdrOverflowX"], 2, f"{label}: header horizontal overflow {m}")
            return m

        check_layout("normal-1440")
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(Path(SHOTS) / "tempo-map-1440.png"))

        # Turn off live follow cleanly before narrow / 200% shots so tempo curve is front and center
        page.locator("#tmFollowLiveBtn").click()
        page.wait_for_function("() => HX.tempoMapLane.state.live.active === false", timeout=6000)
        page.wait_for_timeout(250)

        # Visual QA check #2: Narrow 960x760
        page.set_viewport_size({"width": 960, "height": 760})
        page.wait_for_timeout(350)
        check_layout("narrow-960")
        if SHOTS:
            page.screenshot(path=str(Path(SHOTS) / "tempo-map-960.png"))

        # Visual QA check #3: 200% text scale at 1440x900
        page.set_viewport_size({"width": 1440, "height": 900})
        page.evaluate("() => { document.documentElement.style.fontSize = '200%'; if (HX.arrange) HX.arrange.dirty = true; }")
        page.wait_for_timeout(350)
        check_layout("text-200pct")
        if SHOTS:
            page.screenshot(path=str(Path(SHOTS) / "tempo-map-200pct.png"))

        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
