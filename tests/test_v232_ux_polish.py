"""Tests for v2.3.2 UX polish across slice_midi.js, doctor, UI Live tab/Extras, handoff, and review."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix import extras as X
from hypnomix import install as I
from hypnomix.app import ui as UI
from hypnomix.workflow import handoff as H
from hypnomix.workflow import review as RV
from tests import _pagejs, _timeouts

REPO = Path(__file__).resolve().parent.parent
SLICE_JS = REPO / "hypnomix" / "app" / "daw" / "js" / "slice_midi.js"


def _run_node(case: unittest.TestCase, code: str) -> dict:
    if not shutil.which("node"):
        case.skipTest("node is not installed")
    res = subprocess.run(
        ["node", "-e", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=_timeouts.scaled(30),
    )
    case.assertEqual(res.returncode, 0, res.stderr or res.stdout)
    return json.loads(res.stdout.strip().splitlines()[-1])


SLICE_SETUP = """
P.load(['util.js', 'store.js']);
HX.opHandlers = HX.opHandlers || {};
P.load(['synth_sounds.js', 'sampler_ui.js', 'slice_midi.js']);
const TOASTS = [];
HX.toast = (m) => { TOASTS.push(String(m)); };
HX.select = () => {};
const SRC = {
  id: 'src', name: 'FullMix', kind: 'audio', faderDb: 0, mute: false, solo: false,
  clips: [{ id: 'clip1', name: 'SongLoop', kind: 'audio', start: 4, len: 8, path: '/audio/song.wav', real: true }],
};
HX.S.session = { tempo: 120, sampleRate: 48000, tracks: [SRC], returns: [], master: { id: 'master' }, sig: [4, 4] };
HX.songParts = { loudness: async () => null };
const POSTS = [];
const DETTATO_TRACKS = [
  { name: 'Acoustic Grand Piano', program: 0, is_drum: false, notes: 2 },
  { name: 'Electric Bass', program: 33, is_drum: false, notes: 1 },
  { name: 'Drums', program: 0, is_drum: true, notes: 2 },
];
const MELODIC_NOTES = [
  { note: 60, startBeats: 0, lengthBeats: 1, velocity: 100, instrument: 'Acoustic Grand Piano' },
  { note: 64, startBeats: 0, lengthBeats: 1, velocity: 92, instrument: 'Acoustic Grand Piano' },
  { note: 40, startBeats: 1, lengthBeats: 1, velocity: 96, instrument: 'Electric Bass' },
];
const DRUM_NOTES = [
  { note: 36, startBeats: 0, lengthBeats: 0.25, velocity: 112, instrument: 'Drums' },
  { note: 38, startBeats: 1, lengthBeats: 0.25, velocity: 108, instrument: 'Drums' },
];
HX.api = {
  inApp: true,
  post: async (url, payload) => {
    POSTS.push([url, payload]);
    if (url === '/api/daw/audio-to-midi') {
      if (payload.mode === 'drums') {
        return { ok: true, engine: 'dettato', notes: DRUM_NOTES, tracks: DETTATO_TRACKS };
      }
      return { ok: true, engine: 'dettato', notes: MELODIC_NOTES, tracks: DETTATO_TRACKS };
    }
    if (url === '/api/daw/sounds/kit') {
      return { path: '/kits/studio.sf2', name: 'Studio Kit', instrument: 'lv2:urn:test:sf2' };
    }
    throw new Error('unexpected ' + url);
  },
};
"""


class TestSliceMidiDettatoMultiTrack(unittest.TestCase):
    def test_dettato_single_track_toast_includes_instrument_breakdown(self):
        r = _pagejs.run(
            self,
            SLICE_SETUP
            + """
run(async () => {
  const spec = await HX.sliceMidi.convertClip(SRC, SRC.clips[0], 'harmony');
  const fmtMulti = HX.sliceMidi.formatTrackBreakdown(DETTATO_TRACKS);
  const fmtSingle = HX.sliceMidi.formatTrackBreakdown([{ name: 'Piano', is_drum: false }]);
  const fmtOverflow = HX.sliceMidi.formatTrackBreakdown([
    { name: 'Piano' }, { name: 'Bass' }, { name: 'Guitar' }, { name: 'Strings' }, { name: 'Drums' }, { name: 'Synth' },
  ]);
  out({
    toast: TOASTS[0],
    detectedCount: (spec.detectedTracks || []).length,
    engine: spec.engine,
    fmtMulti,
    fmtSingle,
    fmtOverflow,
  });
});
""",
        )
        self.assertIn("Dettato · Acoustic Grand Piano, Electric Bass, Drums", r["toast"])
        self.assertEqual(r["detectedCount"], 3)
        self.assertEqual(r["engine"], "dettato")
        self.assertEqual(r["fmtMulti"], "Acoustic Grand Piano, Electric Bass, Drums")
        self.assertEqual(r["fmtSingle"], "")
        self.assertEqual(r["fmtOverflow"], "Piano, Bass, Guitar, Strings +2 more")

    def test_convert_multi_track_creates_separate_tracks_in_one_undo_step(self):
        r = _pagejs.run(
            self,
            SLICE_SETUP
            + """
run(async () => {
  const specs = await HX.sliceMidi.convertMultiTrack(SRC, SRC.clips[0]);
  const modesSent = POSTS.filter((p) => p[0] === '/api/daw/audio-to-midi').map((p) => [p[1].mode, p[1].backend]);
  const regions = Object.values(E.regions);
  const drumReg = regions.find((rg) => rg.drum);
  const beforeUndo = {
    specCount: specs.length,
    names: specs.map((s) => s.instrumentName),
    roles: specs.map((s) => s.role || null),
    soundPlans: specs.map((s) => s.soundPlan),
    engineTracks: E.tracks.length,
    localTracks: HX.S.session.tracks.length,
    historyLen: HX.S.history.length,
    historyOps: HX.S.history[0].ops.length,
    drumChannels: drumReg ? drumReg.notes.map((n) => n.channel) : [],
    toast: TOASTS[0],
    modesSent,
  };
  await HX.undo();
  const afterUndo = {
    engineTracks: E.tracks.length,
    localTracks: HX.S.session.tracks.length,
    futureLen: HX.S.future.length,
  };
  out({ beforeUndo, afterUndo });
});
""",
        )
        b = r["beforeUndo"]
        self.assertEqual(b["specCount"], 3)
        self.assertEqual(b["names"], ["Acoustic Grand Piano", "Electric Bass", "Drums"])
        self.assertEqual(b["roles"], [None, None, "drums"])
        self.assertEqual(b["soundPlans"][0], {"synth": "comping"})
        self.assertEqual(b["soundPlans"][1], {"synth": "bass"})
        self.assertIn("kit", b["soundPlans"][2])
        self.assertEqual(b["engineTracks"], 3)
        self.assertEqual(b["localTracks"], 4)  # 1 source audio + 3 MIDI tracks
        self.assertEqual(b["historyLen"], 1)
        self.assertEqual(b["historyOps"], 3)
        self.assertEqual(b["drumChannels"], [10, 10])
        self.assertEqual(b["modesSent"], [["harmony", "dettato"], ["drums", "dettato"]])
        self.assertIn("3 tracks · 5 notes · Dettato · Acoustic Grand Piano, Electric Bass, Drums", b["toast"])
        self.assertEqual(r["afterUndo"], {"engineTracks": 0, "localTracks": 1, "futureLen": 1})

    def test_convert_multi_track_works_in_demo_mode_and_exposes_menu_item(self):
        r = _pagejs.run(
            self,
            SLICE_SETUP
            + """
HX.api = { inApp: false };
HX.mcp.connected = false;
run(async () => {
  const menuLabels = HX.sliceMidi.menuItems(SRC, SRC.clips[0]).map((x) => x.label || '---');
  const specs = await HX.sliceMidi.convertMultiTrack(SRC, SRC.clips[0]);
  const before = { count: specs.length, names: specs.map((s) => s.instrumentName), history: HX.S.history.length, toast: TOASTS[0] };
  await HX.undo();
  out({ menuLabels, before, afterTracks: HX.S.session.tracks.length });
});
""",
        )
        self.assertIn("Split by Instrument (Dettato)", r["menuLabels"])
        self.assertEqual(r["before"]["count"], 3)
        self.assertEqual(r["before"]["names"], ["Acoustic Piano", "Electric Bass", "Drums"])
        self.assertEqual(r["before"]["history"], 1)
        self.assertIn("demo · Acoustic Piano, Electric Bass, Drums", r["before"]["toast"])
        self.assertEqual(r["afterTracks"], 1)


class TestDoctorLiveOSCQuery(unittest.TestCase):
    def _run_doctor_rows(self, live_here: bool, oq_available: bool, oq_raises: bool = False):
        with tempfile.TemporaryDirectory() as td:
            scripts = Path(td) / "Remote Scripts"
            scripts.mkdir()
            closed = []

            class _FakeOQ:
                http_port = 7120

                def __init__(self, timeout=0.5):
                    self.timeout = timeout

                def is_available(self):
                    if oq_raises:
                        raise RuntimeError("connection refused")
                    return oq_available

                def get_tempo(self):
                    return 124.0

                def list_tracks(self):
                    return [{"index": 0, "name": "Kick"}, {"index": 1, "name": "Bass"}]

                def close(self):
                    closed.append(True)

            with mock.patch.object(I, "uses_live", return_value=live_here), \
                    mock.patch.object(I, "remote_scripts_dir", return_value=scripts), \
                    mock.patch.object(I, "live_prefs_dir", return_value=None), \
                    mock.patch.object(I, "_live_answer", return_value=(False, "not answering")), \
                    mock.patch.object(I, "_blackhole", return_value=[]), \
                    mock.patch.object(I.shutil, "which", return_value="/usr/bin/ffmpeg"), \
                    mock.patch.object(I, "_port_open", return_value=False), \
                    mock.patch("hypnomix.live.oscquery.LiveOSCQuery", _FakeOQ):
                rows = I.doctor_rows()
            return rows, closed

    def test_doctor_reports_liveoscquery_connected_and_closes_client(self):
        rows, closed = self._run_doctor_rows(live_here=True, oq_available=True)
        self.assertEqual(closed, [True])
        oq_row = next(r for r in rows if "LiveOSCQuery" in r[1])
        self.assertEqual(oq_row[0], "✓")
        self.assertIn("7120", oq_row[1])
        self.assertIn("connected on port 7120: 124.0 BPM, 2 tracks", oq_row[2])

    def test_doctor_keeps_liveoscquery_optional_and_fail_soft_when_unavailable(self):
        for live_here in (False, True):
            for raises in (False, True):
                rows, closed = self._run_doctor_rows(live_here=live_here, oq_available=False, oq_raises=raises)
                self.assertEqual(closed, [True])
                oq_row = next(r for r in rows if "LiveOSCQuery" in r[1])
                self.assertEqual(oq_row[0], "·")
                self.assertIn("7120", oq_row[2])
        # Dettato extra row is also surfaced cleanly as optional
        self.assertTrue(any("extra [dettato]" in r[1] for r in rows))


class TestHandoffAndReviewBuriedAndPhaseSum(unittest.TestCase):
    def setUp(self):
        self.buried = {
            "id": "buried-1",
            "tool": "masking",
            "kind": "buried",
            "severity": "medium",
            "track": "Lead Vocal",
            "where": "1200 Hz",
            "problem": "buried under 'Guitar Bus' in presence (1–3 kHz): sits 8.4 dB quieter 64% of the time both play (24 s)",
            "fix": "cut 'Guitar Bus' 2–3 dB around 1200 Hz (or lift 'Lead Vocal') so 'Lead Vocal' clears presence (1–3 kHz).",
            "applies": "manual",
        }
        self.phase_sum = {
            "id": "phase-sum-1",
            "tool": "align",
            "kind": "phase",
            "severity": "medium",
            "track": "Mix",
            "where": "80 Hz",
            "problem": "summed mix loses 6.8 dB in bass (60–150 Hz) relative to the individual stems (cross-track phase cancellation)",
            "fix": "solo overlapping tracks in bass (60–150 Hz) (e.g. kick and bass or layered mics) and test flipping polarity or nudging timing until the summed low end gets fuller, not thinner.",
            "applies": "manual",
        }

    def test_handoff_jobs_and_checklists_across_all_daws(self):
        self.assertEqual(H.job_for(self.buried)[0], "buried")
        self.assertEqual(H.job_for(self.phase_sum)[0], "phase-sum")

        expected_daw_terms = {
            "live": ("EQ Eight", "Utility", "Phase Invert"),
            "reaper": ("ReaEQ", "Phase Invert (Ø)", "item"),
            "ardour": ("ACE EQ", "HypnoDAW", "polarity (Ø)"),
            "generic": ("equaliser", "polarity (Ø)", "mono"),
        }
        rows = [
            {"item": {"f": self.buried, "why": "approved, manual", "note": ""}, "t": None},
            {"item": {"f": self.phase_sum, "why": "approved, manual", "note": ""}, "t": None},
        ]
        for daw, (eq_word, phase_word, extra_word) in expected_daw_terms.items():
            md = H.checklist("Test Song", rows, daw, 120, 4)
            self.assertIn(eq_word, md, daw)
            self.assertIn("Carve 2-3 dB out of the louder competing track", md, daw)
            self.assertIn(phase_word, md, daw)
            self.assertIn(extra_word, md, daw)
            self.assertNotIn("Set Mix's Pan knob", md, daw)
            self.assertIn("finding `buried-1`", md, daw)
            self.assertIn("finding `phase-sum-1`", md, daw)

    def test_review_labels_oversight_and_html_card_rendering(self):
        self.assertEqual(RV.finding_label(self.buried), "Buried part")
        self.assertEqual(RV.finding_label(self.phase_sum), "Phase sum deficit")

        with tempfile.TemporaryDirectory() as td:
            sd = Path(td)
            (sd / "findings.json").write_text(
                json.dumps({"set": "Mix.als", "notes": [], "findings": [self.buried, self.phase_sum]}),
                encoding="utf-8",
            )
            ov = RV.oversight_payload(sd, [self.buried, self.phase_sum], prefs={}, like="runs")
            ex_b = ov["extras"]["buried-1"]
            ex_p = ov["extras"]["phase-sum-1"]
            self.assertEqual(ex_b["kind_label"], "Buried part")
            self.assertIn("louder", ex_b["why"].lower())
            self.assertIn("2-3 dB", ex_b["practice"])
            self.assertEqual(ex_p["kind_label"], "Phase sum deficit")
            self.assertIn("cancel", ex_p["why"].lower())
            self.assertIn("polarity", ex_p["practice"].lower())

            html_path = RV.build(sd)
            page = html_path.read_text(encoding="utf-8")
            self.assertIn("kind-buried", page)
            self.assertIn("kind-phase", page)
            self.assertIn("Buried part", page)
            self.assertIn("Phase sum deficit", page)

            # Verify the embedded OVERSIGHT_JS label helpers execute cleanly in Node
            script = (
                RV.OVERSIGHT_JS
                + "\nconst res = {"
                + f"bLbl: ovFindingLabel({json.dumps(self.buried)}), "
                + f"bCls: ovFindingKindClass({json.dumps(self.buried)}), "
                + f"pLbl: ovFindingLabel({json.dumps(self.phase_sum)}), "
                + f"pCls: ovFindingKindClass({json.dumps(self.phase_sum)})"
                + "};\nconsole.log(JSON.stringify(res));"
            )
            js_out = _run_node(self, script)
            self.assertEqual(js_out["bLbl"], "Buried part")
            self.assertIn("kind-buried", js_out["bCls"])
            self.assertEqual(js_out["pLbl"], "Phase sum deficit")
            self.assertIn("kind-phase", js_out["pCls"])


class TestUiLiveTransportAndDettatoExtra(unittest.TestCase):
    def test_ui_live_transport_helpers_distinguish_oscquery_abletonosc_and_device(self):
        # Extract the main inline script from hypnomix/app/ui.py PAGE
        m = re.search(r"<script>\n(.*?)\n</script><script src=", UI.PAGE, re.S)
        self.assertIsNotNone(m, "inline script not found in ui.py PAGE")
        inline_js = m.group(1)

        # Pull just the pure esc + liveTransportInfo + liveStatusText + liveTransportBanner + liveRows + liveView block
        harness = """
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let S = { state: {}, probe: { tracks: [], recording: false, error: '' } };
"""
        for fn_name in ("liveTransportInfo", "liveStatusText", "liveRows", "liveTransportBanner", "liveView"):
            fm = re.search(rf"(function {fn_name}\b[\s\S]*?\n\}})", inline_js)
            self.assertIsNotNone(fm, f"{fn_name} missing in ui.py")
            harness += "\n" + fm.group(1)

        probe = harness + """
const oqState = { live: true, live_transport: 'oscquery', live_port: 7120 };
const oscState = { live: true, live_transport: 'abletonosc', live_port: 11000 };
const devState = { live: true };
const offState = { live: false };

S.state = oqState;
const oqView = liveView();
S.state = oscState;
const oscView = liveView();
S.state = offState;
const offView = liveView();

console.log(JSON.stringify({
  oqPill: liveStatusText(oqState, false, null),
  oscPill: liveStatusText(oscState, false, null),
  devPill: liveStatusText(devState, false, null),
  offPill: liveStatusText(offState, false, null),
  noLivePill: liveStatusText(offState, true, null),
  oqView,
  oscView,
  offView,
}));
"""
        out = _run_node(self, probe)
        self.assertIn("LiveOSCQuery (port 7120)", out["oqPill"])
        self.assertIn("AbletonOSC (port 11000)", out["oscPill"])
        self.assertEqual(out["devPill"], '<b aria-hidden="true">●</b> Live device connected')
        self.assertEqual(out["offPill"], "Live device not connected")
        self.assertEqual(out["noLivePill"], "")
        self.assertIn("Connected via LiveOSCQuery (port 7120)", out["oqView"])
        self.assertIn("Connected via AbletonOSC (port 11000)", out["oscView"])
        self.assertIn("LiveOSCQuery (port 7120)", out["offView"])
        self.assertIn("AbletonOSC (port 11000)", out["offView"])

    def test_dettato_extra_metadata_and_python_gating(self):
        with mock.patch.object(X.sys, "version_info", (3, 9, 19)):
            row39 = next(r for r in X.status()["extras"] if r["id"] == "dettato")
        with mock.patch.object(X.sys, "version_info", (3, 12, 4)):
            row312 = next(r for r in X.status()["extras"] if r["id"] == "dettato")
        self.assertEqual(row312["title"], "Multi-instrument audio to MIDI (Dettato)")
        self.assertIn("Apache-2.0", row312["license"])
        self.assertIn("3.10+", row312["what"])
        self.assertFalse(row39["supported"])
        self.assertIn("3.10", row39["unsupported_reason"])
        self.assertTrue(row312["supported"])


if __name__ == "__main__":
    unittest.main()
