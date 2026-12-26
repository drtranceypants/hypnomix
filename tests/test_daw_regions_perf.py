"""Viewport-first priority and playback/view-yielding peak & info queues in regions.js."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import _jscheck
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

DAW_JS = Path(__file__).resolve().parent.parent / "hypnomix" / "app" / "daw" / "js"

HARNESS = r"""
var window = (typeof globalThis !== 'undefined') ? globalThis : this;
var localStorage = { getItem: function () { return null; }, setItem: function () {} };
var performance = { now: function () { return 0; } };
var viewArrangeEl = { clientWidth: 900 };
var lanesWrapEl = { clientWidth: 900 };
var document = window.document = {
  activeElement: null,
  body: null,
  documentElement: null,
  getElementById: function (id) {
    if (id === 'lanesWrap') return lanesWrapEl;
    if (id === 'viewArrange') return viewArrangeEl;
    return null;
  },
  querySelector: function () { return null; },
  querySelectorAll: function () { return []; },
  createElement: function (tag) { return { tagName: tag, style: {}, classList: { add: function () {}, remove: function () {}, contains: function () { return false; }, toggle: function () {} }, append: function () {}, setAttribute: function () {}, getAttribute: function () { return null; }, addEventListener: function () {} }; },
  createTextNode: function (t) { return { nodeType: 3, textContent: String(t) }; },
  addEventListener: function () {},
};
var HX = window.HX = {};
"""


def run_js(case, body, with_globals=True):
    cmd = _jscheck.need_runner(case)
    setup = ""
    if with_globals:
        setup = r"""
HX.PEAK_RES = 48;
HX.arrange = { dirty: false };
HX.T = { playing: false };
HX.mcp = { connected: true, tools: [] };
"""
    src = (
        HARNESS
        + (DAW_JS / "util.js").read_text(encoding="utf-8")
        + "\n"
        + (DAW_JS / "store.js").read_text(encoding="utf-8")
        + "\n"
        + setup
        + (DAW_JS / "regions.js").read_text(encoding="utf-8")
        + "\n"
        + body
    )
    with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
        f = Path(td) / "t.js"
        f.write_text(src, encoding="utf-8")
        r = subprocess.run(cmd + [str(f)], capture_output=True, text=True, timeout=_timeouts.scaled(60), encoding="utf-8")
    case.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


COMMON_HELPERS = r"""
function makeClip(id, start, len, nch) {
  var c = HX.regionToClip({
    regionId: id,
    name: 'Clip ' + id,
    type: 'audio',
    startSample: Math.round(start * 24000),
    lengthSamples: Math.round(len * 24000),
    muted: false,
  }, 48000, 120, 'PerfDemo');
  if (nch) c.nch = nch;
  return c;
}
function setupSession(tracks) {
  HX.S.session = {
    name: 'PerfDemo',
    tempo: 120,
    sampleRate: 48000,
    lengthBeats: 1000,
    loop: { on: false, start: 0, end: 16 },
    tracks: tracks,
    returns: [],
    master: null,
  };
  HX.S.ui.scrollX = 0;
  HX.S.ui.zoom = 18;
  HX.S.ui.view = 'arrange';
}
async function flush(n) {
  for (var i = 0; i < (n || 30); i++) {
    await Promise.resolve();
  }
}
"""


class RegionsPerfQueueTests(unittest.TestCase):
    def test_viewport_and_selected_clips_fetch_before_offscreen_clips(self):
        r = run_js(self, COMMON_HELPERS + r"""
(async function () {
  var calls = [];
  HX.mcp.call = async function (tool, args) {
    calls.push({ tool: tool, id: args.regionId || args.region_id, start: args.start_samples || 0 });
    await Promise.resolve();
    if (tool === 'region_get_info') {
      return { audio: { gainDb: 0 }, fadeInSamples: 64, fadeOutSamples: 64 };
    }
    if (tool === 'region_get_peaks') {
      var n = Math.max(1, Math.ceil((args.length_samples || 1) / (args.samples_per_pixel || 1)));
      var pk = [];
      for (var i = 0; i < n; i++) pk.push([-0.25, 0.25]);
      return { channelsInRegion: 1, npeaks: n, channels: [{ peaks: pk }] };
    }
    return {};
  };

  /* Off-screen clips at beats 400..430 added BEFORE viewport clip at beat 4 and selected clip at beat 800 */
  var off1 = makeClip('off1', 400, 4);
  var off2 = makeClip('off2', 410, 4);
  var off3 = makeClip('off3', 420, 4);
  var off4 = makeClip('off4', 430, 4);
  var hid = makeClip('hid', 4, 4);
  var vp = makeClip('vp', 4, 4);
  var sel = makeClip('sel', 800, 4);

  setupSession([
    { id: 't1', name: 'Track 1', kind: 'audio', real: true, clips: [off1, off2, off3, off4] },
    { id: 't2', name: 'Folded Child', kind: 'audio', real: true, hidden: true, clips: [hid] },
    { id: 't3', name: 'Track 3', kind: 'audio', real: true, clips: [vp, sel] },
  ]);
  HX.S.ui.clipId = 'sel';

  var pris = {
    sel: HX.clipPriority(sel),
    vp: HX.clipPriority(vp),
    hid: HX.clipPriority(hid),
    off1: HX.clipPriority(off1),
  };

  HX.emit('session');
  await flush(60);

  var infoOrder = calls.filter(function (x) { return x.tool === 'region_get_info'; }).map(function (x) { return x.id; });
  var peakOrder = calls.filter(function (x) { return x.tool === 'region_get_peaks'; }).map(function (x) { return x.id; });
  print(JSON.stringify({
    pris: pris,
    infoOrder: infoOrder,
    peakOrder: peakOrder,
    allDone: [off1, off2, off3, off4, hid, vp, sel].every(function (c) { return !c.loading && c.gainKnown && !c.peakErr; }),
  }));
})();
""")
        self.assertEqual(r["pris"], {"sel": 0, "vp": 1, "hid": 2, "off1": 2})
        self.assertEqual(r["infoOrder"][:2], ["sel", "vp"])
        self.assertEqual(r["peakOrder"][:2], ["sel", "vp"])
        self.assertEqual(r["infoOrder"][2:], ["hid", "off1", "off2", "off3", "off4"])
        self.assertEqual(r["peakOrder"][2:], ["hid", "off1", "off2", "off3", "off4"])
        self.assertTrue(r["allDone"])

    def test_playback_defers_offscreen_coarse_and_resumes_on_stop(self):
        r = run_js(self, COMMON_HELPERS + r"""
(async function () {
  var calls = [];
  HX.mcp.call = async function (tool, args) {
    calls.push({ tool: tool, id: args.regionId || args.region_id });
    await Promise.resolve();
    if (tool === 'region_get_info') return { audio: { gainDb: 0 }, fadeInSamples: 64, fadeOutSamples: 64 };
    if (tool === 'region_get_peaks') return { channelsInRegion: 1, npeaks: 4, channels: [{ peaks: [[-0.2, 0.2], [-0.2, 0.2], [-0.2, 0.2], [-0.2, 0.2]] }] };
    return {};
  };

  var off1 = makeClip('off1', 400, 4);
  var off2 = makeClip('off2', 420, 4);
  var vp = makeClip('vp', 4, 4);
  var sel = makeClip('sel', 800, 4);
  setupSession([{ id: 't1', name: 'Track 1', kind: 'audio', real: true, clips: [off1, off2, vp, sel] }]);
  HX.S.ui.clipId = 'sel';
  HX.T.playing = true;

  HX.emit('session');
  await flush(40);

  var duringPlayInfo = calls.filter(function (x) { return x.tool === 'region_get_info'; }).map(function (x) { return x.id; });
  var duringPlayPeaks = calls.filter(function (x) { return x.tool === 'region_get_peaks'; }).map(function (x) { return x.id; });
  var off1LoadingDuringPlay = off1.loading;

  /* Stop playback -> deferred off-screen clips resume cleanly */
  HX.T.playing = false;
  HX.emit('transport');
  await flush(60);

  var afterStopPeaks = calls.filter(function (x) { return x.tool === 'region_get_peaks'; }).map(function (x) { return x.id; });
  print(JSON.stringify({
    duringPlayInfo: duringPlayInfo,
    duringPlayPeaks: duringPlayPeaks,
    off1LoadingDuringPlay: off1LoadingDuringPlay,
    afterStopPeaks: afterStopPeaks,
    allDone: [off1, off2, vp, sel].every(function (c) { return !c.loading && c.gainKnown && !c.peakErr; }),
  }));
})();
""")
        self.assertEqual(r["duringPlayInfo"], ["sel", "vp"])
        self.assertEqual(r["duringPlayPeaks"], ["sel", "vp"])
        self.assertTrue(r["off1LoadingDuringPlay"])
        self.assertEqual(r["afterStopPeaks"], ["sel", "vp", "off1", "off2"])
        self.assertTrue(r["allDone"])

    def test_non_arrange_view_defers_coarse_unless_explicit_selected_and_resumes_on_arrange(self):
        r = run_js(self, COMMON_HELPERS + r"""
(async function () {
  var calls = [];
  HX.mcp.call = async function (tool, args) {
    calls.push({ tool: tool, id: args.regionId || args.region_id });
    await Promise.resolve();
    if (tool === 'region_get_info') return { audio: { gainDb: 0 }, fadeInSamples: 64, fadeOutSamples: 64 };
    if (tool === 'region_get_peaks') return { channelsInRegion: 1, npeaks: 4, channels: [{ peaks: [[-0.2, 0.2], [-0.2, 0.2], [-0.2, 0.2], [-0.2, 0.2]] }] };
    return {};
  };

  var off1 = makeClip('off1', 400, 4);
  var vp = makeClip('vp', 4, 4);
  var sel = makeClip('sel', 800, 4);
  setupSession([{ id: 't1', name: 'Track 1', kind: 'audio', real: true, clips: [off1, vp, sel] }]);
  HX.S.ui.clipId = 'sel';
  HX.S.ui.view = 'session';

  HX.emit('session');
  await flush(40);

  var inSessionPeaks = calls.filter(function (x) { return x.tool === 'region_get_peaks'; }).map(function (x) { return x.id; });
  var inSessionInfo = calls.filter(function (x) { return x.tool === 'region_get_info'; }).map(function (x) { return x.id; });

  /* Explicit HX.loadClipPeaks on selected clip in Session view is allowed, while vp/off1 stay deferred */
  HX.loadClipPeaks(sel);
  await flush(30);
  var afterExplicitSelPeaks = calls.filter(function (x) { return x.tool === 'region_get_peaks'; }).map(function (x) { return x.id; });

  /* Switch back to Arrange -> deferred vp and off1 resume cleanly */
  HX.S.ui.view = 'arrange';
  HX.emit('view', 'arrange');
  await flush(60);
  var afterArrangePeaks = calls.filter(function (x) { return x.tool === 'region_get_peaks'; }).map(function (x) { return x.id; });

  print(JSON.stringify({
    inSessionPeaks: inSessionPeaks,
    inSessionInfo: inSessionInfo,
    afterExplicitSelPeaks: afterExplicitSelPeaks,
    afterArrangePeaks: afterArrangePeaks,
    allDone: [off1, vp, sel].every(function (c) { return !c.loading && c.gainKnown && !c.peakErr; }),
  }));
})();
""")
        self.assertEqual(r["inSessionPeaks"], [])
        self.assertEqual(r["inSessionInfo"], ["sel", "vp"])
        self.assertEqual(r["afterExplicitSelPeaks"], ["sel"])
        self.assertEqual(r["afterArrangePeaks"], ["sel", "vp", "off1"])
        self.assertTrue(r["allDone"])

    def test_mid_loop_yield_requeues_without_error_or_duplicates(self):
        r = run_js(self, COMMON_HELPERS + r"""
(async function () {
  var peakCalls = [];
  var resolvers = [];
  HX.mcp.call = function (tool, args) {
    if (tool === 'region_get_info') return Promise.resolve({ audio: { gainDb: 0 }, fadeInSamples: 64, fadeOutSamples: 64 });
    if (tool === 'region_get_peaks') {
      peakCalls.push({ id: args.region_id, start: args.start_samples });
      return new Promise(function (resolve) { resolvers.push({ resolve: resolve, args: args }); });
    }
    return Promise.resolve({});
  };

  /* 500-beat clip at 48 pts/beat = 24000 points; with nch=2 -> CH=20000 -> 2 chunks (start 0, then start 20000*spb/48) */
  var offLong = makeClip('offLong', 400, 500, 2);
  offLong.gainKnown = true;
  setupSession([{ id: 't1', name: 'Track 1', kind: 'audio', real: true, clips: [offLong] }]);
  HX.emit('session');
  await flush(10);

  var callsBeforeYield = peakCalls.length;
  /* Start playback mid-loop before chunk 0 resolves -> chunk 1 must NOT fire */
  HX.T.playing = true;
  resolvers.shift().resolve({ channelsInRegion: 2, npeaks: 20000, channels: [{ peaks: new Array(20000).fill([-0.1, 0.1]) }] });
  await flush(20);

  var midState = {
    callsAfterChunk0: peakCalls.length,
    loading: offLong.loading,
    peakErr: offLong.peakErr || null,
  };

  /* Stop playback -> offLong resumes and completes cleanly once */
  HX.T.playing = false;
  HX.emit('transport');
  await flush(15);
  while (resolvers.length) {
    var item = resolvers.shift();
    var n = Math.min(20000, Math.ceil((item.args.length_samples || 1) / (item.args.samples_per_pixel || 1)));
    item.resolve({ channelsInRegion: 2, npeaks: n, channels: [{ peaks: new Array(n).fill([-0.2, 0.2]) }] });
    await flush(15);
  }

  print(JSON.stringify({
    callsBeforeYield: callsBeforeYield,
    midState: midState,
    finalCalls: peakCalls.length,
    finalLoading: offLong.loading,
    finalPeakErr: offLong.peakErr || null,
  }));
})();
""")
        self.assertEqual(r["callsBeforeYield"], 1)
        self.assertEqual(r["midState"]["callsAfterChunk0"], 1)
        self.assertTrue(r["midState"]["loading"])
        self.assertIsNone(r["midState"]["peakErr"])
        self.assertEqual(r["finalCalls"], 3)  # 1 chunk before yield + clean 2-chunk pass on resume
        self.assertFalse(r["finalLoading"])
        self.assertIsNone(r["finalPeakErr"])

    def test_a_song_with_1200_clips_in_view_asks_for_each_waveform_once(self):
        r = run_js(self, COMMON_HELPERS + r"""
(async function () {
  var n = 0, one = 0;
  HX.mcp.call = async function (tool, args) {
    if (tool !== 'region_get_peaks') return {};
    n++; one = Math.ceil(args.length_samples / args.samples_per_pixel);
    var pk = []; for (var i = 0; i < one; i++) pk.push([-0.25, 0.25]);
    return { npeaks: one, channels: [{ peaks: pk }] };
  };
  var clips = [];
  for (var i = 0; i < 1200; i++) clips.push(makeClip('c' + i, i, 2));
  setupSession([{ id: 't1', name: 'T', kind: 'audio', real: true, clips: clips }]);
  async function draw(list, spp) {
    list.forEach(function (c) { HX.peaks.want(c, spp, 0, c.lenS); });
    for (var k = 0; k < 400 && (k < 20 || HX.peaks.stats().queued || HX.peaks.stats().inflight); k++) await new Promise(function (ok) { setTimeout(ok, 10); });
  }
  var out = {};
  await draw(clips, 1024); out.first = n; n = 0;
  await draw(clips, 1024); out.second = n;
  HX.peaks.drop('c0'); out.dropped = HX.peaks.stats().tiles; n = 0;
  await draw(clips, 1024); out.again = n;
  HX.peaks.clear(); n = 0;
  var long = []; for (var j = 0; j < 1000; j++) long.push(makeClip('l' + j, j, 1365));
  HX.S.session.tracks[0].clips = long;
  await draw(long, 16384); out.bounded = HX.peaks.stats().tiles; out.points = one;
  console.log(JSON.stringify(out)); process.exit(0);
})();
""")
        self.assertEqual((r["first"], r["second"], r["dropped"], r["again"]), (1200, 0, 1199, 1), r)
        self.assertGreater(r["points"], 1900)
        self.assertLessEqual(r["bounded"] * r["points"], 900 * 2048, "the cache stays bounded")

    def test_fine_tiles_keep_priority_and_missing_globals_stay_safe(self):
        r = run_js(self, COMMON_HELPERS + r"""
(async function () {
  HX.PEAK_RES = 48;
  HX.mcp = { connected: true, tools: [] };
  var peakOrder = [];
  var pending = [];
  HX.mcp.call = function (tool, args) {
    if (tool === 'region_get_info') return Promise.resolve({ audio: { gainDb: 0 }, fadeInSamples: 64, fadeOutSamples: 64 });
    if (tool === 'region_get_peaks') {
      peakOrder.push({ id: args.region_id, spp: Math.round(args.samples_per_pixel) });
      return new Promise(function (resolve) { pending.push({ resolve: resolve, args: args }); });
    }
    return Promise.resolve({});
  };

  /* Test without HX.T, without HX.arrange, without S.ui.view, and without document.getElementById */
  delete HX.T;
  delete HX.arrange;
  delete HX.S.ui.view;
  var origGetById = document.getElementById;
  document.getElementById = null;

  var c1 = makeClip('c1', 4, 4); c1.gainKnown = true;
  var c2 = makeClip('c2', 12, 4); c2.gainKnown = true;
  var c3 = makeClip('c3', 20, 50); c3.gainKnown = true;
  setupSession([{ id: 't1', name: 'Track 1', kind: 'audio', real: true, clips: [c1, c2, c3] }]);
  delete HX.S.ui.view;

  /* 2 fine tiles occupy PEAK_INFLIGHT=2, then coarse c1 & c2 enqueue pri=1 into peakQ;
     when 1st fine tile resolves, 3rd fine tile (pri=0) enters peakQ and must run before 2nd coarse (pri=1) */
  HX.peaks.want(c3, 256, 0, 256 * 2048 * 2);
  await new Promise(function (res) { setTimeout(res, 170); });
  HX.emit('session');
  await flush(10);

  /* Resolve 1st fine tile: peakQ had [coarse c1 (pri=1), coarse c2 (pri=1)], then 2nd fine tile finishes -> let's resolve both initial fine tiles */
  pending.shift().resolve({ channelsInRegion: 1, npeaks: 4, channels: [{ peaks: [[-0.1, 0.1]] }] });
  await flush(10);
  /* Now 2nd fine tile + 1st coarse are in flight, and 2nd coarse (pri=1) is waiting in peakQ.
     Queue another fine tile and wait for pump(), then resolve 2nd fine tile: new fine tile (pri=0) must beat waiting coarse (pri=1)! */
  HX.peaks.want(c3, 512, 0, 512 * 100);
  await new Promise(function (res) { setTimeout(res, 170); });
  while (pending.length) {
    pending.shift().resolve({ channelsInRegion: 1, npeaks: 4, channels: [{ peaks: [[-0.1, 0.1]] }] });
    await flush(10);
  }

  document.getElementById = origGetById;
  print(JSON.stringify({
    priC1: HX.clipPriority(c1),
    peakOrder: peakOrder,
    c1Done: !c1.loading && !c1.peakErr,
    c2Done: !c2.loading && !c2.peakErr,
  }));
})();
""", with_globals=False)
        self.assertEqual(r["priC1"], 1)
        self.assertTrue(r["c1Done"])
        self.assertTrue(r["c2Done"])
        fine512_idx = next(i for i, p in enumerate(r["peakOrder"]) if p["id"] == "c3" and p["spp"] == 512)
        c2_idx = next(i for i, p in enumerate(r["peakOrder"]) if p["id"] == "c2")
        self.assertLess(fine512_idx, c2_idx)


if __name__ == "__main__":
    unittest.main()
