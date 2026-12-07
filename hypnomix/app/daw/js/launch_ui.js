/* HypnoMix · Session View Launch UI (Global Q Bar, Clip Inspector, Scene Follow popover, incremental syncSlotDecorations) */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {}), L = HX.launch;
  if (!L || !L._internal) return;
  const I = L._internal, S = I.S, h = HX.h;
  let scenePopoverEl = null, quantPopoverEl = null, quantAnchorEl = null, clipEls = null, globalSelEl = null, globalBtnEl = null, globalBarEl = null;

  const quantLabelFor = (q) => {
    const opts = typeof L.availableQuantOptions === 'function' ? L.availableQuantOptions() : (L.QUANT_OPTIONS || []);
    const found = opts.find((o) => o[0] === q) || (L.QUANT_OPTIONS || []).find((o) => o[0] === q);
    return found ? found[1] : '1 Bar';
  };
  const syncGlobalBtn = () => {
    if (!globalBtnEl) return;
    const lbl = quantLabelFor(L.getGlobalQuantize());
    globalBtnEl.textContent = lbl + ' \u25be';
    globalBtnEl.setAttribute('aria-label', 'Global Launch Quantization: ' + lbl);
    globalBtnEl.setAttribute('title', 'Launch Quantization: ' + lbl);
  };
  const syncCompactQBar = () => {
    if (!globalBarEl || !globalBarEl.classList) return;
    const host = globalBarEl.parentElement || globalBarEl;
    const hostW = (host && host.getBoundingClientRect ? host.getBoundingClientRect().width : 0) || (host && host.clientWidth) || 0;
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 0;
    globalBarEl.classList.toggle('is-compact', (vw > 0 && vw <= 1024) || (hostW > 0 && hostW < 164));
  };
  const closeQuantMenu = (restoreFocus) => {
    const anchor = quantAnchorEl;
    if (quantPopoverEl && typeof quantPopoverEl.remove === 'function') quantPopoverEl.remove();
    if (anchor && anchor.setAttribute) anchor.setAttribute('aria-expanded', 'false');
    quantPopoverEl = null; quantAnchorEl = null;
    if (restoreFocus && anchor && typeof anchor.focus === 'function') {
      try { anchor.focus(); } catch (_) {}
    }
  };
  const openQuantMenu = (anchor) => {
    closeQuantMenu(false);
    const doc = typeof document !== 'undefined' ? document : null;
    if (!doc || !doc.body || !h) return;
    const cur = L.getGlobalQuantize();
    const pop = h('div.hx-quant-pop', { role: 'menu', 'aria-label': 'Global Launch Quantization' }, L.availableQuantOptions().map(([val, lbl]) => {
      const checked = val === cur;
      return h('button', { type: 'button', role: 'menuitemradio', 'aria-checked': String(checked), 'data-quant': val, onclick: (e) => { e.stopPropagation(); L.setGlobalQuantize(val); closeQuantMenu(true); } }, lbl, checked ? h('span', { 'aria-hidden': 'true' }, '\u2713') : null);
    }));
    pop.addEventListener('keydown', (e) => {
      if (!e) return;
      const items = pop.querySelectorAll ? Array.from(pop.querySelectorAll('[role="menuitemradio"]')) : [];
      if (!items.length) return;
      const idx = items.indexOf(doc.activeElement);
      if (e.key === 'ArrowDown') { e.preventDefault(); e.stopPropagation(); items[(idx + 1 + items.length) % items.length].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); e.stopPropagation(); items[(idx - 1 + items.length) % items.length].focus(); }
      else if (e.key === 'Home') { e.preventDefault(); e.stopPropagation(); items[0].focus(); }
      else if (e.key === 'End') { e.preventDefault(); e.stopPropagation(); items[items.length - 1].focus(); }
      else if (e.key === 'Tab') { closeQuantMenu(false); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeQuantMenu(true); }
    });
    if (typeof doc.body.appendChild === 'function') doc.body.appendChild(pop); else if (typeof doc.body.append === 'function') doc.body.append(pop);
    if (anchor && anchor.getBoundingClientRect) {
      const r = anchor.getBoundingClientRect(), vw = (typeof window !== 'undefined' && window.innerWidth) || 390, vh = (typeof window !== 'undefined' && window.innerHeight) || 844;
      const pr = pop.getBoundingClientRect ? pop.getBoundingClientRect() : { width: 120, height: 240 };
      const popW = Math.max(112, pr.width || 120), popH = pr.height || 240;
      pop.style.left = Math.round(Math.max(6, Math.min(vw - popW - 6, r.right - popW))) + 'px';
      pop.style.top = Math.round((r.bottom + 4 + popH <= vh - 6) ? (r.bottom + 4) : Math.max(6, r.top - popH - 4)) + 'px';
    }
    if (anchor && anchor.setAttribute) anchor.setAttribute('aria-expanded', 'true');
    quantPopoverEl = pop; quantAnchorEl = anchor || null;
    const activeItem = (pop.querySelector && pop.querySelector('[role="menuitemradio"][aria-checked="true"]'))
      || (pop.querySelectorAll && pop.querySelectorAll('[role="menuitemradio"]')[0]);
    if (activeItem && typeof activeItem.focus === 'function') {
      try { activeItem.focus(); } catch (_) {}
    }
  };
  L.closeQuantMenu = closeQuantMenu;
  if (typeof L.syncGlobalUI === 'function' && !L.syncGlobalUI._hxCompactBtnWrapped) {
    const origSyncGlobalUI = L.syncGlobalUI;
    L.syncGlobalUI = function () { const res = origSyncGlobalUI.apply(this, arguments); syncGlobalBtn(); syncCompactQBar(); return res; };
    L.syncGlobalUI._hxCompactBtnWrapped = true;
  }

  function syncQuantOptionElement(sel, isLabelValue) {
    if (!sel || !sel.querySelector) return;
    const ok32 = L.engineSupports32nd();
    const val = isLabelValue ? '1/32' : 'thirtysecond';
    const opt = sel.querySelector('option[value="' + val + '"]');
    if (!ok32 && opt && typeof opt.remove === 'function') opt.remove();
    else if (ok32 && !opt && typeof document !== 'undefined' && document && typeof document.createElement === 'function') {
      const o = document.createElement('option');
      o.value = val; o.textContent = '1/32';
      sel.appendChild(o);
    }
  }
  I.syncQuantOptionElement = syncQuantOptionElement;

  L.syncQuantOptionsUI = function () {
    const doc = typeof document !== 'undefined' ? document : null;
    if (globalSelEl) syncQuantOptionElement(globalSelEl, false);
    if (doc && doc.getElementById) {
      syncQuantOptionElement(doc.getElementById('globalQuant'), true);
      syncQuantOptionElement(doc.getElementById('clipLaunchQuant'), false);
      syncQuantOptionElement(doc.getElementById('cuePropQuant'), false);
    }
    L.syncGlobalUI();
  };

  /* ── Scoped CSS ── */
  function ensureLaunchStyles() {
    if (typeof document === 'undefined' || !document || !document.head || typeof document.createElement !== 'function') return;
    if (typeof document.getElementById === 'function' && document.getElementById('hxSvLaunchStyles')) return;
    const style = document.createElement('style');
    style.id = 'hxSvLaunchStyles';
    style.textContent = [
      '#viewSession .slot.empty.armed-empty::before { display: none !important; }',
      '#viewSession .slot.empty.armed-empty { position: relative; }',
      '.cue-rec-btn { position: absolute; left: 6px; top: 50%; transform: translateY(-50%); width: 14px; height: 14px; padding: 0; border-radius: 50%; border: 1.5px solid #e5484d; background: rgba(229, 72, 77, 0.14); color: #e5484d; cursor: pointer; display: inline-flex; align-items: center; justify-content: center; font-size: 8px; line-height: 1; z-index: 3; }',
      '.cue-rec-btn:hover { background: rgba(229, 72, 77, 0.32); }',
      '.cue-rec-btn.recording, #viewSession .slot.recording .cue-rec-btn { background: #e5484d; color: #fff; box-shadow: 0 0 0 2px rgba(229, 72, 77, 0.35); }',
      '#viewSession .slot.recording { border-color: #e5484d !important; background: rgba(229, 72, 77, 0.18) !important; }',
      '#viewSession .slot.recording .tri { color: #ff3b30 !important; border-left-color: #ff3b30 !important; filter: drop-shadow(0 0 3px rgba(255, 59, 48, 0.7)); }',
      '#btnSessionRec.finishing { opacity: 0.85; border-color: var(--acc, #e0895d); }',
      '#viewSession .scene.has-follow .tri { background-image: repeating-linear-gradient(-45deg, var(--tx0, #f4f6fa) 0px, var(--tx0, #f4f6fa) 2px, transparent 2px, transparent 4px); clip-path: polygon(0 0, 100% 50%, 0 100%); width: 8px; height: 9px; border: 0; display: inline-block; }',
      '#viewSession .scene.has-follow.playing .tri, #viewSession .scene.has-follow.queued .tri { background-image: repeating-linear-gradient(-45deg, var(--sg-play, #38e56e) 0px, var(--sg-play, #38e56e) 2px, transparent 2px, transparent 4px); }',
      '#viewSession .scene.sel-scene { box-shadow: inset 0 0 0 1.5px var(--acc, #e0895d); }',
      '.sg-scene-nav { display: inline-flex; align-items: center; gap: 2px; margin-left: 4px; }',
      '.sg-scene-nav button { background: rgba(255,255,255,0.06); color: inherit; border: 1px solid var(--line, #2e3440); border-radius: 3px; min-width: 24px; min-height: 24px; display: inline-flex; align-items: center; justify-content: center; padding: 0; font-size: 11px; line-height: 1; cursor: pointer; }',
      '.sg-scene-nav button:hover { background: rgba(255,255,255,0.14); }',
      '.scene-fa-btn { margin-left: auto; background: transparent; border: 1px solid transparent; color: inherit; opacity: 0.6; font-size: 10px; padding: 0 3px; border-radius: 3px; cursor: pointer; line-height: 14px; }',
      '.scene-fa-btn:hover, #viewSession .scene.has-follow .scene-fa-btn { opacity: 1; border-color: rgba(255,255,255,0.2); color: var(--acc, #e0895d); }',
      '.hx-scene-fa-pop { position: fixed; z-index: 980; width: 260px; background: var(--panel, #191c22); color: var(--text, #e8ecf2); border: 1px solid var(--line, #2e3440); border-radius: 8px; box-shadow: 0 12px 28px rgba(0,0,0,0.55); padding: 10px 12px; font: 12px/1.35 system-ui, -apple-system, sans-serif; }',
      '.hx-scene-fa-pop h4 { margin: 0 0 8px; font-size: 12px; display: flex; justify-content: space-between; align-items: center; }',
      '.hx-scene-fa-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 5px 0; }',
      '.hx-scene-fa-row select, .hx-scene-fa-row input[type="number"] { background: var(--bg, #111419); color: inherit; border: 1px solid var(--line, #2e3440); border-radius: 4px; padding: 2px 5px; font-size: 11px; }',
    ].join('\n');
    if (typeof document.head.appendChild === 'function') document.head.appendChild(style);
  }
  I.ensureLaunchStyles = ensureLaunchStyles;

  /* ── Session View Global Q Bar + Scene Up/Down Nav ── */
  L.mountGlobalBar = function () {
    if (!h) return null;
    const sel = h('select#globalLaunchQuant.launch-q-sel', {
      'aria-label': 'Global Launch Quantization',
      title: 'Launch Quantization',
      'data-info': 'Global Launch Quantization for Session View clips (default: 1 Bar · ⌥⇧6–⌥⇧0 in Session view)',
    }, L.availableQuantOptions().map((o) => h('option', { value: o[0] }, o[1])));
    sel.value = L.getGlobalQuantize();
    sel.addEventListener('change', () => L.setGlobalQuantize(sel.value));
    sel.addEventListener('click', (e) => e.stopPropagation());
    globalSelEl = sel;
    I.state.setGlobalSelEl(sel);

    const curLbl = quantLabelFor(L.getGlobalQuantize());
    const qBtn = h('button#globalLaunchQuantBtn.launch-q-btn', { type: 'button', 'aria-haspopup': 'menu', 'aria-expanded': 'false', 'aria-label': 'Global Launch Quantization: ' + curLbl, title: 'Launch Quantization: ' + curLbl, 'data-info': 'Global Launch Quantization for Session View clips (click to choose)', onclick: (e) => { e.stopPropagation(); if (quantPopoverEl) closeQuantMenu(); else openQuantMenu(qBtn); } }, curLbl + ' \u25be');
    globalBtnEl = qBtn;
    const btnUp = h('button#btnSceneUp', { type: 'button', 'aria-label': 'Scene Up', title: 'Select previous scene (mappable in Key/MIDI Map mode)', 'data-midi-target': 'sceneNav:up', 'data-label': 'Scene Up', 'data-info': 'Select previous scene · mappable in Key/MIDI Map mode', onclick: (e) => { e.stopPropagation(); if (typeof L.moveSelectedScene === 'function') L.moveSelectedScene(-1); } }, '▲');
    const btnDown = h('button#btnSceneDown', { type: 'button', 'aria-label': 'Scene Down', title: 'Select next scene (mappable in Key/MIDI Map mode)', 'data-midi-target': 'sceneNav:down', 'data-label': 'Scene Down', 'data-info': 'Select next scene · mappable in Key/MIDI Map mode', onclick: (e) => { e.stopPropagation(); if (typeof L.moveSelectedScene === 'function') L.moveSelectedScene(1); } }, '▼');
    const qbar = h('div.sg-qbar', { role: 'region', 'aria-label': 'Session Launch Quantization' }, h('label.sg-qbar-lbl', { for: 'globalLaunchQuant', title: 'Launch Quantization' }, 'Q'), sel, qBtn, h('span.sg-scene-nav', { role: 'group', 'aria-label': 'Scene Navigation' }, btnUp, btnDown));
    globalBarEl = qbar; syncCompactQBar();
    if (typeof ResizeObserver === 'function') { try { new ResizeObserver(syncCompactQBar).observe(qbar); } catch (_) {} }
    return qbar;
  };

  /* ── Clip Inspector Launch & Follow Actions rows ── */
  L.syncClipUI = function (c) {
    if (!clipEls || !c || clipEls.c !== c) return;
    const cfg = L.getClipConfig(c);
    clipEls.mode.value = cfg.mode;
    clipEls.quant.value = cfg.quantize;
    clipEls.legato.textContent = cfg.legato ? 'On' : 'Off';
    clipEls.legato.setAttribute('aria-pressed', cfg.legato ? 'true' : 'false');
    clipEls.legato.classList.toggle('on', cfg.legato);
    clipEls.faEnabled.textContent = cfg.follow.enabled ? 'On' : 'Off';
    clipEls.faEnabled.setAttribute('aria-pressed', cfg.follow.enabled ? 'true' : 'false');
    clipEls.faEnabled.classList.toggle('on', cfg.follow.enabled);
    if (clipEls.faLinked) {
      clipEls.faLinked.textContent = cfg.follow.linked ? 'Linked' : 'Unlinked';
      clipEls.faLinked.setAttribute('aria-pressed', cfg.follow.linked ? 'true' : 'false');
      clipEls.faLinked.classList.toggle('on', cfg.follow.linked);
      clipEls.faLinked.disabled = !cfg.follow.enabled;
    }
    if (clipEls.faMult) { clipEls.faMult.value = String(cfg.follow.multiplier); clipEls.faMult.disabled = !cfg.follow.enabled || !cfg.follow.linked; }
    clipEls.faBars.value = String(cfg.follow.bars);
    clipEls.faBars.disabled = !cfg.follow.enabled || cfg.follow.linked;
    if (clipEls.faBeats) { clipEls.faBeats.value = String(cfg.follow.beats); clipEls.faBeats.disabled = !cfg.follow.enabled || cfg.follow.linked; }
    if (clipEls.fa16) { clipEls.fa16.value = String(cfg.follow.sixteenths); clipEls.fa16.disabled = !cfg.follow.enabled || cfg.follow.linked; }
    clipEls.faA.value = cfg.follow.actionA;
    clipEls.faA.disabled = !cfg.follow.enabled;
    clipEls.faB.value = cfg.follow.actionB;
    clipEls.faB.disabled = !cfg.follow.enabled;
    clipEls.faChance.value = String(cfg.follow.chanceA);
    clipEls.faChance.disabled = !cfg.follow.enabled;
    clipEls.faChanceVal.textContent = cfg.follow.chanceA + '% / ' + (100 - cfg.follow.chanceA) + '%';
  };

  L.clipRows = function (t, c) {
    clipEls = null;
    if (!h || !c) return [];
    const cfg = L.getClipConfig(c);
    const clipQuantOpts = [['global', 'Global'], ...L.availableQuantOptions()];
    const mode = h('select#clipLaunchMode.launch-sel', { 'aria-label': 'Launch Mode', 'data-info': 'Clip Launch Mode: Trigger, Gate, Toggle, or Repeat' }, L.LAUNCH_MODES.map((m) => h('option', { value: m[0] }, m[1])));
    mode.addEventListener('change', () => L.setClipConfig(t, c, { mode: mode.value }, 'Launch mode ' + mode.value + ': ' + c.name));
    const quant = h('select#clipLaunchQuant.launch-sel', { 'aria-label': 'Clip Launch Quantization', 'data-info': 'Clip Launch Quantization: Global or per-clip override' }, clipQuantOpts.map((q) => h('option', { value: q[0] }, q[1])));
    quant.addEventListener('change', () => L.setClipConfig(t, c, { quantize: quant.value }, 'Clip quantize ' + quant.value + ': ' + c.name));
    const legato = h('button#clipLaunchLegato.btn.ghost.sm', { type: 'button', 'aria-label': 'Legato', 'data-info': 'Legato: keep playback position when launching from another clip on the same track' }, cfg.legato ? 'On' : 'Off');
    legato.addEventListener('click', () => { const cur = L.getClipConfig(c); L.setClipConfig(t, c, { legato: !cur.legato }, (cur.legato ? 'Legato off: ' : 'Legato on: ') + c.name); });
    const faEnabled = h('button#clipFollowEnabled.btn.ghost.sm', { type: 'button', 'aria-label': 'Follow Actions', 'data-info': 'Enable or disable Follow Actions for this clip' }, cfg.follow.enabled ? 'On' : 'Off');
    faEnabled.addEventListener('click', () => { const cur = L.getClipConfig(c); L.setClipConfig(t, c, { follow: { enabled: !cur.follow.enabled } }, (cur.follow.enabled ? 'Follow Actions off: ' : 'Follow Actions on: ') + c.name); });
    const faLinked = h('button#clipFollowLinked.btn.ghost.sm', { type: 'button', 'aria-label': 'Follow Action Linked or Unlinked', 'data-info': 'Linked: trigger at clip end × multiplier; Unlinked: trigger after Bars.Beats.16ths' }, cfg.follow.linked ? 'Linked' : 'Unlinked');
    faLinked.addEventListener('click', () => { const cur = L.getClipConfig(c); L.setClipConfig(t, c, { follow: { linked: !cur.follow.linked } }, (cur.follow.linked ? 'Follow Unlinked: ' : 'Follow Linked: ') + c.name); });
    const faMult = h('input#clipFollowMult.launch-num', { type: 'number', min: '1', max: '128', step: '1', value: String(cfg.follow.multiplier), 'aria-label': 'Follow Action Multiplier (plays)' });
    faMult.addEventListener('change', () => L.setClipConfig(t, c, { follow: { linked: true, multiplier: Math.max(1, Math.min(128, Math.round(Number(faMult.value) || 1))) } }));
    const faBars = h('input#clipFollowBars.launch-num', { type: 'number', min: '0', max: '1024', step: '1', value: String(cfg.follow.bars), 'aria-label': 'Follow Action Bars' });
    faBars.addEventListener('change', () => L.setClipConfig(t, c, { follow: { linked: false, bars: Math.max(0, Math.min(1024, Math.round(Number(faBars.value) || 0))) } }));
    const faBeats = h('input#clipFollowBeats.launch-num', { type: 'number', min: '0', max: '32', step: '1', value: String(cfg.follow.beats), 'aria-label': 'Follow Action Beats' });
    faBeats.addEventListener('change', () => L.setClipConfig(t, c, { follow: { linked: false, beats: Math.max(0, Math.min(32, Math.round(Number(faBeats.value) || 0))) } }));
    const fa16 = h('input#clipFollow16ths.launch-num', { type: 'number', min: '0', max: '15', step: '1', value: String(cfg.follow.sixteenths), 'aria-label': 'Follow Action Sixteenths' });
    fa16.addEventListener('change', () => L.setClipConfig(t, c, { follow: { linked: false, sixteenths: Math.max(0, Math.min(15, Math.round(Number(fa16.value) || 0))) } }));
    const faA = h('select#clipFollowActionA.launch-sel', { 'aria-label': 'Follow Action A' }, L.FOLLOW_ACTIONS.map((a) => h('option', { value: a[0] }, a[1])));
    faA.addEventListener('change', () => L.setClipConfig(t, c, { follow: { actionA: faA.value } }));
    const faB = h('select#clipFollowActionB.launch-sel', { 'aria-label': 'Follow Action B' }, L.FOLLOW_ACTIONS.map((a) => h('option', { value: a[0] }, a[1])));
    faB.addEventListener('change', () => L.setClipConfig(t, c, { follow: { actionB: faB.value } }));
    const faChanceVal = h('span#clipFollowChanceVal.launch-chance-val', null, cfg.follow.chanceA + '% / ' + (100 - cfg.follow.chanceA) + '%');
    const faChance = h('input#clipFollowChance.launch-chance', { type: 'range', min: '0', max: '100', step: '1', value: String(cfg.follow.chanceA), 'aria-label': 'Follow Action Chance A/B' });
    faChance.addEventListener('input', () => { const v = Math.max(0, Math.min(100, Math.round(Number(faChance.value) || 0))); faChanceVal.textContent = v + '% / ' + (100 - v) + '%'; });
    faChance.addEventListener('change', () => L.setClipConfig(t, c, { follow: { chanceA: Math.max(0, Math.min(100, Math.round(Number(faChance.value) || 0))) } }));
    clipEls = { c, mode, quant, legato, faEnabled, faLinked, faMult, faBars, faBeats, fa16, faA, faB, faChance, faChanceVal };
    L.syncClipUI(c);
    return [
      h('span', null, 'Launch Mode'), h('span', null, mode), h('span', null, 'Quantization'), h('span', null, quant),
      h('span', null, 'Legato'), h('span', null, legato), h('span', null, 'Follow Actions'), h('span', null, faEnabled),
      h('span', null, 'Timing'), h('span.launch-time-wrap', null, faLinked, faMult), h('span', null, 'Follow Time'), h('span.launch-bbt-wrap', null, faBars, faBeats, fa16),
      h('span', null, 'Action A'), h('span', null, faA), h('span', null, 'Action B'), h('span', null, faB),
      h('span', null, 'Chance A / B'), h('span.launch-chance-wrap', null, faChance, faChanceVal),
    ];
  };

  /* ── Minimal Scene Follow Action UI Popover (Escape close, outside click close, focus restore, Bars.Beats.16ths, Jump targets — R2-14) ── */
  let scenePopoverKeyHandler = null, scenePopoverOutHandler = null, scenePopoverAnchorEl = null;
  L.closeSceneFollowPopover = function (restoreFocus) {
    if (scenePopoverKeyHandler && typeof document !== 'undefined' && document && typeof document.removeEventListener === 'function') {
      document.removeEventListener('keydown', scenePopoverKeyHandler, true);
    }
    if (scenePopoverOutHandler && typeof document !== 'undefined' && document && typeof document.removeEventListener === 'function') {
      document.removeEventListener('pointerdown', scenePopoverOutHandler, true);
    }
    scenePopoverKeyHandler = null;
    scenePopoverOutHandler = null;
    const anchor = scenePopoverAnchorEl;
    scenePopoverAnchorEl = null;
    if (scenePopoverEl && typeof scenePopoverEl.remove === 'function') scenePopoverEl.remove();
    scenePopoverEl = null;
    if (restoreFocus && anchor && typeof anchor.focus === 'function') {
      try { anchor.focus(); } catch (_) {}
    }
  };

  L.openSceneFollowPopover = function (sceneIdx, anchorEl) {
    const doc = typeof document !== 'undefined' ? document : null;
    if (!doc || !doc.body || typeof doc.createElement !== 'function') return null;
    ensureLaunchStyles();
    L.closeSceneFollowPopover(false);

    const idx = Math.max(0, Math.floor(Number(sceneIdx) || 0));
    const cfg = typeof L.getSceneFollowConfig === 'function' ? L.getSceneFollowConfig(idx) : L.DEFAULT_SCENE_FOLLOW();
    const pop = doc.createElement('div');
    pop.id = 'hxSceneFollowPopover'; pop.className = 'hx-scene-fa-pop';
    pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', 'Scene ' + (idx + 1) + ' Follow Action');
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 1200;
    const vh = (typeof window !== 'undefined' && window.innerHeight) || 720;
    const popW = Math.min(260, Math.max(200, vw - 16));
    if (anchorEl && typeof anchorEl.getBoundingClientRect === 'function') {
      const r = anchorEl.getBoundingClientRect();
      pop.style.top = Math.max(48, Math.min(vh - 240, Math.round(r.top))) + 'px';
      pop.style.left = Math.max(8, Math.min(vw - popW - 8, Math.round(r.left - popW - 8))) + 'px';
    } else { pop.style.top = '120px'; pop.style.right = '16px'; }
    const head = doc.createElement('h4'), title = doc.createElement('span'), closeBtn = doc.createElement('button');
    title.textContent = 'Scene ' + (idx + 1) + ' Follow Action';
    closeBtn.type = 'button'; closeBtn.textContent = '×'; closeBtn.setAttribute('aria-label', 'Close Scene Follow Action');
    closeBtn.addEventListener('click', () => L.closeSceneFollowPopover(true));
    head.appendChild(title); head.appendChild(closeBtn); pop.appendChild(head);

    const mkRow = (labelText, ctl) => {
      const row = doc.createElement('div'); row.className = 'hx-scene-fa-row';
      const lbl = doc.createElement('label'); lbl.textContent = labelText;
      if (ctl.id) lbl.setAttribute('for', ctl.id);
      row.appendChild(lbl); row.appendChild(ctl); pop.appendChild(row);
    };

    const enCb = doc.createElement('input');
    enCb.id = 'sceneFaEnabled'; enCb.type = 'checkbox'; enCb.checked = !!cfg.enabled;
    enCb.addEventListener('change', () => L.setSceneFollowConfig(idx, { enabled: enCb.checked }));
    mkRow('Enabled', enCb);
    const linkCb = doc.createElement('input');
    linkCb.id = 'sceneFaLinked'; linkCb.type = 'checkbox'; linkCb.checked = !!cfg.linked;
    linkCb.addEventListener('change', () => L.setSceneFollowConfig(idx, { linked: linkCb.checked }));
    mkRow('Linked to clip length', linkCb);
    const barsInp = doc.createElement('input');
    barsInp.id = 'sceneFaBars'; barsInp.type = 'number'; barsInp.min = '0'; barsInp.max = '1024'; barsInp.value = String(cfg.bars);
    barsInp.addEventListener('change', () => L.setSceneFollowConfig(idx, { linked: false, bars: Math.max(0, Math.round(Number(barsInp.value) || 0)) }));
    mkRow('Bars', barsInp);
    const beatsInp = doc.createElement('input');
    beatsInp.id = 'sceneFaBeats'; beatsInp.type = 'number'; beatsInp.min = '0'; beatsInp.max = '32'; beatsInp.value = String(cfg.beats || 0);
    beatsInp.addEventListener('change', () => L.setSceneFollowConfig(idx, { linked: false, beats: Math.max(0, Math.min(32, Math.round(Number(beatsInp.value) || 0))) }));
    mkRow('Beats', beatsInp);
    const s16Inp = doc.createElement('input');
    s16Inp.id = 'sceneFa16ths'; s16Inp.type = 'number'; s16Inp.min = '0'; s16Inp.max = '15'; s16Inp.value = String(cfg.sixteenths || 0);
    s16Inp.addEventListener('change', () => L.setSceneFollowConfig(idx, { linked: false, sixteenths: Math.max(0, Math.min(15, Math.round(Number(s16Inp.value) || 0))) }));
    mkRow('16ths', s16Inp);
    const mkActionSel = (id, key, curVal) => {
      const sel = doc.createElement('select'); sel.id = id;
      L.FOLLOW_ACTIONS.forEach(([val, text]) => {
        const o = doc.createElement('option'); o.value = val; o.textContent = text;
        if (val === curVal) o.selected = true;
        sel.appendChild(o);
      });
      sel.value = curVal;
      sel.addEventListener('change', () => L.setSceneFollowConfig(idx, { [key]: sel.value }));
      return sel;
    };
    mkRow('Action A', mkActionSel('sceneFaActionA', 'actionA', cfg.actionA));
    mkRow('Action B', mkActionSel('sceneFaActionB', 'actionB', cfg.actionB));
    const jumpInp = doc.createElement('input');
    jumpInp.id = 'sceneFaJumpTargets'; jumpInp.type = 'text'; jumpInp.placeholder = 'e.g. 1, 3';
    jumpInp.value = (cfg.jumpTargetsA || []).map((v) => String(v + 1)).join(', ');
    jumpInp.addEventListener('change', () => {
      const tg = jumpInp.value.split(/[^0-9]+/).filter(Boolean).map((s) => Math.max(0, Number(s) - 1));
      L.setSceneFollowConfig(idx, { jumpTargetsA: tg });
    });
    mkRow('Jump Scene(s)', jumpInp);
    const chanceInp = doc.createElement('input');
    chanceInp.id = 'sceneFaChance'; chanceInp.type = 'number'; chanceInp.min = '0'; chanceInp.max = '100'; chanceInp.value = String(cfg.chanceA);
    chanceInp.addEventListener('change', () => L.setSceneFollowConfig(idx, { chanceA: Math.max(0, Math.min(100, Math.round(Number(chanceInp.value) || 0))) }));
    mkRow('Chance A %', chanceInp);

    scenePopoverAnchorEl = anchorEl || (doc.activeElement || null);
    scenePopoverKeyHandler = (ev) => {
      if (ev && ev.key === 'Escape') {
        if (typeof ev.preventDefault === 'function') ev.preventDefault();
        if (typeof ev.stopPropagation === 'function') ev.stopPropagation();
        L.closeSceneFollowPopover(true);
      }
    };
    scenePopoverOutHandler = (ev) => {
      if (!scenePopoverEl || !ev) return;
      if (scenePopoverEl.contains && scenePopoverEl.contains(ev.target)) return;
      if (scenePopoverAnchorEl && scenePopoverAnchorEl.contains && scenePopoverAnchorEl.contains(ev.target)) return;
      L.closeSceneFollowPopover(false);
    };
    if (typeof doc.addEventListener === 'function') {
      doc.addEventListener('keydown', scenePopoverKeyHandler, true);
      doc.addEventListener('pointerdown', scenePopoverOutHandler, true);
    }
    if (typeof doc.body.appendChild === 'function') doc.body.appendChild(pop);
    else if (typeof doc.body.append === 'function') doc.body.append(pop);
    scenePopoverEl = pop;
    if (typeof enCb.focus === 'function') {
      try { enCb.focus(); } catch (_) {}
    }
    return pop;
  };

  /* ── Incremental Slot & Scene Decorations (fixes F-13: zero querySelectorAll on 150 ms cues polls) ── */
  const domCache = {
    viewEl: null,
    dirty: true,
    emptyMap: new Map(),  /* key -> { el, trackId, slot } */
    clipMap: new Map(),   /* key -> { el, trackId, slot } */
    sceneMap: new Map(),  /* idx -> el */
    sig: Object.create(null),
  };

  function invalidateDomCache() {
    domCache.dirty = true;
  }

  function rebuildDomCache(view) {
    domCache.viewEl = view;
    domCache.emptyMap.clear();
    domCache.clipMap.clear();
    domCache.sceneMap.clear();
    domCache.sig = Object.create(null);

    if (typeof view.querySelectorAll === 'function') {
      const empties = view.querySelectorAll('.slot.empty:not(.group-slot)');
      for (let i = 0; i < empties.length; i++) {
        const el = empties[i];
        const parsed = I.parseSlotKey(el.dataset && el.dataset.key);
        if (parsed) domCache.emptyMap.set(el.dataset.key, { el, trackId: parsed.trackId, slot: parsed.slot });
      }
      const clips = view.querySelectorAll('.slot.clip:not(.group-slot)');
      for (let i = 0; i < clips.length; i++) {
        const el = clips[i];
        const parsed = I.parseSlotKey(el.dataset && el.dataset.key);
        if (parsed) domCache.clipMap.set(el.dataset.key, { el, trackId: parsed.trackId, slot: parsed.slot });
      }
      const scenes = view.querySelectorAll('.scene');
      for (let i = 0; i < scenes.length; i++) {
        const sc = scenes[i];
        const m = String((sc.dataset && sc.dataset.key) || '').match(/^scene:(\d+)$/);
        if (m) domCache.sceneMap.set(Number(m[1]), sc);
      }
    }
    domCache.dirty = false;
  }

  function isTrackArmedForDecor(trackId) {
    const tr = S.session && Array.isArray(S.session.tracks) ? S.session.tracks.find((t) => t && t.id === trackId) : null;
    if (tr && tr.arm) return true;
    const csTr = HX.cues && HX.cues.tracks && HX.cues.tracks[trackId];
    return !!(csTr && (csTr.armed || csTr.recEnabled));
  }

  function isSlotRecordingForDecor(trackId, slot) {
    if (typeof L.isSlotRecording === 'function' && L.isSlotRecording(trackId, slot)) return true;
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    return !!(cs && (cs.recording || cs.recordState === 'recording' || cs.recordState === 'armed'));
  }

  function clipHasActiveFollowForDecor(trackId, slot) {
    if (!I.state.globalFollowEnabled) return false;
    const cs = HX.cues && typeof HX.cues.slot === 'function' ? HX.cues.slot(trackId, slot) : null;
    if (cs && !cs.empty) {
      return (cs.followAction && cs.followAction !== 'none') || (cs.followAction2 && cs.followAction2 !== 'none');
    }
    const dc = I.findDemoClip(trackId, slot);
    return !!(dc && dc.launch && dc.launch.follow && dc.launch.follow.enabled && (dc.launch.follow.actionA !== 'none' || dc.launch.follow.actionB !== 'none'));
  }

  /* Incremental decoration sync: only scans DOM when structure changed (opts.full or dirty cache),
     otherwise diffs cached element maps and writes DOM ONLY for slots whose state changed. */
  L.syncSlotDecorations = function (opts) {
    const doc = typeof document !== 'undefined' ? document : null;
    if (!doc || typeof doc.getElementById !== 'function') return { touched: 0, scanned: false };
    const view = doc.getElementById('viewSession');
    if (!view) return { touched: 0, scanned: false };
    ensureLaunchStyles();

    const forceFull = !!(opts && opts.full);
    let scanned = false;
    if (forceFull || domCache.dirty || domCache.viewEl !== view) {
      rebuildDomCache(view);
      scanned = true;
    }

    let touched = 0;

    /* 1) Empty slots: armed Clip Record button + recording highlight */
    for (const [key, item] of domCache.emptyMap.entries()) {
      const armed = isTrackArmedForDecor(item.trackId);
      const rec = isSlotRecordingForDecor(item.trackId, item.slot);
      const nextSig = 'e:' + (armed ? '1' : '0') + ':' + (rec ? '1' : '0');
      if (domCache.sig[key] === nextSig) continue;
      domCache.sig[key] = nextSig;
      touched += 1;

      const el = item.el;
      if (el.classList) {
        el.classList.toggle('armed-empty', armed);
        el.classList.toggle('recording', rec);
      }
      let btn = el.querySelector ? el.querySelector('.cue-rec-btn') : null;
      if (armed && !btn && typeof doc.createElement === 'function') {
        btn = doc.createElement('button');
        btn.type = 'button';
        btn.className = 'cue-rec-btn';
        btn.tabIndex = -1;
        btn.setAttribute('tabindex', '-1');
        btn.setAttribute('aria-label', 'Record into slot ' + (item.slot + 1));
        btn.setAttribute('title', 'Record into slot ' + (item.slot + 1) + ' (click to start / click again to loop)');
        btn.dataset.trackId = item.trackId;
        btn.dataset.slot = String(item.slot);
        btn.textContent = '●';
        el.appendChild(btn);
      } else if (!armed && btn && typeof btn.remove === 'function') {
        btn.remove();
        btn = null;
      }
      if (btn && btn.classList) btn.classList.toggle('recording', rec);
    }

    /* 2) Clip slots: Follow Action striped triangle + recording highlight */
    for (const [key, item] of domCache.clipMap.entries()) {
      const hasFa = clipHasActiveFollowForDecor(item.trackId, item.slot);
      const rec = isSlotRecordingForDecor(item.trackId, item.slot);
      const nextSig = 'c:' + (hasFa ? '1' : '0') + ':' + (rec ? '1' : '0');
      if (domCache.sig[key] === nextSig) continue;
      domCache.sig[key] = nextSig;
      touched += 1;

      if (item.el.classList) {
        item.el.classList.toggle('has-follow', hasFa);
        item.el.classList.toggle('recording', rec);
      }
    }

    /* 3) Scene rows: Follow Action indicator + selected scene highlight + compact Scene Follow popover button */
    const selIdx = (typeof HX.getSelectedScene === 'function' && HX.getSelectedScene() != null)
      ? HX.getSelectedScene() : (typeof L.getSelectedScene === 'function' ? L.getSelectedScene() : 0);
    for (const [idx, sc] of domCache.sceneMap.entries()) {
      const scCfg = typeof L.getSceneFollowConfig === 'function' ? L.getSceneFollowConfig(idx) : null;
      const hasFa = !!(I.state.globalFollowEnabled && scCfg && scCfg.enabled && (scCfg.actionA !== 'none' || scCfg.actionB !== 'none'));
      const isSel = idx === selIdx;
      const key = 'scene:' + idx;
      const nextSig = 's:' + (hasFa ? '1' : '0') + ':' + (isSel ? '1' : '0');
      if (domCache.sig[key] === nextSig) continue;
      domCache.sig[key] = nextSig;
      touched += 1;

      if (sc.classList) {
        sc.classList.toggle('has-follow', hasFa);
        sc.classList.toggle('sel-scene', isSel);
      }
      if (sc.querySelector && !sc.querySelector('.scene-fa-btn') && typeof doc.createElement === 'function') {
        const faBtn = doc.createElement('button');
        faBtn.type = 'button';
        faBtn.className = 'scene-fa-btn';
        faBtn.tabIndex = -1;
        faBtn.setAttribute('tabindex', '-1');
        faBtn.dataset.sceneIdx = String(idx);
        faBtn.setAttribute('aria-label', 'Scene ' + (idx + 1) + ' Follow Action');
        faBtn.setAttribute('title', 'Scene ' + (idx + 1) + ' Follow Action');
        faBtn.textContent = '↳';
        faBtn.addEventListener('click', (ev) => {
          ev.preventDefault(); ev.stopPropagation(); ev.stopImmediatePropagation();
          L.openSceneFollowPopover(idx, faBtn);
        });
        sc.appendChild(faBtn);
      }
    }

    return { touched, scanned };
  };

  /* Safe .cue-props follow wiring: rejected 1-clip Other is never saved; preserves logical action display (R2-11) */
  L._enhanceCuePropsFollow = function (root, tid, n) {
    const doc = typeof document !== 'undefined' ? document : null;
    const fs = I.followStore || {};
    const userSlotFollows = fs.userSlotFollows || Object.create(null);
    const suspendedEngineFollows = fs.suspendedEngineFollows || Object.create(null);
    const k = I.slotKey(tid, n);
    const wireFollowSelect = (selId, field, targetsField) => {
      const fSel = root.querySelector('#' + selId);
      if (!fSel) return;
      if (!fSel._hxAnyOtherBound) {
        if (doc && typeof doc.createElement === 'function') {
          const jumpOpt = fSel.querySelector('option[value="jump"]');
          if (!fSel.querySelector('option[value="any"]')) {
            const oAny = doc.createElement('option'); oAny.value = 'any'; oAny.textContent = 'Any (in group)';
            if (jumpOpt) fSel.insertBefore(oAny, jumpOpt); else fSel.appendChild(oAny);
          }
          if (!fSel.querySelector('option[value="other"]')) {
            const oOther = doc.createElement('option'); oOther.value = 'other'; oOther.textContent = 'Other (in group)';
            if (jumpOpt) fSel.insertBefore(oOther, jumpOpt); else fSel.appendChild(oOther);
          }
        }
        fSel._hxAnyOtherBound = true;
        fSel.addEventListener('change', (ev) => {
          const val = fSel.value;
          const tr = I.translateFollowActionForEngine(val, n, tid);
          if (tr.singleClipOther) {
            if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
            if (fs.clearUserSlotFollow) fs.clearUserSlotFollow(k, field);
            fSel.value = 'none';
            if (I.state.globalFollowEnabled && typeof HX.cueSetProps === 'function') HX.cueSetProps(tid, n, { [field]: 'none' });
            if (fs.persistFollowState) fs.persistFollowState();
            if (typeof HX.toast === 'function') HX.toast('Other requires at least 2 clips in the group — set to None', 2200);
            return;
          }
          const isGroupAction = (val === 'any' || val === 'other' || val === 'next' || val === 'prev' || val === 'first' || val === 'last');
          if (isGroupAction) userSlotFollows[k] = Object.assign({}, userSlotFollows[k] || {}, { [field]: val });
          else if (fs.clearUserSlotFollow) fs.clearUserSlotFollow(k, field);
          if (!I.state.globalFollowEnabled) {
            if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
            const prev = suspendedEngineFollows[k] || { trackId: tid, slot: n, follow_action: 'none', follow_action2: 'none', jump_targets: [], jump_targets2: [] };
            prev[field] = tr.action;
            if (tr.targets && tr.targets.length) prev[targetsField] = tr.targets;
            suspendedEngineFollows[k] = prev;
            if (fs.persistFollowState) fs.persistFollowState();
            if (typeof HX.toast === 'function') HX.toast('Follow Action saved (Global Follow Actions is OFF)', 1800);
            return;
          }
          if (fs.persistFollowState) fs.persistFollowState();
          if (isGroupAction) {
            if (typeof ev.stopImmediatePropagation === 'function') ev.stopImmediatePropagation();
            const payload = { [field]: tr.action };
            if (tr.action === 'jump' && tr.targets && tr.targets.length) payload[targetsField] = tr.targets;
            if (typeof HX.cueSetProps === 'function') HX.cueSetProps(tid, n, payload);
          }
        }, true);
      }
      const logical = userSlotFollows[k] && userSlotFollows[k][field];
      if (logical && (fSel.value === 'jump' || !I.state.globalFollowEnabled) && fSel.querySelector && fSel.querySelector('option[value="' + logical + '"]')) {
        fSel.value = logical;
      }
    };
    wireFollowSelect('cuePropFollow', 'follow_action', 'jump_targets');
    wireFollowSelect('cuePropFollow2', 'follow_action2', 'jump_targets2');
  };

  I.invalidateDomCache = invalidateDomCache;

  if (typeof HX.on === 'function') {
    const scheduleFull = () => { invalidateDomCache(); if (typeof queueMicrotask === 'function') queueMicrotask(() => L.syncSlotDecorations({ full: true })); else L.syncSlotDecorations({ full: true }); };
    HX.on('cues-structure', scheduleFull);
    HX.on('view', (v) => { closeQuantMenu(); if (v === 'session') { scheduleFull(); syncCompactQBar(); } else L.closeSceneFollowPopover(); });
    HX.on('session', () => { closeQuantMenu(); L.closeSceneFollowPopover(); scheduleFull(); });
    HX.on('launch-quant', () => syncGlobalBtn());
    /* Incremental diff ONLY on 150 ms cues polls — zero querySelectorAll */
    HX.on('cues', () => { if (S.ui && S.ui.view && S.ui.view !== 'session') return; L.syncSlotDecorations(); });
    HX.on('track', () => L.syncSlotDecorations());
    HX.on('scene-follow', () => L.syncSlotDecorations());
    HX.on('selected-scene', (idx) => { if (S.ui && Number.isFinite(Number(idx))) S.ui.selectedScene = Math.max(0, Math.floor(Number(idx))); L.syncSlotDecorations(); });
    HX.on('global-follow', () => L.syncSlotDecorations());
  }
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('pointerdown', (e) => { if (quantPopoverEl && !(quantPopoverEl.contains && quantPopoverEl.contains(e.target)) && !(quantAnchorEl && quantAnchorEl.contains && quantAnchorEl.contains(e.target))) closeQuantMenu(); }, true);
    document.addEventListener('keydown', (e) => { if (e && e.key === 'Escape' && quantPopoverEl) { if (typeof e.preventDefault === 'function') e.preventDefault(); closeQuantMenu(true); } });
  }
  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') window.addEventListener('resize', () => { closeQuantMenu(); syncCompactQBar(); });
})();
