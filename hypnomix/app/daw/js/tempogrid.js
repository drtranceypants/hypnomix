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
    return { bar: 1, divisionsPerBar: m[0], noteValue: m[1] };
  }
  function fallback() {
    const bpm = (S.session && S.session.tempo) || 120;
    return { tempos: [{ beat: 0, bpm: bpm, bpmEnd: bpm, ramped: false }], meters: [meterOf()] };
  }
  /* the map in use: the engine's, or one made from the session's tempo and meter */
  G.get = function () {
    const sr = (S.session && S.session.sampleRate) || 48000, m = meterOf();
    const key = (G.map ? 'map' : 'const:' + ((S.session && S.session.tempo) || 120)) + ':' + m.divisionsPerBar + '/' + m.noteValue + ':' + sr;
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
  G.load = async function () {
    if (!HX.mcp || !HX.mcp.connected || !HX.mcp.tools.includes('tempo_get_map')) { G.set(null); return G.get(); }
    try { G.set(await HX.mcp.call('tempo_get_map', {}, { quiet: true })); } catch (e) { G.set(null); }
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
    const m0 = Math.max(0, G.music(Math.max(0, vb0))), m1 = Math.max(m0, G.music(Math.max(0, vb1)));
    const mid = (m0 + m1) / 2, tempo = (S.session && S.session.tempo) || 120;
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
    const tm = G.get(), mb = Math.max(0, G.music(vb));
    if (step >= 4) return Math.max(0, tidy(G.view(tm.barToBeat(Math.max(1, Math.round(tm.beatToBar(mb)))))));
    return Math.max(0, tidy(G.view(Math.round(mb / step) * step)));
  };
  /* "bar. beat. sixteenth" at a view beat, in the meter of that bar */
  G.bbt = function (vb) {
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
