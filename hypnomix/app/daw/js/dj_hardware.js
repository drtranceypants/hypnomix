/* HypnoMix Studio — DJ Mode Photorealistic Hardware Console & Mixer (window.HX.djHardware)
 * Clean-room Dual-Deck Hardware Console, Tactile Jog Wheels, Hot-Cue Pads,
 * Boutique Channel EQ/Filter Knobs, Crossfader, and P31 CRT + Segmented LED Metering.
 * Strict CSP-safe DOM construction (createElement / createElementNS + addEventListener only).
 */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const COLLAPSED_LS_KEY = 'hx.djHwDecksCollapsed';
  const P31_BG = '#050d08';
  const P31_GRID = '#1a5c32';
  const P31_CORE = '#4dff88';
  const P31_HOT = '#a8ffc4';

  const clamp = (v, a, b) => (!Number.isFinite(v) ? a : v < a ? a : v > b ? b : v);
  const round2 = (v) => Math.round(v * 100) / 100;

  function sessionTempo() {
    const t = HX.S && HX.S.session && Number(HX.S.session.tempo);
    return Number.isFinite(t) && t >= 40 && t <= 240 ? t : 128;
  }

  function readCollapsedPref() {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        const v = localStorage.getItem(COLLAPSED_LS_KEY);
        if (v === '0' || v === 'false') return false;
        if (v === '1' || v === 'true') return true;
      }
    } catch (_) {}
    // Hidden by default so DJ effects knobs take the full screen (toggleable via DJ Decks button)
    return true;
  }

  function writeCollapsedPref(val) {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        localStorage.setItem(COLLAPSED_LS_KEY, val ? '1' : '0');
      }
    } catch (_) {}
  }

  function makeDefaultDeck(bpm) {
    return {
      playing: false,
      bpm: clamp(Number.isFinite(bpm) ? bpm : 128, 40, 240),
      pitchPct: 0,
      angleDeg: 0,
      cuePos: 0,
      hotCues: [null, null, null, null],
      eqLow: 0.5,
      eqMid: 0.5,
      eqHigh: 0.5,
      filter: 0.5,
    };
  }

  const state = {
    A: makeDefaultDeck(sessionTempo()),
    B: makeDefaultDeck(sessionTempo()),
    crossfader: 0,
    collapsed: readCollapsedPref(),
  };

  /* Internal live positions (beats) & transient visual states per deck */
  const runtime = {
    A: { pos: 0, velDegPerSec: 0, scratching: false, syncFlash: false, cueFlash: false, hcFlash: [0, 0, 0, 0], beatPulse: 0 },
    B: { pos: 0, velDegPerSec: 0, scratching: false, syncFlash: false, cueFlash: false, hcFlash: [0, 0, 0, 0], beatPulse: 0 },
    meterL: { A: 0, M: 0, B: 0 },
    meterR: { A: 0, M: 0, B: 0 },
    phase: 0,
  };

  let activeView = null;
  let rafHandle = null;
  let lastFrameMs = 0;
  let bridgingTransport = false;
  let unsubTransport = null;
  let unsubWake = [];
  let globalListenersBound = false;
  const activeDrags = new Set();

  function validDeckId(id) {
    const k = String(id || '').toUpperCase();
    return k === 'A' || k === 'B' ? k : null;
  }

  function effectiveBpm(deck) {
    return clamp(deck.bpm * (1 + (deck.pitchPct || 0) / 100), 30, 280);
  }

  function cloneDeck(d) {
    return {
      playing: !!d.playing,
      bpm: d.bpm,
      pitchPct: d.pitchPct,
      angleDeg: d.angleDeg,
      cuePos: d.cuePos,
      hotCues: d.hotCues.slice(0, 4),
      eqLow: d.eqLow,
      eqMid: d.eqMid,
      eqHigh: d.eqHigh,
      filter: d.filter,
    };
  }

  function getState() {
    return {
      A: cloneDeck(state.A),
      B: cloneDeck(state.B),
      crossfader: state.crossfader,
      collapsed: !!state.collapsed,
    };
  }

  function applyDeckPatch(deckId, patch) {
    if (!patch || typeof patch !== 'object') return;
    const d = state[deckId];
    const rt = runtime[deckId];
    if ('playing' in patch) d.playing = !!patch.playing;
    if (typeof patch.bpm === 'number' && Number.isFinite(patch.bpm)) d.bpm = round2(clamp(patch.bpm, 40, 240));
    if (typeof patch.pitchPct === 'number' && Number.isFinite(patch.pitchPct)) d.pitchPct = round2(clamp(patch.pitchPct, -16, 16));
    if (typeof patch.angleDeg === 'number' && Number.isFinite(patch.angleDeg)) d.angleDeg = patch.angleDeg;
    if (typeof patch.cuePos === 'number' && Number.isFinite(patch.cuePos)) {
      d.cuePos = Math.max(0, round2(patch.cuePos));
      rt.pos = d.cuePos;
    }
    if (Array.isArray(patch.hotCues)) {
      for (let i = 0; i < 4; i++) {
        const v = patch.hotCues[i];
        d.hotCues[i] = (typeof v === 'number' && Number.isFinite(v)) ? Math.max(0, round2(v)) : null;
      }
    }
    ['eqLow', 'eqMid', 'eqHigh', 'filter'].forEach((k) => {
      if (typeof patch[k] === 'number' && Number.isFinite(patch[k])) {
        d[k] = round2(clamp(patch[k], 0, 1));
      }
    });
  }

  function setState(patch) {
    if (!patch || typeof patch !== 'object') return getState();
    if (patch.A) applyDeckPatch('A', patch.A);
    if (patch.B) applyDeckPatch('B', patch.B);
    if (patch.deckA) applyDeckPatch('A', patch.deckA);
    if (patch.deckB) applyDeckPatch('B', patch.deckB);
    if (patch.decks) {
      if (patch.decks.A) applyDeckPatch('A', patch.decks.A);
      if (patch.decks.B) applyDeckPatch('B', patch.decks.B);
    }
    if (typeof patch.crossfader === 'number' && Number.isFinite(patch.crossfader)) {
      state.crossfader = round2(clamp(patch.crossfader, -1, 1));
    }
    if (typeof patch.collapsed === 'boolean') {
      state.collapsed = patch.collapsed;
      writeCollapsedPref(state.collapsed);
    }
    syncUI();
    ensureRafIfNeeded();
    return getState();
  }

  /* ── Safe CSP-compliant DOM Builders ── */
  function el(sel, attrs, ...kids) {
    const m = String(sel || 'div').match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const tag = (m && m[1]) || 'div';
    const node = (HX.h && typeof document.createElement !== 'function')
      ? HX.h(sel, null)
      : document.createElement(tag);
    if (m && m[2]) {
      m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => {
        if (t === '.') node.classList.add(n);
        else node.id = n;
      });
    }
    if (attrs && typeof attrs === 'object') {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false || k === 'html') continue;
        if (k === 'class') {
          String(v).split(/\s+/).filter(Boolean).forEach((c) => node.classList.add(c));
        } else if (k === 'style' && typeof v === 'object') {
          for (const sk in v) {
            if (v[sk] == null) continue;
            if (sk.startsWith('--') && node.style && typeof node.style.setProperty === 'function') {
              node.style.setProperty(sk, String(v[sk]));
            } else if (node.style) {
              node.style[sk] = String(v[sk]);
            }
          }
        } else if (k.startsWith('on') && typeof v === 'function') {
          if (typeof node.addEventListener === 'function') node.addEventListener(k.slice(2), v);
        } else if (k === 'text') {
          node.textContent = String(v);
        } else if (typeof node.setAttribute === 'function') {
          node.setAttribute(k, v === true ? '' : String(v));
        }
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false) {
        const child = (typeof k === 'object' && k.nodeType) ? k : document.createTextNode(String(k));
        if (typeof node.append === 'function') node.append(child);
        else if (typeof node.appendChild === 'function') node.appendChild(child);
      }
    }
    return node;
  }

  function svgEl(tag, attrs, ...kids) {
    const node = (typeof document.createElementNS === 'function')
      ? document.createElementNS(SVG_NS, tag)
      : document.createElement(tag);
    if (attrs && typeof attrs === 'object') {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (typeof node.setAttribute === 'function') node.setAttribute(k, String(v));
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false && typeof node.appendChild === 'function') {
        node.appendChild(k);
      }
    }
    return node;
  }

  function polar(cx, cy, r, deg) {
    const rad = ((deg - 90) * Math.PI) / 180;
    return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
  }

  function arcPath(cx, cy, r, a0, a1) {
    if (Math.abs(a1 - a0) < 0.5) return '';
    const s = a0 < a1 ? a0 : a1;
    const e = a0 < a1 ? a1 : a0;
    const large = e - s > 180 ? 1 : 0;
    const p0 = polar(cx, cy, r, s);
    const p1 = polar(cx, cy, r, e);
    return `M ${p0[0].toFixed(2)} ${p0[1].toFixed(2)} A ${r} ${r} 0 ${large} 1 ${p1[0].toFixed(2)} ${p1[1].toFixed(2)}`;
  }

  /* ── Deck & Mixer Operations ── */
  function bridgeTransport(playing) {
    if (bridgingTransport) return;
    bridgingTransport = true;
    try {
      if (HX.transport) {
        if (playing && typeof HX.transport.play === 'function') HX.transport.play();
        else if (!playing && typeof HX.transport.stop === 'function') HX.transport.stop();
        else if (typeof HX.transport.toggle === 'function') HX.transport.toggle();
      } else if (playing && typeof HX.play === 'function') {
        HX.play();
      } else if (!playing && typeof HX.stop === 'function') {
        HX.stop();
      }
    } catch (_) {
    } finally {
      bridgingTransport = false;
    }
  }

  function togglePlay(deckId) {
    const id = validDeckId(deckId);
    if (!id) return false;
    const d = state[id];
    d.playing = !d.playing;
    if (id === 'A') bridgeTransport(d.playing);
    if (typeof HX.emit === 'function') HX.emit('dj-deck-play', { deck: id, playing: d.playing });
    syncUI();
    ensureRafIfNeeded();
    return d.playing;
  }

  function triggerCue(deckId) {
    const id = validDeckId(deckId);
    if (!id) return 0;
    const d = state[id];
    const rt = runtime[id];
    if (d.playing) {
      d.playing = false;
      rt.pos = d.cuePos;
      if (id === 'A') bridgeTransport(false);
    } else {
      d.cuePos = round2(Math.max(0, rt.pos));
      rt.cueFlash = true;
      setTimeout(() => { rt.cueFlash = false; syncDeckDom(id); }, 220);
    }
    if (typeof HX.emit === 'function') HX.emit('dj-cue', { deck: id, cuePos: d.cuePos, playing: d.playing });
    syncUI();
    return d.cuePos;
  }

  function syncDeck(deckId) {
    const id = validDeckId(deckId);
    if (!id) return null;
    const otherId = id === 'A' ? 'B' : 'A';
    const d = state[id];
    const o = state[otherId];
    const targetBpm = effectiveBpm(o);
    const neededPitch = ((targetBpm / d.bpm) - 1) * 100;
    if (Math.abs(neededPitch) <= 16) {
      d.pitchPct = round2(neededPitch);
    } else {
      d.bpm = round2(clamp(targetBpm, 40, 240));
      d.pitchPct = 0;
    }
    d.angleDeg = o.angleDeg;
    runtime[id].syncFlash = true;
    setTimeout(() => { runtime[id].syncFlash = false; syncDeckDom(id); }, 360);
    if (typeof HX.emit === 'function') HX.emit('dj-sync', { deck: id, bpm: effectiveBpm(d), pitchPct: d.pitchPct });
    syncUI();
    return effectiveBpm(d);
  }

  function triggerHotCue(deckId, idx, opts) {
    const id = validDeckId(deckId);
    const slot = Number(idx);
    if (!id || !Number.isInteger(slot) || slot < 0 || slot > 3) return null;
    const d = state[id];
    const rt = runtime[id];
    const clear = !!(opts && opts.clear);
    let action;
    if (clear) {
      d.hotCues[slot] = null;
      action = 'clear';
    } else if (d.hotCues[slot] == null) {
      d.hotCues[slot] = round2(Math.max(0, rt.pos));
      action = 'set';
    } else {
      rt.pos = d.hotCues[slot];
      d.angleDeg = round2((rt.pos * 180) % 360);
      action = 'trigger';
    }
    rt.hcFlash[slot] = Date.now() + 260;
    if (typeof HX.emit === 'function') {
      HX.emit('dj-hotcue', { deck: id, index: slot, action, pos: d.hotCues[slot] });
    }
    syncUI();
    return d.hotCues[slot];
  }

  function nudgeJog(deckId, deltaDeg) {
    const id = validDeckId(deckId);
    const delta = Number(deltaDeg);
    if (!id || !Number.isFinite(delta)) return 0;
    const d = state[id];
    const rt = runtime[id];
    d.angleDeg = round2(d.angleDeg + delta);
    rt.pos = Math.max(0, rt.pos + delta / 180);
    syncDeckDom(id);
    if (typeof HX.emit === 'function') HX.emit('dj-jog', { deck: id, angleDeg: d.angleDeg, deltaDeg: delta });
    return d.angleDeg;
  }

  function setCrossfader(val) {
    const num = Number(val);
    if (!Number.isFinite(num)) return state.crossfader;
    const clamped = round2(clamp(num, -1, 1));
    state.crossfader = clamped;
    syncCrossfaderDom();
    if (typeof HX.emit === 'function') HX.emit('dj-crossfader', clamped);
    return clamped;
  }

  function setEqParam(deckId, key, val) {
    const id = validDeckId(deckId);
    if (!id || !['eqLow', 'eqMid', 'eqHigh', 'filter'].includes(key)) return 0.5;
    const num = Number(val);
    if (!Number.isFinite(num)) return state[id][key];
    const clamped = round2(clamp(num, 0, 1));
    state[id][key] = clamped;
    syncKnobDom(id, key);
    if (typeof HX.emit === 'function') HX.emit('dj-hw-eq', { deck: id, param: key, value: clamped });
    return clamped;
  }

  function adjustPitch(deckId, deltaPct) {
    const id = validDeckId(deckId);
    if (!id) return 0;
    const d = state[id];
    d.pitchPct = deltaPct === null ? 0 : round2(clamp(d.pitchPct + deltaPct, -16, 16));
    syncUI();
    if (typeof HX.emit === 'function') HX.emit('dj-pitch', { deck: id, pitchPct: d.pitchPct, bpm: effectiveBpm(d) });
    return d.pitchPct;
  }

  function setCollapsed(next) {
    state.collapsed = !!next;
    writeCollapsedPref(state.collapsed);
    syncCollapseDom();
    if (typeof HX.emit === 'function') {
      try { HX.emit('dj-decks-toggle', { visible: !state.collapsed, collapsed: state.collapsed }); } catch (_) {}
    }
    return state.collapsed;
  }

  function toggleDecks() {
    return setCollapsed(!state.collapsed);
  }

  /* ── Formatters ── */
  function fmtEqVal(key, v) {
    const norm = clamp(v, 0, 1);
    if (key === 'filter') {
      const bi = (norm - 0.5) * 2;
      if (Math.abs(bi) < 0.02) return 'Flat';
      return (bi < 0 ? 'LP ' : 'HP ') + Math.round(Math.abs(bi) * 100) + '%';
    }
    const db = (norm - 0.5) * 24;
    if (Math.abs(db) < 0.2) return '0.0 dB';
    return (db > 0 ? '+' : '') + db.toFixed(1) + ' dB';
  }

  function fmtCrossfader(v) {
    if (Math.abs(v) < 0.03) return 'Center';
    const pct = Math.round(Math.abs(v) * 100);
    return (v < 0 ? 'A ' : 'B ') + pct + '%';
  }

  function fmtPitch(p) {
    const sign = p > 0.005 ? '+' : '';
    return sign + p.toFixed(1) + '%';
  }

  /* ── DOM Sync Helpers ── */
  function syncCollapseDom() {
    if (!activeView) return;
    const { panel, grid, collapseBtn, viewDjEl } = activeView;
    const c = !!state.collapsed;
    if (panel) {
      panel.hidden = c;
      if (panel.classList) panel.classList.toggle('is-collapsed', c);
    }
    if (grid) grid.hidden = c;
    if (collapseBtn) {
      collapseBtn.textContent = c ? 'Show Decks' : 'Hide Decks';
      if (typeof collapseBtn.setAttribute === 'function') {
        collapseBtn.setAttribute('aria-expanded', String(!c));
      }
    }
    const barBtn = viewDjEl && viewDjEl.querySelector ? viewDjEl.querySelector('#djDecksToggle') : null;
    if (barBtn) {
      if (barBtn.classList) barBtn.classList.toggle('active', !c);
      if (typeof barBtn.setAttribute === 'function') {
        barBtn.setAttribute('aria-pressed', String(!c));
        barBtn.setAttribute('aria-expanded', String(!c));
      }
    }
  }

  function syncDeckDom(id) {
    if (!activeView || !activeView.decks[id]) return;
    const ui = activeView.decks[id];
    const d = state[id];
    const rt = runtime[id];
    const effBpm = effectiveBpm(d);
    const playingVisual = d.playing || (id === 'A' && !!(HX.S && HX.S.session && HX.S.session.playing));

    if (ui.root && ui.root.classList) ui.root.classList.toggle('is-playing', playingVisual);
    if (ui.bpmEl) ui.bpmEl.textContent = effBpm.toFixed(1) + ' BPM';
    if (ui.pitchEl) ui.pitchEl.textContent = fmtPitch(d.pitchPct);
    if (ui.platter && ui.platter.style && typeof ui.platter.style.setProperty === 'function') {
      ui.platter.style.setProperty('--jog-angle', d.angleDeg.toFixed(2) + 'deg');
    }
    if (ui.platterStateEl) ui.platterStateEl.textContent = playingVisual ? 'PLAY' : 'CUE';
    if (ui.arcPath && typeof ui.arcPath.setAttribute === 'function') {
      const mod = ((d.angleDeg % 360) + 360) % 360;
      const span = playingVisual ? Math.max(24, mod) : mod;
      ui.arcPath.setAttribute('d', span > 1 ? arcPath(80, 80, 72, 0, span) : '');
    }
    if (ui.beatRing && ui.beatRing.style) {
      ui.beatRing.style.opacity = playingVisual ? (0.35 + 0.55 * rt.beatPulse).toFixed(2) : '0.18';
    }
    if (ui.playBtn && ui.playBtn.classList) {
      ui.playBtn.classList.toggle('active', d.playing);
      if (typeof ui.playBtn.setAttribute === 'function') ui.playBtn.setAttribute('aria-pressed', String(!!d.playing));
    }
    if (ui.cueBtn && ui.cueBtn.classList) {
      ui.cueBtn.classList.toggle('armed', d.cuePos > 0);
      ui.cueBtn.classList.toggle('triggered', !!rt.cueFlash);
    }
    if (ui.syncBtn && ui.syncBtn.classList) {
      ui.syncBtn.classList.toggle('active', Math.abs(effectiveBpm(d) - effectiveBpm(state[id === 'A' ? 'B' : 'A'])) < 0.05 && (d.pitchPct !== 0 || rt.syncFlash));
      ui.syncBtn.classList.toggle('triggered', !!rt.syncFlash);
    }

    const now = Date.now();
    for (let i = 0; i < 4; i++) {
      const pad = ui.hcPads[i];
      if (!pad) continue;
      const armed = d.hotCues[i] != null;
      const trig = rt.hcFlash[i] > now;
      if (pad.classList) {
        pad.classList.toggle('armed', armed);
        pad.classList.toggle('triggered', trig);
      }
      if (typeof pad.setAttribute === 'function') {
        pad.setAttribute('aria-pressed', String(armed));
        pad.setAttribute('title', armed
          ? `Hot Cue ${i + 1} at ${d.hotCues[i].toFixed(1)}b · Click to jump · Shift+click to clear`
          : `Hot Cue ${i + 1} empty · Click to set`);
      }
      if (ui.hcSub[i]) {
        ui.hcSub[i].textContent = armed ? `${d.hotCues[i].toFixed(1)}b` : 'Empty';
      }
    }
  }

  function syncKnobDom(id, key) {
    if (!activeView || !activeView.knobs[id] || !activeView.knobs[id][key]) return;
    const kUi = activeView.knobs[id][key];
    const v = state[id][key];
    if (kUi.dial && kUi.dial.style && typeof kUi.dial.style.setProperty === 'function') {
      kUi.dial.style.setProperty('--v', v.toFixed(3));
    }
    if (kUi.dial && typeof kUi.dial.setAttribute === 'function') {
      kUi.dial.setAttribute('aria-valuenow', String(v));
      kUi.dial.setAttribute('aria-valuetext', fmtEqVal(key, v));
    }
    if (kUi.dial && kUi.dial.classList) {
      kUi.dial.classList.toggle('active', Math.abs(v - 0.5) >= 0.02);
    }
    if (kUi.valEl) kUi.valEl.textContent = fmtEqVal(key, v);
  }

  function syncCrossfaderDom() {
    if (!activeView || !activeView.xfader) return;
    const { track, cap, valEl } = activeView.xfader;
    const v = state.crossfader;
    const pct = ((v + 1) / 2) * 100;
    if (track && track.style && typeof track.style.setProperty === 'function') {
      track.style.setProperty('--xfade', pct.toFixed(2) + '%');
    }
    if (cap && cap.style) {
      cap.style.left = pct.toFixed(2) + '%';
    }
    if (track && typeof track.setAttribute === 'function') {
      track.setAttribute('aria-valuenow', String(v));
      track.setAttribute('aria-valuetext', fmtCrossfader(v));
    }
    if (valEl) valEl.textContent = fmtCrossfader(v);
  }

  function syncHeaderReadout() {
    if (!activeView) return;
    const { hdrBpm, pilot } = activeView;
    const aBpm = effectiveBpm(state.A).toFixed(1);
    const bBpm = effectiveBpm(state.B).toFixed(1);
    if (hdrBpm) hdrBpm.textContent = `A ${aBpm} · B ${bBpm} BPM`;
    const anyOn = state.A.playing || state.B.playing || !!(HX.S && HX.S.session && HX.S.session.playing);
    if (pilot && pilot.classList) pilot.classList.toggle('lit', anyOn);
  }

  function syncUI() {
    if (!activeView) return;
    syncCollapseDom();
    syncHeaderReadout();
    syncDeckDom('A');
    syncDeckDom('B');
    ['eqLow', 'eqMid', 'eqHigh', 'filter'].forEach((k) => {
      syncKnobDom('A', k);
      syncKnobDom('B', k);
    });
    syncCrossfaderDom();
    if (activeView.meters && activeView.meters.crtCanvas && rafHandle == null) {
      const anyPlaying = state.A.playing || state.B.playing || !!(HX.S && HX.S.session && HX.S.session.playing);
      drawBuiltInCrt(
        activeView.meters.crtCanvas,
        (runtime.meterL.A + runtime.meterR.A) * 0.5,
        (runtime.meterL.B + runtime.meterR.B) * 0.5,
        (runtime.meterL.M + runtime.meterR.M) * 0.5,
        runtime.phase,
        anyPlaying
      );
    }
  }

  /* ── Built-in P31 CRT & Segmented LED Meter Bridge ── */
  function drawBuiltInCrt(cv, lA, lB, lM, phase, playing) {
    if (!cv || typeof cv.getContext !== 'function') return;
    const ctx = cv.getContext('2d');
    if (!ctx) return;
    const w = Math.max(80, Number(cv.width) || 140);
    const h = Math.max(40, Number(cv.height) || 68);

    ctx.fillStyle = P31_BG;
    ctx.fillRect(0, 0, w, h);

    ctx.strokeStyle = P31_GRID;
    ctx.lineWidth = 1;
    ctx.globalAlpha = 0.45;
    for (let gx = 1; gx < 4; gx++) {
      const x = Math.round((w * gx) / 4) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
    }
    const midY = Math.round(h / 2) + 0.5;
    ctx.beginPath(); ctx.moveTo(0, midY); ctx.lineTo(w, midY); ctx.stroke();

    ctx.globalAlpha = 1;
    ctx.strokeStyle = lM > 0.88 ? '#ffaa44' : P31_CORE;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    const amp = playing ? clamp(0.12 + lM * 0.72, 0.08, 0.84) * (h * 0.42) : 1.5;
    const steps = 40;
    for (let i = 0; i <= steps; i++) {
      const u = i / steps;
      const x = u * w;
      const wA = Math.sin(u * Math.PI * 4 + phase * 3.1) * (0.5 + lA * 0.5);
      const wB = Math.sin(u * Math.PI * 6 - phase * 2.4) * (0.5 + lB * 0.5);
      const env = Math.sin(u * Math.PI);
      const y = h * 0.5 + (wA * 0.55 + wB * 0.45) * amp * env;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();

    ctx.fillStyle = P31_HOT;
    ctx.globalAlpha = 0.65;
    if (typeof ctx.fillText === 'function') {
      ctx.font = '8px monospace';
      ctx.fillText(playing ? 'P31 MIX SCOPE' : 'STANDBY', 5, 10);
    }
    ctx.globalAlpha = 1;
  }

  function updateLedLadder(ladder, lvlL, lvlR) {
    if (!ladder) return;
    const n = ladder.left.length;
    for (let i = 0; i < n; i++) {
      const thresh = (i + 0.6) / n;
      if (ladder.left[i].classList) ladder.left[i].classList.toggle('on', lvlL >= thresh);
      if (ladder.right[i].classList) ladder.right[i].classList.toggle('on', lvlR >= thresh);
    }
  }

  function deckSignalLevel(id, dt, phase) {
    const d = state[id];
    const playing = d.playing || (id === 'A' && !!(HX.S && HX.S.session && HX.S.session.playing));
    const xf = state.crossfader;
    const xfGain = id === 'A' ? clamp(1 - Math.max(0, xf), 0.1, 1) : clamp(1 - Math.max(0, -xf), 0.1, 1);
    const eqBoost = clamp((d.eqLow + d.eqMid + d.eqHigh) / 1.5, 0.35, 1.2);
    let targetL = 0;
    let targetR = 0;
    if (playing) {
      const beatHz = effectiveBpm(d) / 60;
      const pulse = 0.55 + 0.35 * Math.pow(Math.abs(Math.sin(phase * beatHz * Math.PI * 0.5)), 2);
      targetL = clamp(pulse * xfGain * eqBoost * 0.78, 0.08, 0.96);
      targetR = clamp((pulse * 0.94 + 0.05 * Math.cos(phase * 3.7)) * xfGain * eqBoost * 0.78, 0.08, 0.96);
    }
    const atk = 1 - Math.exp(-dt / 0.03);
    const rel = 1 - Math.exp(-dt / 0.18);
    const curL = runtime.meterL[id];
    const curR = runtime.meterR[id];
    runtime.meterL[id] = targetL > curL ? curL + (targetL - curL) * atk : curL + (targetL - curL) * rel;
    runtime.meterR[id] = targetR > curR ? curR + (targetR - curR) * atk : curR + (targetR - curR) * rel;
    return [runtime.meterL[id], runtime.meterR[id]];
  }

  /* ── Shared Animation Loop ──
     Runs only while the console can be seen and something on it moves. It stops at once when the window is hidden,
     the Start screen (#noEngine) is up, or another view than DJ is showing (a deck left playing used to spin its
     platter sixty times a second behind the Arrangement); coming back to DJ, showing the window or leaving the Start
     screen starts it again where the decks are. */
  function djSuspended() {
    if (typeof document !== 'undefined' && document.hidden) return true;
    if (HX.mode === 'noengine') return true;
    const ui = HX.S && HX.S.ui;
    return !!(ui && typeof ui.view === 'string' && ui.view !== 'dj');
  }

  function stepFrame(nowMs) {
    rafHandle = null;
    if (!activeView) return;
    if (djSuspended()) { lastFrameMs = 0; return; }
    const tNow = Number.isFinite(nowMs) ? nowMs : Date.now();
    const dt = lastFrameMs ? clamp((tNow - lastFrameMs) / 1000, 0.001, 0.08) : 1 / 60;
    lastFrameMs = tNow;
    runtime.phase += dt;

    let anyActive = false;
    ['A', 'B'].forEach((id) => {
      const d = state[id];
      const rt = runtime[id];
      const playing = d.playing || (id === 'A' && !!(HX.S && HX.S.session && HX.S.session.playing));
      if (playing && !rt.scratching) {
        const bps = effectiveBpm(d) / 60;
        const degPerSec = (bps / 2) * 360; // 2 beats per full platter revolution (33.3 RPM feel)
        d.angleDeg = round2(d.angleDeg + degPerSec * dt);
        rt.pos = Math.max(0, rt.pos + bps * dt);
        rt.beatPulse = Math.pow(Math.max(0, Math.cos(rt.pos * Math.PI * 2)), 4);
        anyActive = true;
      } else if (!rt.scratching && Math.abs(rt.velDegPerSec) > 0.5) {
        d.angleDeg = round2(d.angleDeg + rt.velDegPerSec * dt);
        rt.pos = Math.max(0, rt.pos + (rt.velDegPerSec * dt) / 180);
        rt.velDegPerSec *= Math.exp(-dt * 8.5);
        anyActive = true;
      } else {
        rt.velDegPerSec = 0;
        rt.beatPulse *= Math.exp(-dt * 10);
      }
      if (rt.hcFlash.some((ts) => ts > Date.now())) anyActive = true;
      syncDeckDom(id);
    });

    const [aL, aR] = deckSignalLevel('A', dt, runtime.phase);
    const [bL, bR] = deckSignalLevel('B', dt, runtime.phase);
    const xf = state.crossfader;
    const wA = clamp(1 - Math.max(0, xf), 0, 1);
    const wB = clamp(1 - Math.max(0, -xf), 0, 1);
    const mL = clamp(aL * wA + bL * wB, 0, 1);
    const mR = clamp(aR * wA + bR * wB, 0, 1);
    runtime.meterL.M = mL;
    runtime.meterR.M = mR;

    if (activeView.meters) {
      updateLedLadder(activeView.meters.A, aL, aR);
      updateLedLadder(activeView.meters.M, mL, mR);
      updateLedLadder(activeView.meters.B, bL, bR);
      if (activeView.meters.crtCanvas) {
        const anyPlaying = state.A.playing || state.B.playing || !!(HX.S && HX.S.session && HX.S.session.playing);
        drawBuiltInCrt(activeView.meters.crtCanvas, (aL + aR) * 0.5, (bL + bR) * 0.5, (mL + mR) * 0.5, runtime.phase, anyPlaying);
      }
    }

    if (mL > 0.01 || mR > 0.01) anyActive = true;
    if (anyActive && typeof requestAnimationFrame === 'function') {
      rafHandle = requestAnimationFrame(stepFrame);
    } else {
      lastFrameMs = 0;
    }
  }

  function ensureRafIfNeeded() {
    if (rafHandle != null || !activeView || typeof requestAnimationFrame !== 'function') return;
    if (djSuspended()) return;
    const need = state.A.playing || state.B.playing ||
      !!(HX.S && HX.S.session && HX.S.session.playing) ||
      Math.abs(runtime.A.velDegPerSec) > 0.5 ||
      Math.abs(runtime.B.velDegPerSec) > 0.5;
    if (need) rafHandle = requestAnimationFrame(stepFrame);
  }

  /* ── Build Console Components ── */
  function buildLedLadder(label, key) {
    const leftSegs = [];
    const rightSegs = [];
    const segCount = 10;
    const makeCol = (arr) => {
      const col = el('div.dj-hw-vu-col');
      for (let i = segCount - 1; i >= 0; i--) {
        const zone = i >= 8 ? 'peak' : i >= 6 ? 'warm' : 'safe';
        const seg = el(`span.dj-hw-vu-seg.${zone}`);
        arr[i] = seg;
        col.append(seg);
      }
      return col;
    };
    const lCol = makeCol(leftSegs);
    const rCol = makeCol(rightSegs);
    const root = el('div.dj-hw-vu', { 'data-vu': key, 'aria-label': `${label} Stereo Level` },
      el('div.dj-hw-vu-bars', null, lCol, rCol),
      el('span.dj-hw-vu-lbl', { text: label }));
    return { root, left: leftSegs, right: rightSegs };
  }

  function buildKnob(deckId, key, label) {
    const cap = el('div.dj-hw-knob-cap');
    const dial = el('div.dj-hw-knob', {
      role: 'slider',
      tabindex: '0',
      'data-deck': deckId,
      'data-hw-param': key,
      'aria-label': `Deck ${deckId} ${label}`,
      'aria-valuemin': '0',
      'aria-valuemax': '1',
      'aria-valuenow': String(state[deckId][key]),
      title: `${label} · drag vertically (Shift = fine) · double-click to center`,
    }, el('div.dj-hw-knob-bezel'), cap);

    const valEl = el('span.dj-hw-knob-val', { text: fmtEqVal(key, state[deckId][key]) });
    const wrap = el('div.dj-hw-knob-wrap', null,
      el('span.dj-hw-knob-lbl', { text: label }),
      dial,
      valEl);

    dial.addEventListener('pointerdown', (e) => {
      if (e.button != null && e.button !== 0) return;
      e.preventDefault();
      if (typeof dial.focus === 'function') dial.focus();
      if (e.altKey) {
        setEqParam(deckId, key, 0.5);
        return;
      }
      let lastY = e.clientY || 0;
      let val = state[deckId][key];
      if (typeof dial.setPointerCapture === 'function' && e.pointerId != null) {
        try { dial.setPointerCapture(e.pointerId); } catch (_) {}
      }
      if (dial.classList) dial.classList.add('dragging');
      const onMove = (ev) => {
        const cy = ev.clientY || 0;
        const dy = lastY - cy;
        lastY = cy;
        const sens = ev.shiftKey ? 360 : 120;
        val = clamp(val + dy / sens, 0, 1);
        setEqParam(deckId, key, val);
      };
      const onUp = () => {
        if (dial.classList) dial.classList.remove('dragging');
        activeDrags.delete(cleanup);
        if (typeof window !== 'undefined' && window.removeEventListener) {
          window.removeEventListener('pointermove', onMove);
          window.removeEventListener('pointerup', onUp);
          window.removeEventListener('pointercancel', onUp);
        }
      };
      const cleanup = onUp;
      activeDrags.add(cleanup);
      if (typeof window !== 'undefined' && window.addEventListener) {
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
        window.addEventListener('pointercancel', onUp);
      }
    });

    dial.addEventListener('dblclick', (e) => {
      e.preventDefault();
      e.stopPropagation();
      setEqParam(deckId, key, 0.5);
    });

    dial.addEventListener('keydown', (e) => {
      const step = e.shiftKey ? 0.01 : 0.05;
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); setEqParam(deckId, key, state[deckId][key] + step); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); setEqParam(deckId, key, state[deckId][key] - step); }
      else if (e.key === 'Backspace' || e.key === 'Delete') { e.preventDefault(); setEqParam(deckId, key, 0.5); }
    });

    return { wrap, dial, valEl };
  }

  function buildDeck(id) {
    const isA = id === 'A';
    const badge = el('span.dj-hw-deck-badge', { text: `DECK ${id}` });
    const bpmEl = el('span.dj-hw-bpm', { text: effectiveBpm(state[id]).toFixed(1) + ' BPM' });
    const pitchEl = el('span.dj-hw-pitch-val', { text: fmtPitch(state[id].pitchPct) });
    const pitchMinus = el('button.dj-hw-pitch-btn', { type: 'button', 'aria-label': `Deck ${id} pitch down`, text: '-' });
    const pitchReset = el('button.dj-hw-pitch-btn', { type: 'button', 'aria-label': `Deck ${id} pitch reset`, text: '0' });
    const pitchPlus = el('button.dj-hw-pitch-btn', { type: 'button', 'aria-label': `Deck ${id} pitch up`, text: '+' });

    pitchMinus.addEventListener('click', (e) => adjustPitch(id, e.shiftKey ? -0.1 : -0.5));
    pitchReset.addEventListener('click', () => adjustPitch(id, null));
    pitchPlus.addEventListener('click', (e) => adjustPitch(id, e.shiftKey ? 0.1 : 0.5));

    const header = el('div.dj-hw-deck-head', null,
      badge,
      el('div.dj-hw-deck-readout', null, bpmEl, pitchEl),
      el('div.dj-hw-pitch-btns', { role: 'group', 'aria-label': `Deck ${id} pitch nudge` }, pitchMinus, pitchReset, pitchPlus));

    /* Machined Jog Wheel + SVG Live Platter Ring */
    const beatRing = svgEl('circle', { class: 'dj-jog-beat', cx: '80', cy: '80', r: '72' });
    const trackRing = svgEl('circle', { class: 'dj-jog-track', cx: '80', cy: '80', r: '72' });
    const arcEl = svgEl('path', { class: 'dj-jog-arc', d: '' });
    const ringSvg = svgEl('svg', { class: 'dj-jog-ring-svg', viewBox: '0 0 160 160', 'aria-hidden': 'true' },
      trackRing, beatRing, arcEl);

    const platterStateEl = el('span.dj-jog-state', { text: 'CUE' });
    const spindle = el('div.dj-jog-spindle', null,
      el('span.dj-jog-deck-lbl', { text: id }),
      platterStateEl);
    const platter = el('div.dj-jog-platter', { 'aria-hidden': 'true' });
    const jogWrap = el('div.dj-jog-wrap', {
      role: 'slider',
      tabindex: '0',
      'data-jog': id,
      'aria-label': `Deck ${id} Jog Wheel`,
      title: 'Drag circularly to scratch / nudge platter',
    }, ringSvg, platter, spindle);

    jogWrap.addEventListener('pointerdown', (e) => {
      if (e.button != null && e.button !== 0) return;
      e.preventDefault();
      const rt = runtime[id];
      rt.scratching = true;
      rt.velDegPerSec = 0;
      if (jogWrap.classList) jogWrap.classList.add('scratching');
      const rect = typeof jogWrap.getBoundingClientRect === 'function'
        ? jogWrap.getBoundingClientRect()
        : { left: 0, top: 0, width: 120, height: 120 };
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      let lastAngle = Math.atan2((e.clientY || cy) - cy, (e.clientX || cx + 30) - cx) * (180 / Math.PI);
      let lastTime = Date.now();
      if (typeof jogWrap.setPointerCapture === 'function' && e.pointerId != null) {
        try { jogWrap.setPointerCapture(e.pointerId); } catch (_) {}
      }
      const onMove = (ev) => {
        const ang = Math.atan2((ev.clientY || cy) - cy, (ev.clientX || cx) - cx) * (180 / Math.PI);
        let delta = ang - lastAngle;
        if (delta > 180) delta -= 360;
        if (delta < -180) delta += 360;
        lastAngle = ang;
        const now = Date.now();
        const dtSec = Math.max(0.008, (now - lastTime) / 1000);
        lastTime = now;
        rt.velDegPerSec = clamp(delta / dtSec, -1440, 1440);
        nudgeJog(id, delta);
      };
      const onUp = () => {
        rt.scratching = false;
        if (jogWrap.classList) jogWrap.classList.remove('scratching');
        activeDrags.delete(onUp);
        ensureRafIfNeeded();
        if (typeof window !== 'undefined' && window.removeEventListener) {
          window.removeEventListener('pointermove', onMove);
          window.removeEventListener('pointerup', onUp);
          window.removeEventListener('pointercancel', onUp);
        }
      };
      activeDrags.add(onUp);
      if (typeof window !== 'undefined' && window.addEventListener) {
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
        window.addEventListener('pointercancel', onUp);
      }
    });

    jogWrap.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowRight') { e.preventDefault(); nudgeJog(id, e.shiftKey ? 5 : 22.5); }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); nudgeJog(id, e.shiftKey ? -5 : -22.5); }
    });

    /* Transport Row: PLAY / CUE / SYNC */
    const playBtn = el('button.dj-hw-pad.dj-hw-play', { type: 'button', 'data-deck-play': id, 'aria-pressed': 'false', text: 'PLAY' });
    const cueBtn = el('button.dj-hw-pad.dj-hw-cue', { type: 'button', 'data-deck-cue': id, text: 'CUE' });
    const syncBtn = el('button.dj-hw-pad.dj-hw-sync', { type: 'button', 'data-deck-sync': id, text: 'SYNC' });

    playBtn.addEventListener('click', () => togglePlay(id));
    cueBtn.addEventListener('click', () => triggerCue(id));
    syncBtn.addEventListener('click', () => syncDeck(id));

    const transportRow = el('div.dj-hw-transport-row', { role: 'group', 'aria-label': `Deck ${id} transport` },
      playBtn, cueBtn, syncBtn);

    /* 4 Backlit Hot-Cue Pads */
    const hcPads = [];
    const hcSub = [];
    for (let i = 0; i < 4; i++) {
      const sub = el('small.dj-hw-hc-pos', { text: 'Empty' });
      const pad = el('button.dj-hw-pad.dj-hw-hotcue', {
        type: 'button',
        'data-deck': id,
        'data-hotcue': String(i),
        'aria-pressed': 'false',
      }, el('span.dj-hw-hc-lbl', { text: `HC ${i + 1}` }), sub);
      pad.addEventListener('click', (e) => {
        triggerHotCue(id, i, { clear: !!(e && e.shiftKey) });
      });
      hcPads.push(pad);
      hcSub.push(sub);
    }
    const hcRow = el('div.dj-hw-hotcues', { role: 'group', 'aria-label': `Deck ${id} hot cues` }, hcPads);

    const root = el(`section.dj-hw-deck.${isA ? 'deck-a' : 'deck-b'}`, {
      'data-deck': id,
      'aria-label': `Deck ${id}`,
    }, header, el('div.dj-hw-platter-stage', null, jogWrap), transportRow, hcRow);

    return {
      ui: {
        root, bpmEl, pitchEl, platter, platterStateEl, arcPath: arcEl, beatRing,
        playBtn, cueBtn, syncBtn, hcPads, hcSub,
      },
    };
  }

  function buildCenterMixer() {
    /* Meter Bridge: Deck A VU | P31 CRT + Master VU | Deck B VU */
    const vuA = buildLedLadder('DECK A', 'A');
    const vuM = buildLedLadder('MASTER', 'M');
    const vuB = buildLedLadder('DECK B', 'B');
    const crtSlot = el('div.dj-hw-crt-slot');

    let crtWidget = null;
    let crtCanvas = null;
    if (HX.crtMeters && typeof HX.crtMeters.mount === 'function') {
      const masterTrack = (HX.S && HX.S.session && HX.S.session.master) || { id: 'master', name: 'Master' };
      try {
        crtWidget = HX.crtMeters.mount(crtSlot, masterTrack, null, { variant: 'compact', mode: 'scope' });
      } catch (_) {
        crtWidget = null;
      }
    }
    if (!crtWidget) {
      crtCanvas = el('canvas.dj-hw-crt-canvas', { width: '140', height: '68', 'aria-label': 'P31 Phosphor Mix Scope' });
      const bezel = el('div.dj-hw-crt-bezel', null, crtCanvas, el('div.dj-hw-crt-glass', { 'aria-hidden': 'true' }));
      crtSlot.append(bezel);
    }

    const meterBridge = el('div.dj-hw-meter-bridge', null, vuA.root, crtSlot, vuM.root, vuB.root);

    /* Dual-Channel Boutique EQ + Filter Knobs */
    const eqKeys = [
      ['eqHigh', 'HI'],
      ['eqMid', 'MID'],
      ['eqLow', 'LO'],
      ['filter', 'FILT'],
    ];
    const knobs = { A: {}, B: {} };
    const stripA = el('div.dj-hw-eq-strip.strip-a', { 'aria-label': 'Deck A EQ & Filter' });
    const stripB = el('div.dj-hw-eq-strip.strip-b', { 'aria-label': 'Deck B EQ & Filter' });
    eqKeys.forEach(([k, lbl]) => {
      const kA = buildKnob('A', k, lbl);
      knobs.A[k] = kA;
      stripA.append(kA.wrap);
      const kB = buildKnob('B', k, lbl);
      knobs.B[k] = kB;
      stripB.append(kB.wrap);
    });
    const eqBank = el('div.dj-hw-eq-bank', null, stripA, stripB);

    /* Hardware Crossfader Rail + Machined Cap */
    const xCap = el('div.dj-xfader-cap', { 'aria-hidden': 'true' });
    const xTicks = el('div.dj-xfader-ticks', { 'aria-hidden': 'true' });
    const xTrack = el('div.dj-xfader-track', {
      role: 'slider',
      tabindex: '0',
      'data-hw-crossfader': '1',
      'aria-label': 'Crossfader',
      'aria-valuemin': '-1',
      'aria-valuemax': '1',
      'aria-valuenow': String(state.crossfader),
      title: 'Drag horizontally (Shift = fine) · Double-click to center',
    }, xTicks, xCap);
    const xVal = el('span.dj-xfader-val', { text: fmtCrossfader(state.crossfader) });
    const xJack = el('span.dj-hw-jack', { 'aria-hidden': 'true', title: 'Cue Phones 3.5mm' });
    const xfaderWrap = el('div.dj-xfader-wrap', null,
      el('div.dj-xfader-head', null,
        el('span.dj-xfader-side.side-a', { text: 'A' }),
        el('span.dj-xfader-title', { text: 'CROSSFADER' }),
        xVal,
        el('span.dj-xfader-side.side-b', { text: 'B' })),
      el('div.dj-xfader-row', null, xTrack, xJack));

    xTrack.addEventListener('pointerdown', (e) => {
      if (e.button != null && e.button !== 0) return;
      e.preventDefault();
      if (typeof xTrack.focus === 'function') xTrack.focus();
      if (e.altKey) {
        setCrossfader(0);
        return;
      }
      const rect = typeof xTrack.getBoundingClientRect === 'function'
        ? xTrack.getBoundingClientRect()
        : { left: 0, width: 180 };
      const width = Math.max(40, rect.width || 180);
      const onCap = !!(e.target && e.target.classList && e.target.classList.contains('dj-xfader-cap'));
      let lastX = e.clientX || rect.left + width / 2;
      let val = state.crossfader;
      if (!onCap && typeof e.clientX === 'number') {
        val = clamp(((e.clientX - rect.left) / width) * 2 - 1, -1, 1);
        setCrossfader(val);
      }
      if (typeof xTrack.setPointerCapture === 'function' && e.pointerId != null) {
        try { xTrack.setPointerCapture(e.pointerId); } catch (_) {}
      }
      if (xTrack.classList) xTrack.classList.add('dragging');
      const onMove = (ev) => {
        const cx = ev.clientX != null ? ev.clientX : lastX;
        const dx = cx - lastX;
        lastX = cx;
        const scale = ev.shiftKey ? 0.35 : 1;
        val = clamp(val + (dx / width) * 2 * scale, -1, 1);
        setCrossfader(val);
      };
      const onUp = () => {
        if (xTrack.classList) xTrack.classList.remove('dragging');
        activeDrags.delete(onUp);
        if (typeof window !== 'undefined' && window.removeEventListener) {
          window.removeEventListener('pointermove', onMove);
          window.removeEventListener('pointerup', onUp);
          window.removeEventListener('pointercancel', onUp);
        }
      };
      activeDrags.add(onUp);
      if (typeof window !== 'undefined' && window.addEventListener) {
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
        window.addEventListener('pointercancel', onUp);
      }
    });

    xTrack.addEventListener('dblclick', (e) => {
      e.preventDefault();
      e.stopPropagation();
      setCrossfader(0);
    });

    xTrack.addEventListener('keydown', (e) => {
      const step = e.shiftKey ? 0.02 : 0.1;
      if (e.key === 'ArrowRight' || e.key === 'ArrowUp') { e.preventDefault(); setCrossfader(state.crossfader + step); }
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') { e.preventDefault(); setCrossfader(state.crossfader - step); }
      else if (e.key === 'Backspace' || e.key === 'Delete' || e.key === '0') { e.preventDefault(); setCrossfader(0); }
    });

    const centerEl = el('section.dj-hw-center', { 'aria-label': 'Boutique Mixer & Metering' },
      meterBridge, eqBank, xfaderWrap);

    return {
      centerEl,
      knobs,
      xfader: { track: xTrack, cap: xCap, valEl: xVal },
      meters: { A: vuA, M: vuM, B: vuB, crtWidget, crtCanvas },
    };
  }

  function bindGlobalTransportSync() {
    if (!globalListenersBound && typeof HX.on === 'function') {
      globalListenersBound = true;
      unsubTransport = HX.on('transport', () => {
        if (bridgingTransport || !activeView) return;
        const playing = !!(HX.T && HX.T.playing) || !!(HX.S && HX.S.session && HX.S.session.playing);
        if (state.A.playing !== playing) {
          state.A.playing = playing;
          syncUI();
          ensureRafIfNeeded();
        }
      });
      /* back to DJ view, off the Start screen, or the window shown again: the decks pick up where they are */
      ['view', 'mode'].forEach((ev) => {
        const u = HX.on(ev, onDjWake);
        if (typeof u === 'function') unsubWake.push(u);
      });
      if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
        document.addEventListener('visibilitychange', onDjVisibility);
      }
    }
  }

  function onDjWake() { ensureRafIfNeeded(); }

  function onDjVisibility() {
    if (typeof document !== 'undefined' && document.hidden) {
      if (rafHandle != null && typeof cancelAnimationFrame === 'function') {
        try { cancelAnimationFrame(rafHandle); } catch (_) {}
      }
      rafHandle = null;
      lastFrameMs = 0;
    } else {
      ensureRafIfNeeded();
    }
  }

  /* ── Public Mount / Destroy ── */
  function destroy() {
    if (rafHandle != null && typeof cancelAnimationFrame === 'function') {
      try { cancelAnimationFrame(rafHandle); } catch (_) {}
      rafHandle = null;
    }
    lastFrameMs = 0;

    activeDrags.forEach((fn) => { try { fn(); } catch (_) {} });
    activeDrags.clear();

    if (typeof unsubTransport === 'function') {
      try { unsubTransport(); } catch (_) {}
      unsubTransport = null;
    }
    unsubWake.forEach((u) => { try { u(); } catch (_) {} });
    unsubWake = [];
    if (globalListenersBound && typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
      document.removeEventListener('visibilitychange', onDjVisibility);
    }
    globalListenersBound = false;

    if (activeView) {
      if (activeView.meters && activeView.meters.crtWidget && typeof activeView.meters.crtWidget.destroy === 'function') {
        try { activeView.meters.crtWidget.destroy(); } catch (_) {}
      }
      if (activeView.panel && activeView.panel.parentNode && typeof activeView.panel.parentNode.removeChild === 'function') {
        activeView.panel.parentNode.removeChild(activeView.panel);
      }
      if (activeView.viewDjEl && activeView.viewDjEl.classList) {
        activeView.viewDjEl.classList.remove('hx-dj-hw');
      }
      activeView = null;
    }
  }

  function mount(viewDjEl, opts) {
    if (!viewDjEl || viewDjEl.nodeType !== 1) return null;
    if (viewDjEl.classList) viewDjEl.classList.add('hx-dj-hw');

    const existing = viewDjEl.querySelector ? viewDjEl.querySelector('.dj-hw-decks-panel') : null;
    if (activeView && activeView.viewDjEl === viewDjEl && existing && activeView.panel === existing) {
      syncUI();
      ensureRafIfNeeded();
      return { el: activeView.panel, sync: syncUI, destroy };
    }

    /* Clean up stale instance if re-mounting onto same or new viewDjEl */
    if (activeView) {
      if (activeView.meters && activeView.meters.crtWidget && typeof activeView.meters.crtWidget.destroy === 'function') {
        try { activeView.meters.crtWidget.destroy(); } catch (_) {}
      }
      if (activeView.panel && activeView.panel.parentNode && typeof activeView.panel.parentNode.removeChild === 'function') {
        activeView.panel.parentNode.removeChild(activeView.panel);
      }
      activeView = null;
    }
    if (existing && existing.parentNode && typeof existing.parentNode.removeChild === 'function') {
      existing.parentNode.removeChild(existing);
    }

    if (opts && typeof opts === 'object') {
      if (typeof opts.collapsed === 'boolean') state.collapsed = opts.collapsed;
      if (typeof opts.bpm === 'number' && Number.isFinite(opts.bpm)) {
        state.A.bpm = round2(clamp(opts.bpm, 40, 240));
        state.B.bpm = round2(clamp(opts.bpm, 40, 240));
      }
    }

    const pilot = el('span.dj-hw-pilot', { 'aria-hidden': 'true' });
    const hdrBpm = el('span.dj-hw-hdr-bpm', { text: `A ${effectiveBpm(state.A).toFixed(1)} · B ${effectiveBpm(state.B).toFixed(1)} BPM` });
    const collapseBtn = el('button.dj-keeplows.dj-hw-collapse-btn', {
      type: 'button',
      'aria-expanded': String(!state.collapsed),
      text: state.collapsed ? 'Show Decks' : 'Hide Decks',
    });
    collapseBtn.addEventListener('click', (e) => {
      if (e && e.stopPropagation) e.stopPropagation();
      setCollapsed(!state.collapsed);
    });

    const header = el('h3.dj-hw-console-head', null,
      el('span.dj-hw-title-wrap', null, pilot, el('span', { text: 'Dual-Deck Hardware Console' })),
      el('span.dj-head-right.dj-hw-head-right', null, hdrBpm, collapseBtn));

    const deckA = buildDeck('A');
    const deckB = buildDeck('B');
    const center = buildCenterMixer();

    const grid = el('div.dj-hw-grid', null, deckA.ui.root, center.centerEl, deckB.ui.root);
    const panel = el('div.dj-panel.dj-hw-decks-panel', { 'data-hw-console': '1' }, header, grid);

    const djBar = viewDjEl.querySelector ? viewDjEl.querySelector('.dj-bar') : null;
    if (djBar && djBar.parentNode === viewDjEl && typeof viewDjEl.insertBefore === 'function') {
      viewDjEl.insertBefore(panel, djBar.nextSibling || null);
    } else if (typeof viewDjEl.prepend === 'function') {
      viewDjEl.prepend(panel);
    } else if (typeof viewDjEl.appendChild === 'function') {
      viewDjEl.appendChild(panel);
    }

    activeView = {
      viewDjEl,
      panel,
      grid,
      pilot,
      hdrBpm,
      collapseBtn,
      decks: { A: deckA.ui, B: deckB.ui },
      knobs: center.knobs,
      xfader: center.xfader,
      meters: center.meters,
    };

    bindGlobalTransportSync();
    syncUI();
    ensureRafIfNeeded();

    return {
      el: panel,
      sync: syncUI,
      destroy,
    };
  }

  HX.djHardware = {
    mount,
    getState,
    setState,
    setCollapsed,
    toggleDecks,
    setCrossfader,
    togglePlay,
    triggerCue,
    syncDeck,
    triggerHotCue,
    nudgeJog,
    destroy,
  };
})();
