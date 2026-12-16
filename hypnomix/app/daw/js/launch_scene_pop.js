/* HypnoMix · Session View Scene Follow Action Popover (Escape close, outside click close, focus restore, Bars.Beats.16ths, Jump targets) */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {}), L = HX.launch;
  if (!L || !L._internal) return;
  const I = L._internal;
  let scenePopoverEl = null, scenePopoverKeyHandler = null, scenePopoverOutHandler = null, scenePopoverAnchorEl = null, scenePopoverWinHandler = null;

  L.closeSceneFollowPopover = function (restoreFocus) {
    if (scenePopoverKeyHandler && typeof document !== 'undefined' && document && typeof document.removeEventListener === 'function') {
      document.removeEventListener('keydown', scenePopoverKeyHandler, true);
    }
    if (scenePopoverOutHandler && typeof document !== 'undefined' && document && typeof document.removeEventListener === 'function') {
      document.removeEventListener('pointerdown', scenePopoverOutHandler, true);
    }
    if (scenePopoverWinHandler && typeof window !== 'undefined' && window && typeof window.removeEventListener === 'function') {
      window.removeEventListener('resize', scenePopoverWinHandler);
      window.removeEventListener('blur', scenePopoverWinHandler);
    }
    scenePopoverKeyHandler = null;
    scenePopoverOutHandler = null;
    scenePopoverWinHandler = null;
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
    if (typeof I.ensureLaunchStyles === 'function') I.ensureLaunchStyles();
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

    /* Engine 0.6.0 quantized Scene Tempo / Meter (scene_set_tempo) */
    const scObj = (HX.S && Array.isArray(HX.S.scenes) && HX.S.scenes[idx]) || null;
    const bpmInp = doc.createElement('input');
    bpmInp.id = 'sceneTempoBpm'; bpmInp.type = 'number'; bpmInp.min = '20'; bpmInp.max = '999'; bpmInp.step = '0.5'; bpmInp.placeholder = 'Keep';
    if (scObj && typeof scObj.tempo === 'number' && isFinite(scObj.tempo) && scObj.tempo > 0) {
      bpmInp.value = String(scObj.tempo);
    }
    const meterInp = doc.createElement('input');
    meterInp.id = 'sceneTempoMeter'; meterInp.type = 'text'; meterInp.placeholder = '4/4'; meterInp.style.width = '54px';
    if (scObj && Array.isArray(scObj.meter) && scObj.meter.length >= 2) {
      meterInp.value = scObj.meter[0] + '/' + scObj.meter[1];
    } else if (scObj && scObj.timeSigNum && scObj.timeSigDen) {
      meterInp.value = scObj.timeSigNum + '/' + scObj.timeSigDen;
    }
    const sendSceneTempo = () => {
      const bpmVal = parseFloat(bpmInp.value);
      const mMatch = String(meterInp.value || '').trim().match(/^(\d{1,2})\s*\/\s*(1|2|4|8|16)$/);
      const bpm = isFinite(bpmVal) && bpmVal >= 20 && bpmVal <= 999 ? bpmVal : null;
      const num0 = mMatch ? parseInt(mMatch[1], 10) : null;
      const num = num0 != null && num0 >= 1 ? num0 : null;   // "0/4" matched the pattern and stored a zero-beat meter
      const den = num != null ? parseInt(mMatch[2], 10) : null;
      if (scObj) {
        if (bpm != null) scObj.tempo = bpm;
        if (num != null && den != null) scObj.meter = [num, den];
      }
      if (typeof HX.setSceneTempo === 'function' && (bpm != null || num != null)) {
        HX.setSceneTempo(idx, bpm, num, den);
      }
    };
    const clearTempoBtn = doc.createElement('button');
    clearTempoBtn.id = 'sceneTempoClear';
    clearTempoBtn.type = 'button';
    clearTempoBtn.className = 'btn sm';
    clearTempoBtn.textContent = 'Clear';
    clearTempoBtn.title = 'Clear scene tempo & time signature override';
    clearTempoBtn.addEventListener('click', () => {
      bpmInp.value = '';
      meterInp.value = '';
      if (scObj) {
        delete scObj.tempo;
        delete scObj.meter;
        delete scObj.timeSigNum;
        delete scObj.timeSigDen;
      }
      if (typeof HX.setSceneTempo === 'function') HX.setSceneTempo(idx, 0, 0, 0);
      if (HX.emit) HX.emit('scenes');
    });
    bpmInp.addEventListener('change', sendSceneTempo);
    meterInp.addEventListener('change', sendSceneTempo);
    mkRow('Scene BPM', bpmInp);
    mkRow('Scene Meter', meterInp);
    mkRow('Reset Tempo', clearTempoBtn);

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
    /* The popover is placed once from the anchor's rect: a window resize left it floating over the wrong scene,
       and leaving the app (window blur) left it open with its capture listeners still armed. */
    scenePopoverWinHandler = (ev) => {
      // blur also fires when focus moves into an <iframe>/devtools; only close for real window blur/resizes
      if (ev && ev.type === 'blur' && ev.target && typeof window !== 'undefined' && ev.target !== window) return;
      L.closeSceneFollowPopover(false);
    };
    if (typeof window !== 'undefined' && window && typeof window.addEventListener === 'function') {
      window.addEventListener('resize', scenePopoverWinHandler);
      window.addEventListener('blur', scenePopoverWinHandler);
    }
    if (typeof doc.body.appendChild === 'function') doc.body.appendChild(pop);
    else if (typeof doc.body.append === 'function') doc.body.append(pop);
    scenePopoverEl = pop;
    if (typeof enCb.focus === 'function') {
      try { enCb.focus(); } catch (_) {}
    }
    return pop;
  };
})();
