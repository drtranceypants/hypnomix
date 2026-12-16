/* HypnoDAW · Monitor Translation & Mono Check (v1.8.0)
 * Studio monitor control (Mono sum, Dim -12/-18/-24 dB via HX.cueMon) plus
 * 6 real-world playback translation curves (Studio, Laptop, Phone, Car, Club Sub, Small Cube)
 * with live frequency-response plot, translation checklists, and calibration audition.
 * Shortcut: Option+Shift+L
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  const PROFILES = [
    {
      id: 'studio', name: 'Flat Studio Monitors', sub: '20 Hz – 20 kHz · Reference',
      hpf: 24, lpf: 20000, lowShelfDb: 0, hiShelfDb: 0, mono: false,
      tips: ['Full-range reference response for tone, stereo width, and reverb tails.', 'Check mono sum periodically to verify center vocals & low-end phase lock.'],
    },
    {
      id: 'laptop', name: 'Laptop Speakers', sub: '280 Hz – 7.5 kHz · Narrow',
      hpf: 280, lpf: 7500, lowShelfDb: -6, hiShelfDb: -3, mono: false,
      tips: ['Sub-bass below 250 Hz disappears — bass needs 700 Hz–1.5 kHz harmonics to stay audible.', 'Watch 2–4 kHz harshness: tiny laptop drivers exaggerate upper-mid glare.'],
    },
    {
      id: 'phone', name: 'Phone Speaker', sub: '450 Hz – 5.5 kHz · Mono',
      hpf: 450, lpf: 5500, lowShelfDb: -10, hiShelfDb: -5, mono: true,
      tips: ['Mono playback exposes phase cancellation on wide synth pads and doubled vocals.', 'Lead vocal & snare crack must still carry the hook clearly with zero sub-bass.'],
    },
    {
      id: 'car', name: 'Car Stereo', sub: '38 Hz – 16 kHz · +4 dB Low',
      hpf: 38, lpf: 16000, lowShelfDb: 4, hiShelfDb: 2, mono: false,
      tips: ['Cabin resonance boosts 50–80 Hz — uncontrolled sub-bass will rattle doors.', 'Road noise masks quiet details; ensure lead vocal stays 2–3 dB above the bed.'],
    },
    {
      id: 'club', name: 'Club Sub Check', sub: '25 Hz – 130 Hz · Mono Sub',
      hpf: 25, lpf: 130, lowShelfDb: 3, hiShelfDb: -18, mono: true,
      tips: ['Isolates the kick + sub-bass pocket to catch mud, phase cancellation, or flabby tails.', 'Keep sub-bass strictly mono and tightly sidechained around the kick transient.'],
    },
    {
      id: 'cube', name: 'Small Single-Cone Cube', sub: '180 Hz – 4.8 kHz · Mono',
      hpf: 180, lpf: 4800, lowShelfDb: -4, hiShelfDb: -6, mono: true,
      tips: ['Classic midrange microscope: if vocal/snare/lead balance works here, it translates everywhere.', 'Exposes muddy 250–500 Hz buildup immediately without sub/air distractions.'],
    },
  ];

  const state = {
    open: false,
    profileId: 'studio',
    auditioning: false,
  };

  let drawerEl = null;
  let pinkCache = null;
  let audioCtx = null;
  let srcNode = null;
  let gainNode = null;

  function activeProfile() {
    return PROFILES.find((p) => p.id === state.profileId) || PROFILES[0];
  }

  function stopAudition() {
    state.auditioning = false;
    if (gainNode && audioCtx) {
      try {
        const now = audioCtx.currentTime;
        gainNode.gain.cancelScheduledValues(now);
        gainNode.gain.setValueAtTime(gainNode.gain.value, now);
        gainNode.gain.linearRampToValueAtTime(0.0001, now + 0.018);
      } catch (_) {}
    }
    const oldSrc = srcNode;
    const ctxRef = audioCtx;
    srcNode = null;
    gainNode = null;
    if (oldSrc) {
      setTimeout(() => {
        try { oldSrc.stop(); oldSrc.disconnect(); } catch (_) {}
        if (!srcNode && ctxRef && ctxRef.state === 'running' && typeof ctxRef.suspend === 'function') {
          ctxRef.suspend().catch(() => {});
        }
      }, 28);
    }
  }

  function toggleAudition() {
    if (state.auditioning) {
      stopAudition();
      render();
      return;
    }
    stopAudition();
    const prof = activeProfile();
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      if (!audioCtx || audioCtx.state === 'closed') audioCtx = new Ctx();
      /* resume() rejects when the browser blocks audio: that used to be an unhandled rejection */
      if (audioCtx.state === 'suspended') Promise.resolve(audioCtx.resume()).catch(() => {});
      const sr = audioCtx.sampleRate || 48000;
      const len = sr * 2;
      /* the 2 s noise loop is the same every time: build it once per audio context, not on every click */
      let buf = pinkCache && pinkCache.ctx === audioCtx ? pinkCache.buf : null;
      if (!buf) {
      buf = audioCtx.createBuffer(1, len, sr);
      const ch = buf.getChannelData(0);
      let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0;
      for (let i = 0; i < len; i++) {
        const w = Math.random() * 2 - 1;
        b0 = 0.99886 * b0 + w * 0.0555179;
        b1 = 0.99332 * b1 + w * 0.0750759;
        b2 = 0.96900 * b2 + w * 0.1538520;
        b3 = 0.86650 * b3 + w * 0.3104856;
        b4 = 0.55000 * b4 + w * 0.5329522;
        b5 = -0.7616 * b5 - w * 0.0168980;
        ch[i] = (b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362) * 0.045;
        b6 = w * 0.115926;
      }
      const xf = Math.min(2048, Math.floor(len / 8));
      for (let i = 0; i < xf; i++) {
        const t = i / xf;
        ch[i] = ch[i] * t + ch[len - xf + i] * (1 - t);
      }
      pinkCache = { ctx: audioCtx, buf };
      }
      const src = audioCtx.createBufferSource();
      src.buffer = buf;
      src.loop = true;
      const hp = audioCtx.createBiquadFilter();
      hp.type = 'highpass';
      hp.frequency.value = prof.hpf;
      const lp = audioCtx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.frequency.value = Math.min(prof.lpf, sr * 0.45);
      const ls = audioCtx.createBiquadFilter();
      ls.type = 'lowshelf';
      ls.frequency.value = 120;
      ls.gain.value = prof.lowShelfDb;
      const hs = audioCtx.createBiquadFilter();
      hs.type = 'highshelf';
      hs.frequency.value = 6000;
      hs.gain.value = prof.hiShelfDb;
      const g = audioCtx.createGain();
      const now = audioCtx.currentTime;
      g.gain.setValueAtTime(0.0001, now);
      g.gain.linearRampToValueAtTime(0.14, now + 0.02);
      src.connect(hp); hp.connect(lp); lp.connect(ls); ls.connect(hs); hs.connect(g); g.connect(audioCtx.destination);
      src.start();
      srcNode = src;
      gainNode = g;
      state.auditioning = true;
    } catch (_) {
      state.auditioning = false;
    }
    render();
  }

  function responseDb(prof, freq) {
    let db = 0;
    if (freq < prof.hpf) db -= 18 * Math.log2(prof.hpf / Math.max(10, freq));
    if (freq > prof.lpf) db -= 18 * Math.log2(freq / Math.max(20, prof.lpf));
    if (freq < 180) db += prof.lowShelfDb * Math.min(1, (180 - freq) / 140);
    if (freq > 4000) db += prof.hiShelfDb * Math.min(1, (freq - 4000) / 8000);
    return Math.max(-24, Math.min(9, db));
  }

  function drawCurve(cv, prof) {
    if (!cv) return;
    const w = 432, hh = 92;
    cv.width = w; cv.height = hh;
    const ctx = cv.getContext('2d');
    if (!ctx) return;
    const bg0 = (HX.css && HX.css('--bg0')) || '#11141c';
    const line = (HX.css && HX.css('--line')) || '#2a3040';
    const acc = (HX.css && HX.css('--acc')) || '#38bdf8';
    const tx2 = (HX.css && HX.css('--tx2')) || '#94a3b8';

    ctx.fillStyle = bg0;
    ctx.fillRect(0, 0, w, hh);

    const logMin = Math.log10(20), logMax = Math.log10(20000);
    const fx = (f) => ((Math.log10(f) - logMin) / (logMax - logMin)) * (w - 24) + 12;
    const dy = (db) => hh - 18 - ((db + 24) / 33) * (hh - 28);

    ctx.strokeStyle = line;
    ctx.lineWidth = 1;
    [50, 100, 250, 500, 1000, 2000, 5000, 10000].forEach((f) => {
      const x = Math.round(fx(f)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, 6); ctx.lineTo(x, hh - 16); ctx.stroke();
    });
    const y0 = Math.round(dy(0)) + 0.5;
    ctx.beginPath(); ctx.moveTo(12, y0); ctx.lineTo(w - 12, y0); ctx.stroke();

    ctx.beginPath();
    for (let i = 0; i <= 96; i++) {
      const f = Math.pow(10, logMin + (i / 96) * (logMax - logMin));
      const x = fx(f), y = dy(responseDb(prof, f));
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = acc;
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = tx2;
    ctx.font = '10px monospace';
    [['50', 50], ['100', 100], ['250', 250], ['1k', 1000], ['4k', 4000], ['10k', 10000]].forEach(([lbl, f]) => {
      ctx.fillText(lbl, fx(f) - 8, hh - 4);
    });
  }

  function ensureDrawer() {
    if (drawerEl && drawerEl.isConnected) return drawerEl;
    drawerEl = h('aside.hx-mt-drawer#hxMonitorTranslate', {
      role: 'dialog',
      'aria-label': 'Monitor Translation & Mono Check',
      hidden: true,
    });
    document.body.appendChild(drawerEl);
    return drawerEl;
  }

  /* the cue monitor talks to the engine: a refusal used to reject unhandled and the button kept the wrong state */
  function cueCall(fn, what) {
    Promise.resolve().then(fn).catch((e) => {
      if (HX.toast) HX.toast(what + ' could not be changed: ' + ((e && e.message) || e), 3000);
    }).then(() => { if (state.open) render(); });
  }

  function render() {
    const el = ensureDrawer();
    el.hidden = !state.open;
    if (!state.open) return;

    const prof = activeProfile();
    const cm = HX.cueMon && typeof HX.cueMon.getState === 'function' ? HX.cueMon.getState() : { mono: false, dimDb: -12 };
    const cv = h('canvas.hx-mt-cv', { width: 432, height: 92, 'aria-label': prof.name + ' frequency response curve' });

    const monControls = h('div.hx-mt-monrow', null,
      h('button.btn.sm' + (cm.mono ? '.primary' : ''), {
        type: 'button',
        id: 'hxMtMonoBtn',
        'aria-pressed': String(!!cm.mono),
        onclick: () => {
          if (HX.cueMon && typeof HX.cueMon.setMono === 'function') cueCall(() => HX.cueMon.setMono(!cm.mono), 'Mono');
          render();
        },
      }, cm.mono ? 'MONO: ON' : 'MONO: OFF'),
      h('div.hx-mt-dim-group', null,
        h('span.hx-mt-dim-lbl', null, 'Dim:'),
        [-12, -18, -24].map((db) => h('button.hx-mt-chip' + (cm.dimDb === db ? '.on' : ''), {
          type: 'button',
          onclick: () => {
            if (HX.cueMon && typeof HX.cueMon.setDimDb === 'function') cueCall(() => HX.cueMon.setDimDb(db), 'Dim');
            render();
          },
        }, db + ' dB'))),
      h('button.btn.sm' + (state.auditioning ? '.primary' : ''), {
        type: 'button',
        id: 'hxMtAuditionBtn',
        onclick: toggleAudition,
      }, state.auditioning ? '■ Stop Curve' : '▶ Hear Curve'));

    const profGrid = h('div.hx-mt-grid', null,
      PROFILES.map((p) => h('button.hx-mt-prof' + (p.id === prof.id ? '.on' : ''), {
        type: 'button',
        'data-profile': p.id,
        onclick: () => {
          state.profileId = p.id;
          if (HX.cueMon && typeof HX.cueMon.setMono === 'function' && p.mono !== cm.mono) {
            cueCall(() => HX.cueMon.setMono(p.mono), 'Mono');
          }
          if (state.auditioning) { stopAudition(); toggleAudition(); return; }
          render();
        },
      }, h('strong', null, p.name), h('span', null, p.sub))));

    const tips = h('ul.hx-mt-tips', null, prof.tips.map((t) => h('li', null, t)));

    el.replaceChildren(
      h('div.hx-mt-head', null,
        h('div.hx-mt-title', null,
          h('span.hx-mt-ico', { 'aria-hidden': 'true' }, '◎'),
          h('strong', null, 'Monitor Translation & Mono Check'),
          h('span.hx-mt-kbd', null, '⌥⇧L')),
        h('button.btn.ghost.sm', { type: 'button', 'aria-label': 'Close Monitor Translation', onclick: close }, '×')),
      monControls,
      profGrid,
      cv,
      tips);

    drawCurve(cv, prof);
  }

  /* Mono/Dim can also change from the cue monitor itself (or settle later): keep this panel in step */
  if (typeof HX.on === 'function') HX.on('cue-monitor', () => { if (state.open) render(); });

  function open() { state.open = true; render(); }
  function close() { stopAudition(); state.open = false; render(); }
  function toggle() { if (state.open) close(); else open(); }

  function isTextEditable(el) {
    if (!el) return false;
    const tag = String(el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      const t = String(el.type || 'text').toLowerCase();
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range'].includes(t);
    }
    return !!el.isContentEditable;
  }

  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', (e) => {
      if (HX.modalOpen && HX.modalOpen()) return;
      if (HX.noEngineScreen && HX.noEngineScreen()) return;
      if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyL') {
        if (isTextEditable(document.activeElement)) return;
        e.preventDefault();
        toggle();
        return;
      }
      if (e.key === 'Escape' && state.open && !isTextEditable(document.activeElement)) {
        e.preventDefault();
        close();
      }
    });
  }

  function wireMenuBtn() {
    const btn = typeof document !== 'undefined' && document.getElementById('btnOptMonitorTranslate');
    if (btn && !btn._hxMtWired) {
      btn._hxMtWired = true;
      btn.addEventListener('click', () => {
        if (HX.closeTopPopovers) HX.closeTopPopovers();
        toggle();
      });
    }
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenuBtn);
    else wireMenuBtn();
  }

  HX.monitorTranslate = { open, close, toggle, stopAudition, state };
})();
