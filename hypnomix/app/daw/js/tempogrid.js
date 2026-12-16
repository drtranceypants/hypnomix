/* HypnoMix · the bar grid through the session's tempo map.
   Clips, automation and the playhead sit on a time axis: a view beat is a second at the session's first tempo
   (HX.secToBeats), so audio stays where it plays. The bars and beats of the music move with the tempo map, so the
   grid, the bar ruler, snapping and the bar / beat readout go through HX.timemap over the engine's tempo_get_map: a
   tempo change moves the bar lines from that point on, and a ramp draws them closer (or wider) as it goes.
   Without the engine, or with an engine that has no tempo_get_map, the map is the session's tempo and meter, which
   draws the same grid as before. The map is read when a session loads, after the Assistant's changes, when the
   tempo lane reads it (js/automation.js) and when the live refresh sees the first tempo change (js/live.js). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S;
  const G = (HX.grid = { map: null, tm: null, key: '' });
  const EPS = 1e-7;
  const tidy = (x) => Math.round(x * 1e9) / 1e9;

  function meterOf() {
    const m = (S.session && S.session.meter) || [4, 4];
    const ok = (v) => typeof v === 'number' && v > 0 && isFinite(v);
    return { bar: 1, divisionsPerBar: ok(m[0]) ? m[0] : 4, noteValue: ok(m[1]) ? m[1] : 4 };
  }
  /* the session's tempo when it is a usable one: 0, negative or NaN would make every bar line Infinity or NaN */
  const sessBpm = () => { const v = S.session && S.session.tempo; return typeof v === 'number' && v > 0 && isFinite(v) ? v : 120; };
  function fallback() {
    const bpm = sessBpm();
    return { tempos: [{ beat: 0, bpm: bpm, bpmEnd: bpm, ramped: false }], meters: [meterOf()] };
  }
  /* the map in use: the engine's, or one made from the session's tempo and meter */
  G.get = function () {
    const sr = (S.session && S.session.sampleRate) || 48000, m = meterOf();
    const key = (G.map ? 'map' : 'const:' + sessBpm()) + ':' + m.divisionsPerBar + '/' + m.noteValue + ':' + sr;
    if (!G.tm || key !== G.key) {
      let map = G.map || fallback();
      if (G.map && !(Array.isArray(G.map.meters) && G.map.meters.length)) map = Object.assign({}, G.map, { meters: [m] });
      G.tm = HX.timemap(map, sr); G.key = key;
    }
    return G.tm;
  };
  G.set = function (map) {
    G.map = map && Array.isArray(map.tempos) && map.tempos.length ? map : null;
    G.tm = null;
    if (HX.arrange) HX.arrange.dirty = true;
  };
  let loadSeq = 0;
  G.load = async function () {
    const seq = ++loadSeq;                               /* a newer load (another session, an approved change) wins over a slow answer to an older one */
    if (!HX.mcp || !HX.mcp.connected || !Array.isArray(HX.mcp.tools) || !HX.mcp.tools.includes('tempo_get_map')) { G.set(null); return G.get(); }
    let map = null;
    try { map = await HX.mcp.call('tempo_get_map', {}, { quiet: true }); } catch (e) { map = null; }
    if (seq === loadSeq) G.set(map);
    return G.get();
  };
  /* view beat <-> music beat (quarter notes from the session start) */
  G.music = (vb) => G.get().secToBeat(HX.beatsToSec(vb));
  G.view = (mb) => HX.secToBeats(G.get().beatToSec(mb));

  /* the lines to draw between two view beats at zoom z (pixels a view beat): bars at least 10 px apart (every 2nd,
     4th… bar when zoomed out), beats once they are 14 px apart, half beats once those are 20 px apart. Each line is
     { at (view beat), bar, kind: bar | beat | sub }; the list carries barPx (pixels a bar near the middle) and step
     (how many bars apart the bar lines are) */
  G.lines = function (vb0, vb1, z) {
    const tm = G.get();
    /* a view edge or zoom that is not a number (a canvas not laid out yet) draws no lines, never NaN ones */
    if (!isFinite(vb0) || !isFinite(vb1) || !(z > 0) || !isFinite(z)) { const none = []; none.barPx = 0; none.step = 1; return none; }
    const m0 = Math.max(0, G.music(Math.max(0, vb0))), m1 = Math.max(m0, G.music(Math.max(0, vb1)));
    const mid = (m0 + m1) / 2, tempo = sessBpm();
    const ppb = (z * tempo) / tm.bpmAt(mid);
    const meter = tm.meterAtBar(Math.max(1, Math.floor(tm.beatToBar(mid))));
    const barPx = meter.barQ * ppb, divPx = meter.divQ * ppb;
    let step = 1; while (barPx * step < 10 && step < 64) step *= 2;
    const out = [];
    for (const g of tm.gridLines(m0, m1, ppb * 2.8)) {
      if (g.kind === 'beat' && divPx < 14) continue;
      if (g.kind === 'sub' && divPx / 2 < 20) continue;
      out.push({ at: tidy(HX.secToBeats(g.sec)), bar: g.bar, kind: g.kind });
    }
    out.barPx = barPx; out.step = step;
    return out;
  };
  /* snap a view beat to the music: step 4 = the nearest bar, otherwise the nearest step of quarter beats */
  G.snap = function (vb, step) {
    if (!isFinite(vb)) return 0;
    const tm = G.get(), mb = Math.max(0, G.music(vb));
    if (!(step > 0) || !isFinite(step)) return Math.max(0, tidy(vb));    /* no grid step to snap to (0, NaN): the beat stays where it is, never NaN */
    if (step >= 4) return Math.max(0, tidy(G.view(tm.barToBeat(Math.max(1, Math.round(tm.beatToBar(mb)))))));
    return Math.max(0, tidy(G.view(Math.round(mb / step) * step)));
  };
  /* "bar. beat. sixteenth" at a view beat, in the meter of that bar */
  G.bbt = function (vb) {
    if (!isFinite(vb)) vb = 0;                           /* the readout says 1. 1. 1, never "NaN. NaN. NaN" */
    const tm = G.get(), mb = Math.max(0, G.music(vb)) + EPS;
    const bar = Math.max(1, Math.floor(tm.beatToBar(mb) + EPS)), m = tm.meterAtBar(bar);
    const inBar = Math.max(0, mb - tm.barToBeat(bar));
    const beat = Math.min(m.divisionsPerBar - 1, Math.floor(inBar / m.divQ));
    const six = Math.min(3, Math.floor(((inBar - beat * m.divQ) / m.divQ) * 4));
    return bar + '. ' + (beat + 1) + '. ' + (six + 1);
  };

  HX.on('session', () => { G.set(null); G.load(); });
  HX.on('assistant', (x) => { if (x && x.what === 'answered' && x.how === 'approved' && S.session) setTimeout(() => G.load(), 400); });
})();
