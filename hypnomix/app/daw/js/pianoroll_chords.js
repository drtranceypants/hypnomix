/* HypnoDAW · Piano Roll chord follow.
   When the session has a Chord Track, the Piano Roll softly shades the chord tones of the chord under each beat
   and, when its own scale highlight is off, the scale tones of the song's key. The "Chords" button in the
   Piano Roll toolbar turns it on or off (on by default). With no Chord Track nothing is drawn, the button is
   hidden and nothing is fetched: the chord list is cached here and refreshed only when the Chord Track changes. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;
  const KEY = 'hx.pianoroll.chordtones';

  const P = { on: true, list: null, key: null, redraws: new Set() };
  try { P.on = localStorage.getItem(KEY) !== '0'; } catch (e) {}

  function refresh() {
    const ct = HX.chordTrack;
    P.list = ct && ct.toneList ? ct.toneList() : [];
    P.key = P.list.length && ct.keyPcs ? ct.keyPcs() : null;
  }
  const have = () => { if (!P.list) refresh(); return P.list.length > 0; };

  const light = () => document.documentElement.dataset.theme === 'light';

  function shade(ctx, g) {
    if (!P.on || !have()) return;
    const acc = HX.css('--acc') || '#e0895d';
    const tx2 = HX.css('--tx2') || '#a1a1aa';
    const lt = light();
    const keySet = P.key && !g.scaleOn ? new Set(P.key) : null;
    if (keySet) {
      ctx.fillStyle = tx2;
      ctx.globalAlpha = lt ? 0.1 : 0.07;
      for (let i = 0; i < g.rowPitches.length; i++) {
        const p = g.rowPitches[i], y = g.yOfPitch(p);
        if (y < -g.rowH || y > g.gh + g.rowH) continue;
        if (keySet.has(p % 12)) ctx.fillRect(0, y, g.gw, g.rowH);
      }
    }
    const label = HX.css('--mono') || 'monospace';
    const rel = (b) => (HX.noteLen ? HX.noteLen(g.clipStart, b - g.clipStart) : b - g.clipStart);      /* chords lie on the view's axis, the grid counts note beats */
    for (const c of P.list) {
      const x0 = Math.max(0, g.xOfBeat(rel(c.start))), x1 = Math.min(g.gw, g.xOfBeat(rel(c.end)));
      if (x1 <= x0) continue;
      const set = new Set(c.pcs);
      ctx.fillStyle = acc;
      for (let i = 0; i < g.rowPitches.length; i++) {
        const p = g.rowPitches[i], y = g.yOfPitch(p);
        if (y < -g.rowH || y > g.gh + g.rowH) continue;
        const pc = p % 12;
        if (!set.has(pc)) continue;
        ctx.globalAlpha = pc === c.root ? (lt ? 0.3 : 0.24) : (lt ? 0.2 : 0.14);
        ctx.fillRect(x0, y, x1 - x0, g.rowH);
      }
      ctx.globalAlpha = 1;
      ctx.fillStyle = acc;
      ctx.fillRect(Math.round(x0), 0, 1, g.gh);                    // a hairline where the chord starts
      if (x1 - x0 > 28) {
        ctx.globalAlpha = 0.9;
        ctx.font = '600 10.5px ' + label;
        ctx.fillText(c.label, Math.round(x0) + 4, 22);
      }
      ctx.globalAlpha = 1;
    }
    ctx.globalAlpha = 1;
  }

  function button(redraw) {
    const btn = h('button.btn.pr-scale-btn.pr-chords-btn', {
      type: 'button',
      'aria-label': 'Chord tones',
      title: 'Shade the chord tones of the Chord Track',
      'aria-pressed': String(P.on),
      'data-info': 'Softly shades the notes of the chord at each beat, from the Chord Track, so you can see which notes fit',
      onclick: () => {
        P.on = !P.on;
        try { localStorage.setItem(KEY, P.on ? '1' : '0'); } catch (e) {}
        sync();
        P.redraws.forEach((f) => f());
      },
    }, 'Chord tones');
    const sync = () => {
      btn.setAttribute('aria-pressed', String(P.on));
      btn.classList.toggle('on', P.on);
      btn.hidden = !have();
    };
    P.redraws.add(() => { if (btn.isConnected) { sync(); redraw(); } else P.redraws.delete(btn._f); });
    btn._f = Array.from(P.redraws).pop();
    btn._sync = sync;
    sync();
    return btn;
  }

  if (HX.on) HX.on('chords', () => { refresh(); P.redraws.forEach((f) => f()); });
  if (HX.on) HX.on('song-key', () => { refresh(); P.redraws.forEach((f) => f()); });
  HX.prChords = { shade, button, get enabled() { return P.on; }, get active() { return P.on && have(); } };
})();
