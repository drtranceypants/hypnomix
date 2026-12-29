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
        ["node", "-"],
        input=code,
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
  { note: 60, startBeats: 0, lengthBeats: 1, velocity: 100, instrument: 'Acoustic Grand Piano', track_name: 'Acoustic Grand Piano', program: 0, is_drum: false },
  { note: 64, startBeats: 0, lengthBeats: 1, velocity: 92, instrument: 'Acoustic Grand Piano', track_name: 'Acoustic Grand Piano', program: 0, is_drum: false },
  { note: 40, startBeats: 1, lengthBeats: 1, velocity: 96, instrument: 'Electric Bass', track_name: 'Electric Bass', program: 33, is_drum: false },
];
const DRUM_NOTES = [
  { note: 36, startBeats: 0, lengthBeats: 0.25, velocity: 112, instrument: 'Drums', track_name: 'Drums', program: 0, is_drum: true },
  { note: 38, startBeats: 1, lengthBeats: 0.25, velocity: 108, instrument: 'Drums', track_name: 'Drums', program: 0, is_drum: true },
];
HX.api = {
  inApp: true,
  post: async (url, payload) => {
    POSTS.push([url, payload]);
    if (url === '/api/daw/audio-to-midi') {
      if (payload.mode === 'multitrack') {
        return { ok: true, engine: 'dettato', notes: MELODIC_NOTES.concat(DRUM_NOTES), tracks: DETTATO_TRACKS };
      }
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
        self.assertEqual(b["modesSent"], [["multitrack", "dettato"]])
        self.assertIn("3 tracks · 5 notes · Dettato · Acoustic Grand Piano, Electric Bass, Drums", b["toast"])
        self.assertEqual(r["afterUndo"], {"engineTracks": 0, "localTracks": 1, "futureLen": 1})

    def test_convert_multi_track_drum_only_clip_and_piano_roll_is_drum_mode(self):
        r = _pagejs.run(
            self,
            SLICE_SETUP
            + """
// Simulate pianoroll.js being loaded: notesToImportJson omits is_drum_mode, so buildMidiImportJson must set it
HX.pianoRoll = {
  notesToImportJson(notes) {
    return {
      ticks_per_quarter: 480,
      time_signature: '4/4',
      channel_base: 'one',
      midi_events: (notes || []).map((n) => ({
        bar: 1, b: 1 + (n.t || 0), n: n.pitch, v: n.vel, l: n.len, channel: n.channel || 1,
      })),
    };
  },
};
// Drum-only response from single-pass Dettato multitrack
const origPost = HX.api.post;
HX.api.post = async (url, payload) => {
  if (url === '/api/daw/audio-to-midi' && payload.mode === 'multitrack') {
    POSTS.push([url, payload]);
    return {
      ok: true,
      engine: 'dettato',
      notes: DRUM_NOTES,
      tracks: [{ name: 'Drums', program: 0, is_drum: true, notes: DRUM_NOTES.length }],
    };
  }
  return origPost(url, payload);
};
run(async () => {
  const specs = await HX.sliceMidi.convertMultiTrack(SRC, SRC.clips[0]);
  const modesSent = POSTS.filter((p) => p[0] === '/api/daw/audio-to-midi').map((p) => [p[1].mode, p[1].backend]);
  const regions = Object.values(E.regions);
  out({
    modesSent,
    specCount: specs.length,
    role: specs[0].role,
    name: specs[0].instrumentName,
    regionDrumFlag: regions.length ? Boolean(regions[0].drum) : false,
    regionChannels: regions.length ? regions[0].notes.map((n) => n.channel) : [],
  });
});
""",
        )
        self.assertEqual(r["modesSent"], [["multitrack", "dettato"]])
        self.assertEqual(r["specCount"], 1)
        self.assertEqual(r["role"], "drums")
        self.assertEqual(r["name"], "Drums")
        self.assertTrue(r["regionDrumFlag"], "is_drum_mode must be true even when HX.pianoRoll.notesToImportJson is loaded")
        self.assertEqual(r["regionChannels"], [10, 10])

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

            # B-LOW-1: ovBatchHTML resolves byId[s.example] so phase-sum batch rows show "Phase sum deficit"
            batch_script = (
                RV.OVERSIGHT_JS
                + "\nconst esc = s => String(s == null ? '' : s);"
                + f"\nconst findings = {json.dumps([self.buried, self.phase_sum])};"
                + """
const ctx = {
  ov: {
    budget: {
      max: 1,
      batch: ['phase-sum-1'],
      suggestions: [{ tool: 'align', kind: 'phase', role: '', example: 'phase-sum-1', ids: ['phase-sum-1'], decision: 'skip', why: 'low priority' }],
    },
  },
  dec: {},
  esc,
  findings,
};
const html = ovBatchHTML(ctx, () => '');
console.log(JSON.stringify({ html }));
"""
            )
            batch_out = _run_node(self, batch_script)
            self.assertIn("Phase sum deficit", batch_out["html"])
            self.assertNotIn("Phase alignment", batch_out["html"])

            # B-MED-2: in-app review.js cardHTML(f) renders kindLabel badge with ovFindingKindClass inside .head
            review_js = (REPO / "hypnomix" / "app" / "review.js").read_text(encoding="utf-8")
            rv_harness = (
                RV.OVERSIGHT_JS
                + "\nconst esc = s => String(s == null ? '' : s).replace(/[&<>\"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;'}[c]));"
                + "\nconst LS = { get: (_, d) => d, set: () => {} };"
                + "\nconst window = {}, document = { addEventListener: () => {} };"
                + f"\nconst S = {{ view: 'review', rv: {{ cur: '', filter: {{ status: 'all', tool: '' }}, answers: {{}} }}, review: {{ dir: '/tmp/scan', kind: 'als', findings: {json.dumps([self.buried, self.phase_sum])}, decisions: {{}}, ab: {{}}, heard: {{}}, blind: [], oversight: {json.dumps(ov)} }} }};"
                + "\n" + review_js.replace("(function () {", "(function () { globalThis.__exposeReview = () => ({ cardHTML });")
                + "\nconst { cardHTML } = globalThis.__exposeReview();"
                + "\nconsole.log(JSON.stringify({ buried: cardHTML(S.review.findings[0]), phase: cardHTML(S.review.findings[1]) }));"
            )
            rv_out = _run_node(self, rv_harness)
            self.assertIn('class="tag kind-buried">Buried part</span>', rv_out["buried"])
            self.assertIn('class="tag kind-phase">Phase sum deficit</span>', rv_out["phase"])


class TestUiLiveTransportAndDettatoExtra(unittest.TestCase):
    def test_ui_live_transport_helpers_distinguish_oscquery_abletonosc_and_device(self):
        # Extract the main inline script from hypnomix/app/ui.py PAGE
        m = re.search(r"<script>\n(.*?)\n</script><script src=", UI.PAGE, re.S)
        self.assertIsNotNone(m, "inline script not found in ui.py PAGE")
        inline_js = m.group(1)

        # Pull just the pure esc + liveTransportInfo + liveStatusText + liveBannerKey + liveTransportBanner + liveRows + liveView block
        harness = """
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let S = { state: {}, probe: { tracks: [], recording: false, error: '' } };
let _lastLiveBannerKey = '';
"""
        for fn_name in ("liveTransportInfo", "liveStatusText", "liveBannerKey", "liveRows", "liveTransportBanner", "liveView"):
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

    def test_ui_live_transport_banner_reacts_when_transport_flips(self):
        m = re.search(r"<script>\n(.*?)\n</script><script src=", UI.PAGE, re.S)
        self.assertIsNotNone(m, "inline script not found in ui.py PAGE")
        inline_js = m.group(1)

        harness = """
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
let S = { view: 'live', state: { live: false, live_transport: '', live_port: 0, daw: 'live', job: { status: 'idle' } }, probe: { tracks: [], recording: false, error: '' } };
const POLL_MS = 5000;
let quiet = 0;
let bannerHtml = '';
let replacements = 0;
const bannerNode = {
  get outerHTML() { return bannerHtml; },
  set outerHTML(v) { bannerHtml = String(v); replacements++; },
};
const probesNode = { innerHTML: '' };
const livePill = { dataset: { t: '' }, innerHTML: '', hidden: false };
const jobTab = { hidden: true };
const mainNode = { innerHTML: '' };
const $ = (sel) => ({ '#liveTransportBanner': bannerNode, '#probes': probesNode, '#live': livePill, '#jobtab': jobTab, '#main': mainNode }[sel] || null);
const document = { querySelectorAll: () => [] };
let nextState = null;
let nextProbe = null;
const get = async (url) => (url.startsWith('/api/state') ? nextState : nextProbe);
let _lastLiveBannerKey = '';
"""
        for fn_name in ("liveTransportInfo", "liveStatusText", "liveBannerKey", "liveRows", "liveTransportBanner", "syncLiveBanner", "liveView", "pollProbe", "refresh"):
            fm = re.search(rf"((?:async )?function {fn_name}\b[\s\S]*?\n\}})", inline_js)
            self.assertIsNotNone(fm, f"{fn_name} missing in ui.py")
            harness += "\n" + fm.group(1)

        probe = harness + """
(async () => {
  mainNode.innerHTML = liveView();
  bannerHtml = liveTransportBanner(S.state, S.probe);
  const initialBanner = bannerHtml;

  // 1. Flip via refresh() (/api/state) to oscquery -> banner updates reactively
  nextState = { live: true, live_transport: 'oscquery', live_port: 7120, daw: 'live', job: { status: 'idle' }, commands_rev: '' };
  S.cmdRev = '';
  await refresh();
  const afterOq = bannerHtml;
  const repsAfterOq = replacements;

  // 2. Identical state poll causes no redundant replacement
  await refresh();
  const repsSame = replacements;

  // 3. Flip via pollProbe() (/api/probe/status) after state drops to abletonosc
  S.state = { live: true, live_transport: '', live_port: 0, daw: 'live', job: { status: 'idle' } };
  nextProbe = { tracks: [], recording: false, error: '', live_transport: 'abletonosc', live_port: 11000 };
  await pollProbe();
  const afterOsc = bannerHtml;

  console.log(JSON.stringify({ initialBanner, afterOq, repsAfterOq, repsSame, afterOsc }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        out = _run_node(self, probe)
        self.assertIn("not connected", out["initialBanner"])
        self.assertIn("Connected via LiveOSCQuery (port 7120)", out["afterOq"])
        self.assertEqual(out["repsAfterOq"], 1)
        self.assertEqual(out["repsSame"], 1)
        self.assertIn("Connected via AbletonOSC (port 11000)", out["afterOsc"])

    def test_server_live_transport_status_and_state_fields(self):
        import time
        from hypnomix.app import server as SRV

        with mock.patch.dict(SRV._LIVE_TRANSPORT_CACHE, {"ts": 0.0, "transport": "", "port": 0, "refreshing": False}):
            # LiveOSCQuery answering -> ('oscquery', 7120), cached within TTL
            with mock.patch("hypnomix.live.oscquery.detect_live_transport", return_value="oscquery") as m_det:
                tr1, p1 = SRV.live_transport_status(live_device=False)
                tr2, p2 = SRV.live_transport_status(live_device=False)
            self.assertEqual((tr1, p1), ("oscquery", 7120))
            self.assertEqual((tr2, p2), ("oscquery", 7120))
            self.assertEqual(m_det.call_count, 1)

        with mock.patch.dict(SRV._LIVE_TRANSPORT_CACHE, {"ts": 0.0, "transport": "", "port": 0, "refreshing": False}):
            # LiveOSCQuery absent: ('', 0) when Live device absent, ('abletonosc', 11000) when Live device active
            with mock.patch("hypnomix.live.oscquery.detect_live_transport", return_value="abletonosc"):
                self.assertEqual(SRV.live_transport_status(live_device=False), ("", 0))
                self.assertEqual(SRV.live_transport_status(live_device=True), ("abletonosc", 11000))

        # Verify /api/state and /api/probe/status expose live_transport and live_port end-to-end
        import urllib.request
        from http.server import ThreadingHTTPServer
        with tempfile.TemporaryDirectory() as td:
            old_home = SRV.os.environ.get("HYPNOMIX_APP_HOME")
            SRV.os.environ["HYPNOMIX_APP_HOME"] = td
            srv = ThreadingHTTPServer(("127.0.0.1", 0), SRV.make_handler(0))
            port = srv.server_address[1]
            srv.RequestHandlerClass = SRV.make_handler(port)
            th = SRV.threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with mock.patch.dict(SRV._LIVE_TRANSPORT_CACHE, {"ts": time.monotonic(), "transport": "oscquery", "port": 7120, "refreshing": False}):
                    with urllib.request.urlopen(f"{base}/api/state", timeout=5) as resp:
                        st = json.loads(resp.read().decode("utf-8"))
                    with urllib.request.urlopen(f"{base}/api/probe/status", timeout=5) as resp:
                        pr = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(st["live"])
                self.assertEqual(st["live_transport"], "oscquery")
                self.assertEqual(st["live_port"], 7120)
                self.assertEqual(pr["live_transport"], "oscquery")
                self.assertEqual(pr["live_port"], 7120)
            finally:
                srv.shutdown()
                srv.server_close()
                if old_home is None:
                    SRV.os.environ.pop("HYPNOMIX_APP_HOME", None)
                else:
                    SRV.os.environ["HYPNOMIX_APP_HOME"] = old_home

    def test_wiki_hypnojam_copy_has_no_stale_25gb_or_unreleased_claims(self):
        install_html = (REPO / "hypnomix" / "app" / "wiki" / "articles" / "20-install.html").read_text(encoding="utf-8")
        daw_html = (REPO / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        for text in (install_html, daw_html):
            self.assertNotIn("25 GB", text)
            self.assertNotIn("not released yet", text.lower())
            self.assertIn("1.9 GB", text)
            self.assertIn("mrt.cpp", text)
            self.assertIn("Setup → Extras", text)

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
