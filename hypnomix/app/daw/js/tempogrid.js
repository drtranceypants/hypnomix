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
    if (seq === loadSeq) {
      G.set(map);
      const sig = G.map && S.session ? G.songMeter() : null;
      if (sig && String(sig) !== String(S.session.meter)) {
        S.session.meter = sig; S.session.sig = sig.slice();
        const el = HX.$ && HX.$('#timeSig');
        if (el) el.textContent = sig[0] + ' / ' + sig[1];
      }
    }
    return G.get();
  };
  /* What the engine calls the session's tempo (session_get_info) is the tempo where the playhead stands. In a song with
     a tempo map that is another number at every bar, and none of them is news. True when the map in use has it. */
  G.knows = function (bpm) {
    const v = Number(bpm), near = (a, b) => Math.abs(a - b) <= 0.02;
    const pts = G.map ? G.map.tempos : null;
    if (!pts || pts.length < 2) return Math.abs(v - sessBpm()) <= 0.005;
    return pts.some((p) => near(v, p.bpm) || (p.ramped && typeof p.bpmEnd === 'number'
      && v >= Math.min(p.bpm, p.bpmEnd) - 0.02 && v <= Math.max(p.bpm, p.bpmEnd) + 0.02));
  };
  /* the tempo at 0:00: what the view's time axis is measured in */
  G.firstBpm = (map) => {
    const m = map || G.map, p = m && Array.isArray(m.tempos) ? m.tempos[0] : null;
    return p && p.bpm > 0 && isFinite(p.bpm) ? Math.round(p.bpm * 100) / 100 : null;
  };
  /* The song's time signature. A song that starts before its first whole bar has a short bar 1 (js/regions.js puts a
     tempo map on it that way): that 1 / 4 is the pickup, and bar 2 says what the song is in. */
  G.pickup = (map) => {
    const ms = (map || G.map || {}).meters;
    if (!Array.isArray(ms) || ms.length < 2) return false;
    const len = (m) => (m.divisionsPerBar * 4) / m.noteValue, bar = (m) => (m.bbt && m.bbt.bar) || m.bar || 1;
    return bar(ms[1]) === 2 && len(ms[0]) < len(ms[1]) - 1e-9;
  };
  G.songMeter = (map) => {
    const ms = (map || G.map || {}).meters, m = Array.isArray(ms) && ms.length ? ms[G.pickup(map) ? 1 : 0] : null;
    return m && m.divisionsPerBar > 0 && m.noteValue > 0 ? [m.divisionsPerBar, m.noteValue] : null;
  };

  /* The song's tempo map written for other time signatures ([{ bar, divisions_per_bar, note_value }]), as points for
     tempo_set_points. The engine keeps a tempo change at its bar number, so 4 / 4 turned into 3 / 4 would leave every change a
     beat too early for each bar before it, and the bars beside the music. Here every beat stays at its second. A point
     sits on a beat: a change between two beats of the new time signature becomes the tempo of that whole beat. */
  G.pointsIn = function (meters) {
    const old = G.get(), now = HX.timemap({ tempos: [{ beat: 0, bpm: 120 }], meters: meters.map((m) => ({ bar: m.bar, divisionsPerBar: m.divisions_per_bar, noteValue: m.note_value })) }, 48000);
    const lineAt = (q) => {
      const bar = Math.max(1, Math.floor(now.beatToBar(q + EPS) + EPS)), m = now.meterAtBar(bar), q0 = now.barToBeat(bar);
      const beat = Math.min(m.divisionsPerBar - 1, Math.max(0, Math.floor((q - q0) / m.divQ + 1e-6)));
      return { q: q0 + beat * m.divQ, bar, beat: beat + 1, next: q0 + (beat + 1) * m.divQ };
    };
    const tempos = G.map ? G.map.tempos : fallback().tempos;
    const from = tempos.map((p) => (p.bbt ? old.barToBeat(p.bbt.bar) + (p.bbt.beat - 1 + (p.bbt.ticks || 0) / 1920) * old.meterAtBar(p.bbt.bar).divQ : p.beat || 0));
    const lines = new Map(), add = (l) => { if (!lines.has(tidy(l.q))) lines.set(tidy(l.q), l); return l; };
    from.forEach((q, i) => {
      let l = add(lineAt(q));
      const end = tempos[i].ramped && i + 1 < from.length ? from[i + 1] : q;
      while (l.q < end - 1e-6 && lines.size < 4000) l = add(lineAt(l.next));
    });
    const list = [...lines.values()].sort((a, b) => a.q - b.q), out = [];
    let clock = 0, bpm = 0;
    list.forEach((l, i) => {
      const z = list[i + 1], dq = z ? z.q - l.q : 0, due = z ? old.beatToSec(z.q) : 0;
      if (!z || !bpm || Math.abs(clock + (dq * 60) / bpm - due) > 2e-4) {
        const v = z ? (dq * 60) / Math.max(0.01, due - clock) : old.bpmAt(l.q + EPS);
        const r = Math.max(20, Math.min(400, Math.round(v * 1000) / 1000));
        if (r !== bpm) out.push({ bar: l.bar, beat: l.beat, bpm: r, time: Math.round(clock * 1e4) / 1e4 });
        bpm = r;
      }
      clock += (dq * 60) / bpm;
    });
    return out;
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
  /* where a view beat is in the music: the bar and the beat (both from 1, the beat in the meter of that bar) and how
     far into that beat (0 to 1). The engine keeps places in whole samples: what lies a sample or two before a line is on it */
  const ON_LINE = 2e-4;        /* quarter notes: 0.1 ms at 120 */
  G.where = function (vb) {
    if (!isFinite(vb)) vb = 0;
    const tm = G.get(), mq = Math.max(0, G.music(vb)), mb = mq + ON_LINE;
    const bar = Math.max(1, Math.floor(tm.beatToBar(mb) + EPS)), m = tm.meterAtBar(bar);
    const q0 = tm.barToBeat(bar), beat = Math.min(m.divisionsPerBar - 1, Math.floor(Math.max(0, mb - q0) / m.divQ));
    return { bar, beat: beat + 1, part: Math.max(0, Math.min(1, (mq + EPS - q0) / m.divQ - beat)) };
  };
  /* "bar. beat. sixteenth" at a view beat ("1. 1. 1" when there is none, never "NaN. NaN. NaN") */
  G.bbt = function (vb) {
    const at = G.where(vb);
    return at.bar + '. ' + at.beat + '. ' + (Math.min(3, Math.floor(at.part * 4)) + 1);
  };
  /* "bar.beat.sixteenth" inside a clip that starts at view beat `at`, `d` view beats after its start: 1.1.1 is the clip's
     first moment, and its bars are as long as the song's bars there */
  HX.bbtInClip = G.bbtInClip = function (at, d) {
    const tm = G.get(), from = Math.max(0, Number(at) || 0), first = Math.floor(G.barOf(from));
    let q = Math.max(0, G.viewToNote(from, Math.max(0, Number(d) || 0))) + ON_LINE, bar = 1, m = tm.meterAtBar(first);
    while (q >= m.barQ && bar < 9999) { q -= m.barQ; bar++; m = tm.meterAtBar(first + bar - 1); }
    const beat = Math.min(m.divisionsPerBar - 1, Math.floor(q / m.divQ));
    return bar + '.' + (beat + 1) + '.' + (Math.max(0, Math.min(3, Math.floor((q / m.divQ - beat) * 4))) + 1);
  };
  /* The same bars as a number: 3 = where bar 3 starts, 3.5 = the middle of it. What a dialog shows and takes when it
     asks for a bar: (view beat / 4 + 1) is only right in a 4/4 song that keeps one tempo. A position within a
     millisecond of a bar line is on it (audio starts on whole samples). */
  HX.barOf = G.barOf = function (vb) {
    const bar = G.get().beatToBar(Math.max(0, G.music(Math.max(0, Number(vb) || 0))));
    return Math.abs(bar - Math.round(bar)) < 5e-4 ? Math.round(bar) : bar;
  };
  HX.barStart = G.barStart = (bar) => Math.max(0, tidy(G.view(G.get().barToBeat(Math.max(1, Number(bar) || 1)))));
  /* how long bar `bar` is, in quarter notes: a new part for some bars is written in the meter those bars have */
  G.barLength = (bar) => G.get().meterAtBar(Math.max(1, Math.floor(Number(bar) || 1))).barQ;
  /* A clip's notes count beats of the music from the start of the clip, as the engine keeps them; the clip itself lies
     on the view's axis. From one to the other, for a clip that starts at view beat `at`: */
  HX.noteToView = G.noteToView = (at, t) => (G.map ? G.view(G.music(at) + t) - at : t);
  HX.viewToNote = G.viewToNote = (at, d) => (G.map ? G.music(at + d) - G.music(at) : d);
  /* The same two for a length that is shown, compared or written; a song that keeps one tempo gets its own number back,
     untouched by any rounding. */
  G.many = () => !!(G.map && G.map.tempos.length > 1);
  HX.noteLen = G.noteLen = (at, len) => (G.many() ? tidy(G.viewToNote(Number(at) || 0, Number(len) || 0)) : len);
  HX.viewLen = G.viewLen = (at, len) => (G.many() ? tidy(G.noteToView(Number(at) || 0, Number(len) || 0)) : len);
  /* The tempo of the music, for lengths that follow it (a synced echo, a loop made to fit, milliseconds written as
     beats). S.session.tempo is the first tempo of the song, and with a lead-in that one can be far from what is played.
     `len` view beats from view beat `at`; without `len` the four bars from there, and never the lead-in in bar 1. */
  G.playedTempo = () => (G.many() && typeof HX.pos === 'function' ? HX.tempoOf(HX.pos()) : S.session.tempo);      /* around the playhead */
  HX.tempoOf = G.tempoOf = function (at, len) {
    if (!G.many()) return S.session.tempo;
    let from = Math.max(0, Number(at) || 0), to = from + (Number(len) || 0);
    if (!(to > from)) { from = Math.max(from, G.barStart(2)); to = G.barStart(G.barOf(from) + 4); }
    const bpm = ((G.music(to) - G.music(from)) * sessBpm()) / (to - from);
    return bpm > 0 && isFinite(bpm) ? Math.round(bpm * 100) / 100 : S.session.tempo;
  };

  HX.on('session', () => { G.set(null); G.load().then(() => HX.emit('grid-read')); });
  HX.on('assistant', (x) => { if (x && x.what === 'answered' && x.how === 'approved' && S.session) setTimeout(() => G.load(), 400); });
})();
