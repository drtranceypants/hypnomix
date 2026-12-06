/* HypnoMix · Session view: clip grid (tracks × scenes), launches quantised to the next bar.
   On the engine (cues.js): the tracks' real cue slots (cue_list), launched with cue_launch / scene_launch / cue_stop,
   filled by dragging a region from the strip under the grid (or an audio file) onto a slot (cue_set_clip).
   On the mock session: scenes from the arrangement's sections, launched locally. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const COL = 118, SCN = 176;
  let root, sgBar, scrollBox, grid, mix, strip, propsPanel, qbarEl = null, slotEls = {}, slotMeta = {}, colHeadEls = {}, statusRefs = {}, sceneEls = {}, navEls = {}, mixRefs = {}, engine = false;
  let playingSlotKeys = [], playingStatusTids = [];
  const slotPlayState = {};
  let colMinW = COL, fixedColW = false;
  const colTemplate = (n) => ('repeat(' + n + ', ' + colMinW + 'px) ' + SCN + 'px');
  /* the keyboard: the grid is one Tab stop (a roving tabindex: the cell last focused holds it): the slots, each row's
     scene at its right and the stop buttons under them. Arrows move as the grid looks (left / right between tracks,
     up / down between slots), Enter or Space is a click, Delete or Backspace is the slot's ×; moving onto a track's
     slot selects that track, so the strip under the grid shows its regions. A region chip (a button) is picked with
     Enter, then Enter on a slot puts it there (as a drop does; Esc lets go). cells[row][col] is the grid as shown;
     focusKey ('trackId:row', 'scene:row', 'stop:trackId', 'stop:all') survives a redraw. */
  let cells = [], focusKey = null, pick = null;
  const selectedSlots = new Set();
  let selSlotAnchor = null;
  const live = () => !!(HX.cues && HX.cues.available());
  const sceneNames = {};
  const selectOnLaunch = () => !(HX.settings && typeof HX.settings.get === 'function' && HX.settings.get('record_warp_launch', 'select_on_launch', true) === false);

  function findClipViewChain() {
    const dev = HX.$ && HX.$('#devices');
    return (dev && typeof dev.querySelector === 'function' && dev.querySelector('.dev-chain')) || null;
  }
  function openBottomClipView(forceExpand) {
    if (forceExpand) {
      const app = HX.$ && HX.$('#app');
      if (app && app.classList && app.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
    }
    if (S.ui && S.ui.bottom !== 'clip') {
      S.ui.bottom = 'clip';
      if (HX.emit) HX.emit('bottom');
    }
  }
  function dockPropsPanel() {
    if (!propsPanel) return;
    const devChain = findClipViewChain();
    if (devChain) {
      const show = !propsPanel.hidden && S.ui && S.ui.bottom === 'clip';
      if (show) {
        propsPanel.classList.add('cue-props-docked');
        if (propsPanel.parentNode !== devChain) devChain.append(propsPanel);
      } else {
        propsPanel.classList.remove('cue-props-docked');
        if (propsPanel.parentNode === devChain && typeof propsPanel.remove === 'function') propsPanel.remove();
      }
    } else {
      propsPanel.classList.remove('cue-props-docked');
      if (root && propsPanel.parentNode !== root) root.append(propsPanel);
    }
  }
  function scheduleDockProps() {
    dockPropsPanel();
    if (typeof Promise === 'function') Promise.resolve().then(dockPropsPanel);
  }
  function selectSlotCell(el, tid, row, clipId, opts) {
    const o = opts || {};
    const key = tid + ':' + row;
    if (o.modKey) {
      if (selectedSlots.has(key)) selectedSlots.delete(key);
      else selectedSlots.add(key);
      selSlotAnchor = { tid, row };
    } else if (o.shiftKey && selSlotAnchor) {
      const tracks = engine ? C().columns() : S.session.tracks.filter((t) => !(HX.groups && HX.groups.hidden && HX.groups.hidden(t)));
      const aCol = tracks.findIndex((t) => t.id === selSlotAnchor.tid);
      const bCol = tracks.findIndex((t) => t.id === tid);
      if (aCol >= 0 && bCol >= 0) {
        selectedSlots.clear();
        const c0 = Math.min(aCol, bCol), c1 = Math.max(aCol, bCol);
        const r0 = Math.min(selSlotAnchor.row, row), r1 = Math.max(selSlotAnchor.row, row);
        for (let rr = r0; rr <= r1; rr++) {
          for (let cc = c0; cc <= c1; cc++) {
            selectedSlots.add(tracks[cc].id + ':' + rr);
          }
        }
      } else {
        selectedSlots.clear();
        selectedSlots.add(key);
      }
    } else {
      selectedSlots.clear();
      selectedSlots.add(key);
      selSlotAnchor = { tid, row };
    }
    focusKey = key;
    rove();
    if (el && typeof el.focus === 'function') el.focus({ preventScroll: true });
    if (HX.select) HX.select(tid, clipId || null);
    if (o.openClipView && clipId) openBottomClipView(!!o.forceExpand);
  }

  /* ── Scene tempo & time signature headers (e.g. "Chorus 128 BPM 4/4") ── */
  HX.parseSceneHeader = function (name) {
    const str = String(name || '');
    let bpm = null, meter = null, num = null, den = null;
    const bm = str.match(/\b(\d+(?:\.\d+)?)\s*bpm\b/i);
    if (bm) {
      const v = parseFloat(bm[1]);
      if (isFinite(v) && v >= 20 && v <= 999) bpm = Math.round(v * 100) / 100;
    }
    const mm = str.match(/\b(\d{1,2})\s*\/\s*(1|2|4|8|16|32)\b/);
    if (mm) {
      const a = parseInt(mm[1], 10), b = parseInt(mm[2], 10);
      if (a >= 1 && a <= 32) { num = a; den = b; meter = a + '/' + b; }
    }
    return { bpm, meter, num, den };
  };

  HX.applySceneHeader = function (name) {
    const parsed = HX.parseSceneHeader(name);
    if (parsed.bpm != null) {
      if (HX.tempo && HX.tempo.setBpm) HX.tempo.setBpm(parsed.bpm);
      else if (S.session) {
        S.session.tempo = parsed.bpm;
        const el = HX.$ && HX.$('#tempo');
        if (el) el.textContent = parsed.bpm.toFixed(2);
      }
    }
    if (parsed.meter != null) {
      if (HX.tempo && HX.tempo.setMeter) HX.tempo.setMeter(parsed.meter);
      else if (S.session) {
        S.session.meter = [parsed.num, parsed.den];
        const el = HX.$ && HX.$('#timeSig');
        if (el) el.textContent = parsed.num + ' / ' + parsed.den;
      }
    }
    return parsed;
  };

  HX.renameScene = function (idx, nextName) {
    const trimmed = String(nextName || '').trim();
    if (!trimmed) return false;
    if (live()) {
      sceneNames[idx] = trimmed;
    } else if (S.scenes && S.scenes[idx]) {
      S.scenes[idx].name = trimmed;
    } else {
      return false;
    }
    render();
    return true;
  };

  function editSceneName(scnEl, idx, currentName) {
    if (scnEl.classList.contains('editing')) return;
    scnEl.classList.add('editing');
    const prevPos = scnEl.style ? scnEl.style.position : '';
    const compPos = typeof getComputedStyle === 'function' ? getComputedStyle(scnEl).position : '';
    const setRel = !!(scnEl.style && (!compPos || compPos === 'static'));
    if (setRel) scnEl.style.position = 'relative';
    const inp = h('input.scene-edit', {
      type: 'text', value: currentName, 'aria-label': 'Edit scene ' + (idx + 1) + ' name',
      style: {
        position: 'absolute',
        left: '4px',
        right: '4px',
        top: '2px',
        bottom: '2px',
        width: 'calc(100% - 8px)',
        height: 'calc(100% - 4px)',
        boxSizing: 'border-box',
        zIndex: '3',
      },
      onclick: (e) => e.stopPropagation(),
      onkeydown: (e) => {
        e.stopPropagation();
        if (e.key === 'Enter') { e.preventDefault(); finish(true); }
        else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
      },
      onblur: () => finish(true),
    });
    let done = false;
    const finish = (commit) => {
      if (done) return;
      done = true;
      const val = inp.value;
      scnEl.classList.remove('editing');
      if (setRel && scnEl.style) scnEl.style.position = prevPos;
      inp.remove();
      if (commit && val.trim() && val.trim() !== currentName) HX.renameScene(idx, val);
    };
    scnEl.append(inp);
    if (inp.focus) inp.focus();
    if (inp.select) inp.select();
  }

  HX.mountSession = function () {
    root = HX.$('#viewSession');
    root.innerHTML = '';
    grid = h('div.sg.sg-grid');
    mix = h('div.sg-mix');
    strip = h('div.cue-strip');
    propsPanel = h('div.cue-props', { role: 'region', 'aria-label': 'Selected cue slot settings' });
    propsPanel.hidden = true;
    const mixBounds = () => {
      const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
      const djHost = inDjHost();
      const sesH = (root && root.clientHeight) || 0;
      if (djHost) {
        const minH = 48;
        const maxH = sesH > 0 ? Math.max(56, Math.min(260, Math.floor(sesH - 110))) : 140;
        return [minH, Math.max(minH, maxH)];
      }
      const minH = Math.round(96 * Math.min(1.2, Math.max(0.95, sc)));
      const barH = (sgBar && sgBar.offsetHeight) || 34;
      const stripH = (strip && !strip.hidden && strip.offsetHeight) || 0;
      const minScenesH = 120;
      const maxH = sesH > 0 ? Math.max(minH + 24, Math.floor(sesH - barH - stripH - minScenesH)) : 420;
      return [minH, Math.max(minH, maxH)];
    };
    const applyMixHeight = (rawH, save) => {
      if (!root || !root.style || !root.style.setProperty) return null;
      const [minH, maxH] = mixBounds();
      const nextH = HX.clamp(Math.round(rawH), minH, maxH);
      root.style.setProperty('--sg-mix-h', nextH + 'px');
      if (save && HX.prefs) HX.prefs.set('sesMixH', nextH);
      return nextH;
    };
    const reclampMixHeight = () => {
      if (!root || !root.style || !mix || root.classList.contains('sg-hide-mix')) return;
      const djHost = inDjHost();
      const saved = HX.prefs ? HX.prefs.get('sesMixH', null) : null;
      const curProp = root.style.getPropertyValue ? parseFloat(root.style.getPropertyValue('--sg-mix-h')) : NaN;
      if (djHost) {
        if (Number.isFinite(curProp) && curProp > 0) applyMixHeight(curProp, false);
        else if (root.style.removeProperty) root.style.removeProperty('--sg-mix-h');
        return;
      }
      const cur = Number.isFinite(curProp) && curProp > 0 ? curProp : (saved != null ? Number(saved) : NaN);
      if (Number.isFinite(cur) && cur > 0) {
        applyMixHeight(cur, false);
      } else if (mix.getBoundingClientRect) {
        const [, maxH] = mixBounds();
        const curH = mix.getBoundingClientRect().height || 0;
        if (curH > maxH) applyMixHeight(maxH, false);
      }
    };
    const syncMixScrollbar = () => {
      if (!mix || !scrollBox || !mix.style) return;
      const sbW = Math.max(0, (scrollBox.offsetWidth || 0) - (scrollBox.clientWidth || 0));
      mix.style.paddingRight = sbW > 0 ? sbW + 'px' : '';
    };
    const savedMixH = HX.prefs ? HX.prefs.get('sesMixH', null) : null;
    if (savedMixH && savedMixH >= 72 && savedMixH <= 260 && !inDjHost()) {
      applyMixHeight(savedMixH, false);
    }
    /* plain keys stay in the panel (Space, Enter and the arrows answer its controls, not the transport); Escape and
       the app's ⌘ / Ctrl shortcuts (save, views, assistant) still reach the page */
    propsPanel.addEventListener('keydown', (e) => { if (e.key !== 'Escape' && !e.metaKey && !e.ctrlKey) e.stopPropagation(); });
    grid.setAttribute('role', 'group');
    grid.setAttribute('aria-label', 'Clip slots: arrow keys move, Enter or Space launches, Delete clears');
    grid.addEventListener('keydown', slotKey);
    grid.addEventListener('focusin', (e) => { const el = e.target.closest && e.target.closest('.cell-k'); if (el && el.dataset.key) { focusKey = el.dataset.key; rove(); } });
    qbarEl = HX.launch && HX.launch.mountGlobalBar ? HX.launch.mountGlobalBar() : null;
    const MIN_SES_COL_W = 64;
    const savedColW = HX.prefs ? HX.prefs.get('sesColW', null) : null;
    fixedColW = !!(savedColW && savedColW >= MIN_SES_COL_W && savedColW <= 320);
    colMinW = fixedColW ? Math.max(MIN_SES_COL_W, Math.round(savedColW)) : COL;
    if (root.style && root.style.setProperty) root.style.setProperty('--sg-col-w', colMinW + 'px');
    root.classList.toggle('fixed-w', fixedColW);
    const sesWidthVal = h('span.hx-width-val', null, colMinW + 'px');
    const fitTrackWidth = () => {
      const tracks = engine ? C().columns() : S.session.tracks;
      const n = Math.max(1, (tracks && tracks.length) || 1);
      const avail = (scrollBox && scrollBox.clientWidth) || (root && root.clientWidth) || 0;
      if (avail <= SCN + MIN_SES_COL_W) return MIN_SES_COL_W;
      return Math.max(MIN_SES_COL_W, Math.min(220, Math.floor((avail - SCN) / n)));
    };
    const syncFitSlider = () => {
      if (fixedColW) return;
      const fw = fitTrackWidth();
      colMinW = fw;
      if (root.style && root.style.setProperty) root.style.setProperty('--sg-col-w', fw + 'px');
      const tracks = engine ? C().columns() : S.session.tracks;
      if (grid && tracks) grid.style.gridTemplateColumns = colTemplate(tracks.length);
      sesWidthSlider.value = String(fw);
      sesWidthVal.textContent = fw + 'px';
    };
    const applyColW = (w, save, useFixed) => {
      fixedColW = !!useFixed;
      colMinW = fixedColW
        ? Math.max(MIN_SES_COL_W, Math.min(320, Math.round(w) || COL))
        : fitTrackWidth();
      root.classList.toggle('fixed-w', fixedColW);
      if (root.style && root.style.setProperty) root.style.setProperty('--sg-col-w', colMinW + 'px');
      const tracks = engine ? C().columns() : S.session.tracks;
      if (grid && tracks) grid.style.gridTemplateColumns = colTemplate(tracks.length);
      sesWidthSlider.value = String(colMinW);
      sesWidthVal.textContent = colMinW + 'px';
      syncMixScrollbar();
      if (save && HX.prefs) HX.prefs.set('sesColW', fixedColW ? colMinW : null);
    };
    const resetSesWidth = () => { applyColW(fitTrackWidth(), false, false); if (HX.prefs) HX.prefs.set('sesColW', null); };
    const fitSceneRows = () => {
      if (!grid || !scrollBox || !scrollBox.clientHeight) return;
      const availH = scrollBox.clientHeight;
      if (availH < 40) return;
      const djHost = inDjHost();
      const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
      const hdrEl = grid.querySelector && grid.querySelector('.col-h');
      const stpEl = grid.querySelector && grid.querySelector('.stoprow');
      const hdrH = (hdrEl && hdrEl.offsetHeight) || (djHost ? 20 : 24);
      const stpH = (stpEl && stpEl.offsetHeight) || (djHost ? 18 : 22);
      const domScenes = grid.querySelectorAll ? grid.querySelectorAll('.scene').length : 0;
      const fallbackScenes = engine ? Math.max(djHost ? 4 : 1, (C() && C().rows) || 1) : Math.max(djHost ? 4 : 1, (S.scenes && S.scenes.length) || 1);
      const sceneCount = Math.max(djHost ? 4 : 1, domScenes || fallbackScenes);
      const gaps = sceneCount + 1;
      const minRowH = djHost ? 20 : Math.round(24 * Math.min(1.35, Math.max(0.95, sc)));
      const maxRowH = djHost ? 68 : 140;
      const rawRowH = Math.floor((availH - hdrH - stpH - gaps - 1) / sceneCount);
      const rowH = HX.clamp(rawRowH, minRowH, maxRowH);
      if (grid.style && grid.style.setProperty) {
        grid.style.setProperty('--sg-row-h', rowH + 'px');
        grid.style.gridTemplateRows = hdrH + 'px repeat(' + sceneCount + ', ' + rowH + 'px) ' + stpH + 'px';
      }
      if (djHost && scrollBox.scrollTop > 0) scrollBox.scrollTop = 0;
      syncMixScrollbar();
    };
    HX.fitSession = function (opts) {
      const auto = !!(opts && opts.auto);
      reclampMixHeight();
      if (!auto || !fixedColW) resetSesWidth();
      else syncFitSlider();
      fitSceneRows();
      syncMixScrollbar();
    };
    const sesWidthSlider = h('input.hx-width-slider#sesWidthSlider', {
      type: 'range', min: String(MIN_SES_COL_W), max: '320', step: '2', value: String(colMinW),
      'aria-label': 'Session track width',
      title: 'Drag to narrow or widen Session track columns (64px–320px) · double-click or click Fit to fill window',
      'data-info': 'Narrow or widen Session View columns (84px–320px) · double-click or click Fit to fill window',
      oninput: (e) => applyColW(parseInt(e.target.value, 10), true, true),
      ondblclick: () => HX.fitSession(),
    });
    const sesWidthFitBtn = h('button.hx-width-fit#sesWidthFitBtn', {
      type: 'button',
      'aria-label': 'Fit all Session tracks and scenes to window',
      'data-info': 'Fit all Session track columns and scene rows cleanly into view',
      onclick: (e) => { e.preventDefault(); e.stopPropagation(); HX.fitSession(); },
    }, 'Fit');
    let showSesMix = HX.prefs ? HX.prefs.get('sesShowMix', true) !== false : true;
    let showSesKnobs = HX.prefs ? HX.prefs.get('sesShowKnobs', true) !== false : true;
    let showSesRegions = HX.prefs ? HX.prefs.get('sesShowRegions', false) === true : false;
    root.classList.toggle('sg-hide-mix', !showSesMix);
    root.classList.toggle('sg-hide-knobs', !showSesKnobs);
    root.dataset.showRegions = showSesRegions ? '1' : '0';
    const sesMixBtn = h('button.btn.ghost.sg-bar-btn.mx-sec-btn' + (showSesMix ? '.on' : ''), {
      type: 'button', 'aria-pressed': String(showSesMix),
      title: 'Show or hide the bottom Session mixer strip',
      'data-info': 'Show/hide the Session View bottom mixer strip',
      onclick: () => {
        showSesMix = !showSesMix;
        root.classList.toggle('sg-hide-mix', !showSesMix);
        sesMixBtn.classList.toggle('on', showSesMix); sesMixBtn.setAttribute('aria-pressed', String(showSesMix));
        HX.prefs && HX.prefs.set('sesShowMix', showSesMix);
      },
    }, 'Mixer');
    const sesKnobsBtn = h('button.btn.ghost.sg-bar-btn.mx-sec-btn' + (showSesKnobs ? '.on' : ''), {
      type: 'button', 'aria-pressed': String(showSesKnobs),
      title: 'Show or hide Reverb / Delay / Pan knobs in Session mixer',
      'data-info': 'Show/hide Rev / Dly / Pan knobs in the Session footer',
      onclick: () => {
        showSesKnobs = !showSesKnobs;
        root.classList.toggle('sg-hide-knobs', !showSesKnobs);
        sesKnobsBtn.classList.toggle('on', showSesKnobs); sesKnobsBtn.setAttribute('aria-pressed', String(showSesKnobs));
        HX.prefs && HX.prefs.set('sesShowKnobs', showSesKnobs);
      },
    }, 'Sends');
    const sesRegionsBtn = h('button.btn.ghost.sg-bar-btn.mx-sec-btn' + (showSesRegions ? '.on' : ''), {
      type: 'button', 'aria-pressed': String(showSesRegions),
      title: 'Show or hide the track Regions tray (off by default so mini-faders expand cleanly)',
      'data-info': 'Show/hide the selected track Regions tray in Session View',
      onclick: () => {
        showSesRegions = !showSesRegions;
        root.dataset.showRegions = showSesRegions ? '1' : '0';
        sesRegionsBtn.classList.toggle('on', showSesRegions);
        sesRegionsBtn.setAttribute('aria-pressed', String(showSesRegions));
        HX.prefs && HX.prefs.set('sesShowRegions', showSesRegions);
        if (strip) strip.hidden = !engine || inDjHost() || !showSesRegions;
        reclampMixHeight();
        renderStrip();
      },
    }, 'Regions');
    const sesClearSolo = h('button.btn.ghost.sg-bar-btn.mx-solo-clr#sesClearSolo', {
      type: 'button', title: 'Clear all soloed tracks', 'data-info': 'Clear Solo on all channels',
      onclick: () => HX.clearAllSolos && HX.clearAllSolos(),
    }, 'Clear Solo');
    const sesUnmuteAll = h('button.btn.ghost.sg-bar-btn.mx-mute-clr#sesUnmuteAll', {
      type: 'button', title: 'Unmute all muted tracks', 'data-info': 'Unmute all muted channels',
      onclick: () => HX.unmuteAll && HX.unmuteAll(),
    }, 'Unmute All');
    const sesAddTrkBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', title: 'Add a new track column', 'data-info': 'Insert a new Audio track column',
      onclick: () => HX.addTrack && HX.addTrack('audio'),
    }, '+ Track');
    const captureSceneBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', title: 'Capture currently playing clips into a new scene row',
      'data-info': 'Capture and Insert Scene from currently playing clips',
      onclick: () => {
        if (engine) { HX.toast && HX.toast('Capture Scene works in Demo mode only for now: with the engine on, scene rows follow its cue slots.', 3600); return; }
        if (!S.scenes) return;
        const slots = S.session.tracks.map((t, ti) => {
          const L = S.launched && S.launched[t.id];
          const src = L && S.scenes[L.scene] && S.scenes[L.scene].slots[ti];
          return src ? Object.assign({}, src) : null;
        });
        S.scenes.push({ name: 'Captured ' + (S.scenes.length + 1), len: 16, slots });
        render();
        HX.toast && HX.toast('Captured playing clips into new scene', 2200);
      },
    }, 'Capture Scene');
    const addSceneBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', 'data-info': 'Insert a new empty scene row at the bottom of Session View',
      onclick: () => {
        if (engine) { HX.toast && HX.toast('+ Scene works in Demo mode only for now: with the engine on, scene rows follow its cue slots (a row opens below the last filled one).', 3600); return; }
        if (!S.scenes) return;
        S.scenes.push({ name: 'Scene ' + (S.scenes.length + 1), len: 16, slots: S.session.tracks.map(() => null) });
        render();
      },
    }, '+ Scene');
    function bestClipForSection(clips, sec) {
      if (!Array.isArray(clips) || !clips.length || !sec) return null;
      const sStart = Number(sec.start) || 0;
      const sEnd = Number(sec.end != null ? sec.end : (sStart + (Number(sec.len) || 16)));
      const minOv = Math.min(0.5, Math.max(0.05, (sEnd - sStart) * 0.05));
      let best = null, bestOv = 0;
      for (let i = 0; i < clips.length; i++) {
        const c = clips[i];
        if (!c || c.muted) continue;
        const cStart = Number(c.start) || 0;
        const cEnd = cStart + Math.max(0.25, Number(c.len) || 4);
        const ov = Math.min(cEnd, sEnd) - Math.max(cStart, sStart);
        if (ov >= minOv && ov > bestOv) { best = c; bestOv = ov; }
      }
      if (best) return best;
      for (let i = 0; i < clips.length; i++) {
        const c = clips[i];
        if (!c) continue;
        const cStart = Number(c.start) || 0;
        const cEnd = cStart + Math.max(0.25, Number(c.len) || 4);
        const ov = Math.min(cEnd, sEnd) - Math.max(cStart, sStart);
        if (ov >= minOv && ov > bestOv) { best = c; bestOv = ov; }
      }
      return best;
    }
    function clipSectionHint(name) {
      const s = String(name || '').trim().toLowerCase();
      if (!s) return null;
      if (/\bpre[\s_-]*chor(?:us)?\b|\bpre[\s_-]*drop\b|\bbuild(?:[\s_-]*up)?\b|\briser\b/.test(s)) return 'Pre-Chorus';
      if (/\bpost[\s_-]*chor(?:us)?\b|\bpost[\s_-]*drop\b/.test(s)) return 'Post-Chorus';
      if (/\bchor(?:us)?\b|\bhook\b|\bdrop\b|\brefrain\b/.test(s)) return 'Chorus';
      if (/\bintro\b/.test(s)) return 'Intro';
      if (/\boutro\b|\bending\b/.test(s)) return 'Outro';
      if (/\bbridge\b|\bbreak(?:down)?\b|\bmiddle\s*8\b|\binterlude\b|\bsolo\b/.test(s)) return 'Bridge';
      if (/\bverse\b|\bv[1-9]\b/.test(s)) return 'Verse';
      return null;
    }
    function normClipKey(name) {
      return String(name || '').trim().toLowerCase().replace(/\s+/g, ' ');
    }
    function autoDetectSongSections(session, maxRows) {
      if (!session || !Array.isArray(session.tracks)) return [];
      const cap = Math.max(2, Math.min(16, Number(maxRows) || 16));
      const allWithClips = session.tracks.filter((t) => t && !t.isMaster && !t.isReturn && Array.isArray(t.clips) && t.clips.length > 0);
      if (!allWithClips.length) return [];
      const unmutedTracks = allWithClips.filter((t) => !t.mute);
      const tracks = unmutedTracks.length ? unmutedTracks : allWithClips;
      let minStart = Infinity, maxEnd = 0;
      tracks.forEach((t) => t.clips.forEach((c) => {
        if (!c || c.muted) return;
        const st = Number(c.start) || 0;
        const en = st + Math.max(0.25, Number(c.len) || 4);
        if (st < minStart) minStart = st;
        if (en > maxEnd) maxEnd = en;
      }));
      if (!Number.isFinite(minStart) || maxEnd <= minStart) {
        tracks.forEach((t) => t.clips.forEach((c) => {
          if (!c) return;
          const st = Number(c.start) || 0;
          const en = st + Math.max(0.25, Number(c.len) || 4);
          if (st < minStart) minStart = st;
          if (en > maxEnd) maxEnd = en;
        }));
      }
      if (!Number.isFinite(minStart) || maxEnd <= minStart) return [];
      const totalBeats = maxEnd - minStart;
      // Separate segmented tracks from full-song single-stem tracks so full-song stems don't hide boundaries
      const segTracks = tracks.filter((t) => {
        const activeClips = t.clips.filter((c) => c && !c.muted);
        const list = activeClips.length ? activeClips : t.clips;
        if (list.length > 1) return true;
        const c = list[0];
        return c && (Number(c.len) || 0) < totalBeats * 0.8;
      });
      const analTracks = segTracks.length ? segTracks : tracks;
      // Measure how many distinct clip names each track uses so tracks that change patterns carry higher weight
      const trackDistinctNames = analTracks.map((t) => {
        const s = new Set();
        (t.clips || []).forEach((c) => { if (c && !c.muted) s.add(normClipKey(c.name || t.name)); });
        return s.size;
      });
      const stepBeats = totalBeats >= 96 ? 16 : 8;
      const gridStart = Math.floor(minStart / stepBeats) * stepBeats;
      const markers = Array.isArray(session.markers) ? session.markers : [];
      const blocks = [];
      for (let b = gridStart; b < maxEnd - 0.5; b += stepBeats) {
        const bEnd = Math.min(maxEnd, b + stepBeats);
        const secWin = { start: b, end: bEnd };
        const activeSet = new Set();
        const clipMap = {};
        let hint = null, hintStarts = false, startsHere = 0;
        for (let m = 0; m < markers.length; m++) {
          const mk = markers[m];
          if (mk && Math.abs((Number(mk.beat ?? mk.pos ?? 0)) - b) <= 1.5) {
            const mh = clipSectionHint(mk.name || mk.label);
            if (mh) { hint = mh; hintStarts = true; break; }
          }
        }
        for (let ti = 0; ti < analTracks.length; ti++) {
          const t = analTracks[ti];
          const best = bestClipForSection(t.clips, secWin);
          if (!best) continue;
          activeSet.add(ti);
          clipMap[ti] = normClipKey(best.name || t.name);
          const cStart = Number(best.start) || 0;
          const isStart = Math.abs(cStart - b) <= 1.5;
          if (isStart) startsHere += 1;
          const hLabel = clipSectionHint(best.name);
          if (hLabel && (!hint || (isStart && !hintStarts))) {
            hint = hLabel;
            if (isStart) hintStarts = true;
          }
        }
        if (activeSet.size > 0) {
          blocks.push({ start: b, end: bEnd, activeSet, clipMap, hint, hintStarts, startsHere, energy: activeSet.size });
        }
      }
      if (!blocks.length) return [];

      function blockSim(a, b) {
        let interW = 0, unionW = 0, sameNameW = 0, sharedNameW = 0;
        const seen = new Set();
        a.activeSet.forEach((k) => {
          seen.add(k);
          const w = trackDistinctNames[k] > 1 ? 2.5 : 1.0;
          if (b.activeSet.has(k)) {
            interW += w;
            const nw = trackDistinctNames[k] > 1 ? 2.5 : 0.25;
            sharedNameW += nw;
            if (a.clipMap[k] && b.clipMap[k] && a.clipMap[k] === b.clipMap[k]) sameNameW += nw;
          }
        });
        b.activeSet.forEach((k) => seen.add(k));
        seen.forEach((k) => { unionW += (trackDistinctNames[k] > 1 ? 2.5 : 1.0); });
        if (!unionW) return 0;
        const jacc = interW / unionW;
        const nameRatio = sharedNameW > 0 ? (sameNameW / sharedNameW) : 0;
        return 0.45 * jacc + 0.55 * nameRatio;
      }
      function clipChangeRatio(a, b) {
        let shared = 0, changed = 0;
        a.activeSet.forEach((k) => {
          if (b.activeSet.has(k)) {
            const w = trackDistinctNames[k] > 1 ? 2.5 : 0.5;
            shared += w;
            if (a.clipMap[k] !== b.clipMap[k]) changed += w;
          }
        });
        return shared ? (changed / shared) : 1;
      }

      // 1. Merge adjacent similar blocks into musical sections
      const maxPhraseBeats = totalBeats >= 384 ? 64 : 32;
      const sections = [];
      for (let i = 0; i < blocks.length; i++) {
        const blk = blocks[i];
        const prev = sections[sections.length - 1];
        if (!prev) {
          sections.push({ start: blk.start, end: blk.end, blocks: [blk], hint: blk.hint, energy: blk.energy });
          continue;
        }
        const lastBlk = prev.blocks[prev.blocks.length - 1];
        const hintConflict = (blk.hint !== prev.hint) && (blk.hint || prev.hint);
        const sim = blockSim(lastBlk, blk);
        const chg = clipChangeRatio(lastBlk, blk);
        const lenAfter = blk.end - prev.start;
        const strongBoundary = blk.startsHere >= Math.max(3, Math.ceil(analTracks.length * 0.35)) && chg >= 0.25;
        const canMerge = !hintConflict && !strongBoundary && sim >= 0.78 && chg < 0.35 && lenAfter <= maxPhraseBeats;
        if (canMerge) {
          prev.end = blk.end;
          prev.blocks.push(blk);
          prev.energy = Math.max(prev.energy, blk.energy);
          if (!prev.hint && blk.hint) prev.hint = blk.hint;
        } else {
          sections.push({ start: blk.start, end: blk.end, blocks: [blk], hint: blk.hint, energy: blk.energy });
        }
      }

      // Compute representative fingerprint for each section
      function summarizeSection(sec) {
        const freq = {};
        const nameVotes = {};
        sec.blocks.forEach((blk) => {
          blk.activeSet.forEach((k) => {
            freq[k] = (freq[k] || 0) + 1;
            const nm = blk.clipMap[k];
            if (nm) {
              if (!nameVotes[k]) nameVotes[k] = {};
              nameVotes[k][nm] = (nameVotes[k][nm] || 0) + 1;
            }
          });
        });
        const activeSet = new Set();
        const clipMap = {};
        const thresh = Math.max(1, Math.ceil(sec.blocks.length * 0.5));
        Object.keys(freq).forEach((k) => {
          if (freq[k] >= thresh) {
            const ki = Number(k);
            activeSet.add(ki);
            const votes = nameVotes[k] || {};
            let bestNm = '', bestCnt = 0;
            Object.keys(votes).forEach((nm) => { if (votes[nm] > bestCnt) { bestNm = nm; bestCnt = votes[nm]; } });
            clipMap[ki] = bestNm;
          }
        });
        sec.activeSet = activeSet;
        sec.clipMap = clipMap;
        sec.energy = sec.blocks.reduce((acc, blk) => acc + blk.energy, 0) / Math.max(1, sec.blocks.length);
      }
      sections.forEach(summarizeSection);

      // 2. If more sections than cap (16), merge the most similar adjacent pair iteratively so the whole song is covered
      while (sections.length > cap) {
        let bestIdx = -1, bestScore = -1;
        for (let i = 0; i < sections.length - 1; i++) {
          const a = sections[i], b = sections[i + 1];
          const conflictPenalty = ((a.hint !== b.hint) && (a.hint || b.hint)) ? -1 : 0;
          const sc = blockSim(a, b) + conflictPenalty;
          if (sc > bestScore) { bestScore = sc; bestIdx = i; }
        }
        if (bestIdx < 0) break;
        const a = sections[bestIdx], b = sections[bestIdx + 1];
        a.end = b.end;
        a.blocks = a.blocks.concat(b.blocks);
        if (!a.hint && b.hint) a.hint = b.hint;
        summarizeSection(a);
        sections.splice(bestIdx + 1, 1);
      }

      // 3. Cluster repeating sections across the entire song (never mix explicit-hint sections with unlabeled ones)
      const clusters = [];
      for (let i = 0; i < sections.length; i++) {
        const sec = sections[i];
        let matched = -1, bestSim = 0;
        for (let ci = 0; ci < clusters.length; ci++) {
          const rep = sections[clusters[ci].members[0]];
          if (sec.hint || rep.hint) {
            if (sec.hint && rep.hint && sec.hint === rep.hint) { matched = ci; bestSim = 1; break; }
            continue;
          }
          const sim = blockSim(rep, sec);
          if (sim >= 0.68 && sim > bestSim) { matched = ci; bestSim = sim; }
        }
        if (matched >= 0) {
          clusters[matched].members.push(i);
          if (!clusters[matched].label && sec.hint) clusters[matched].label = sec.hint;
          sec.cluster = matched;
        } else {
          const cid = clusters.length;
          clusters.push({ id: cid, members: [i], label: sec.hint || null });
          sec.cluster = cid;
        }
      }
      // Compute average energy per cluster
      clusters.forEach((cl) => {
        cl.avgEnergy = cl.members.reduce((acc, idx) => acc + sections[idx].energy, 0) / Math.max(1, cl.members.length);
      });
      const peakEnergy = Math.max(...sections.map((s) => s.energy), 1);

      // 4. Deduplicate repeating clusters into unique loopable scenes named Scene 1, Scene 2, ...
      const picked = clusters.map((cl) => {
        const bestSi = cl.members.reduce((best, idx) => {
          const curLen = sections[idx].end - sections[idx].start;
          const bestLen = sections[best].end - sections[best].start;
          const curClean = (curLen === 16 || curLen === 32) ? 1 : 0;
          const bestClean = (bestLen === 16 || bestLen === 32) ? 1 : 0;
          if (curClean !== bestClean) return curClean > bestClean ? idx : best;
          if (sections[idx].energy !== sections[best].energy) return sections[idx].energy > sections[best].energy ? idx : best;
          return idx < best ? idx : best;
        }, cl.members[0]);
        const sec = sections[bestSi];
        return { start: sec.start, end: sec.end, len: sec.end - sec.start, repeats: cl.members.length, loopable: true };
      });
      picked.sort((a, b) => a.start - b.start);
      return picked.slice(0, cap).map((sec, i) => ({
        name: `Scene ${i + 1}`,
        start: sec.start,
        end: sec.end,
        len: sec.len,
        bars: Math.max(2, Math.round(sec.len / 4)),
        repeats: sec.repeats,
        loopable: true,
      }));
    }
    HX.autoDetectSongSections = autoDetectSongSections;
    HX.bestClipForSection = bestClipForSection;
    /* Clear every filled cue slot first so scenes from an earlier run never linger */
    async function clearCueSlots() {
      const clearJobs = [];
      const curTracks = (C() && C().tracks) || {};
      Object.keys(curTracks).forEach((tid) => {
        const slots = (curTracks[tid] && curTracks[tid].slots) || {};
        Object.keys(slots).forEach((rk) => {
          const sl = slots[rk];
          if (sl && !sl.empty) clearJobs.push({ tid, ri: Number(rk) });
        });
      });
      if (!clearJobs.length) return 0;
      let ci = 0;
      const clearWorker = async () => {
        while (ci < clearJobs.length) {
          const j = clearJobs[ci++];
          try { await HX.cueSetClip(j.tid, j.ri, { clear: true }); } catch (_) {}
        }
      };
      await Promise.all(Array.from({ length: Math.min(4, clearJobs.length) }, clearWorker));
      return clearJobs.length;
    }
    /* filled cue slots right now (Auto Scenes replaces them, so it asks first) */
    function filledSlotCount() {
      let n = 0;
      const curTracks = (C() && C().tracks) || {};
      Object.values(curTracks).forEach((t) => Object.values((t && t.slots) || {}).forEach((sl) => { if (sl && !sl.empty) n += 1; }));
      return n;
    }
    /* /api/daw/auto-scenes-slice: scenes + arrangement_order + sample-accurate sliced clips (one WAV per track per scene,
       every clip of a scene exactly bars*4 beats). {res} when it has clips, else {error} (said in the toast; the run
       then falls back to the arrangement's own regions). */
    async function fetchSlicedScenes(maxScenes, tempo) {
      if (!(HX.api && HX.api.inApp)) return { error: '' };
      try {
        const res = await HX.api.post('/api/daw/auto-scenes-slice', { max_scenes: maxScenes, tempo }, { timeoutMs: 600000 });
        if (res && Array.isArray(res.scenes) && res.scenes.length && Array.isArray(res.clips) && res.clips.length) return { res };
        return { error: (res && res.error) || 'no audio to slice in this session' };
      } catch (e) {
        return { error: (e && e.body && e.body.error) || (e && e.message) || 'slicing failed' };
      }
    }
    /* MIDI tracks are not rendered to audio: each scene gets the track's own region that best covers that section
       (short regions only: a long MIDI region can overflow the engine's clip buffer) */
    function midiRegionJobs(s, scenes) {
      const jobs = [];
      (s.tracks || []).forEach((t) => {
        if (!t || t.kind !== 'midi' || t.isMaster || t.isReturn || t.mute || !Array.isArray(t.clips) || !t.clips.length) return;
        scenes.forEach((sc, i) => {
          const idx = Number.isFinite(Number(sc.index)) ? Number(sc.index) : i;
          const sec = { start: Number(sc.start) || 0, end: sc.end != null ? Number(sc.end) : (Number(sc.start) || 0) + (Number(sc.len) || 16) };
          const m = bestClipForSection(t.clips, sec);
          if (m && m.id && (Number(m.len) || 0) <= 64) jobs.push({ tid: t.id, slot: idx, regionId: m.id });
        });
      });
      return jobs;
    }
    async function loadSlicedScenes(res, s, onProgress) {
      const scenes = res.scenes.slice(0, 16);
      // 1. clear old slots, 2. name the scene rows, 3. remember the arrangement order + per-scene lengths
      await clearCueSlots();
      Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
      const beatsByScene = {};
      scenes.forEach((sc, i) => {
        const idx = Number.isFinite(Number(sc.index)) ? Number(sc.index) : i;
        sceneNames[idx] = sc.label || sc.name || `Scene ${idx + 1}`;
        const b = Number(sc.beats) || (Number(sc.bars) > 0 ? Number(sc.bars) * 4 : 0) || Number(sc.len) || 0;
        if (b > 0) beatsByScene[idx] = b;
      });
      S.sceneBeats = beatsByScene;
      if (HX.autoSwitch) HX.autoSwitch.setOrder(res.arrangement_order);
      else S.arrangementOrder = Array.isArray(res.arrangement_order) ? res.arrangement_order.map((e) => (e && typeof e === 'object' ? e.scene_index : e)) : null;
      s.sections = scenes.slice();
      if (C()) C().rows = Math.max(8, Math.min(16, scenes.length));
      // 4. load every slice with its launch settings in the same cue_set_clip call
      const jobs = [];
      let skipped = 0;
      for (const c of res.clips) {
        const slot = Number.isFinite(Number(c.slot)) ? Number(c.slot) : Number(c.scene_index);
        const file = c.file || c.path;
        const wantId = c.track_id != null ? String(c.track_id) : c.trackId != null ? String(c.trackId) : '';
        const wantName = String(c.track_name || '').toLowerCase();
        const t = s.tracks.find((x) => x && wantId && String(x.id) === wantId) || s.tracks.find((x) => x && wantName && String(x.name || '').toLowerCase() === wantName);
        const tid = t ? t.id : wantId;
        if (!tid || !file || !Number.isFinite(slot) || slot < 0 || slot > 15) { skipped += 1; continue; }
        jobs.push({ tid, slot, file, beats: Number(c.beats) || beatsByScene[slot], name: c.name });
      }
      midiRegionJobs(s, scenes).forEach((j) => { if (j.slot <= 15) jobs.push(j); });
      let done = 0, cursor = 0, filled = 0;
      const tracksFilled = new Set();
      async function worker() {
        while (cursor < jobs.length) {
          const j = jobs[cursor++];
          try {
            const props = { launch_style: 'oneshot', follow_action: 'again', quantize: 'bar' };
            if (j.beats > 0) props.beats = j.beats;
            if (j.name) props.name = j.name;
            await HX.cueSetClip(j.tid, j.slot, j.regionId ? { regionId: j.regionId, props } : { file: j.file, props });
            filled += 1; tracksFilled.add(j.tid);
          } catch (_) { skipped += 1; }
          done += 1;
          if (onProgress) onProgress(done, jobs.length);
        }
      }
      await Promise.all(Array.from({ length: Math.min(4, Math.max(1, jobs.length)) }, worker));
      // 5. rename the scene rows on the engine
      if (HX.mcp && HX.mcp.has && HX.mcp.has('scene/rename')) {
        for (const idx of Object.keys(sceneNames)) {
          try { await HX.mcp.call('scene/rename', { index: Number(idx), name: sceneNames[idx] }); } catch (_) {}
        }
      }
      if (C() && C().kick) C().kick();
      return { scenes: scenes.length, filled, tracks: tracksFilled.size, skipped };
    }
    const fillFromSongBtn = h('button.btn.ghost.sg-bar-btn.sg-auto-scenes-btn', {
      type: 'button',
      title: 'Study the song (audio, vocals, repeating sections) and create unique loopable Scene 1, Scene 2… across every track with clips',
      'data-info': 'Auto-detect unique song sections and populate loopable Session scenes for every track with clips',
      onclick: () => HX.autoScenesRun(),
    }, '✦ Auto Scenes');
    let autoScenesBusy = false;
    HX.autoScenesRun = async () => {
      if (autoScenesBusy) return;
      {
        const s = S.session;
        if (!s || !s.tracks || !s.tracks.length) { HX.toast && HX.toast('Auto Scenes: open a song with clips first', 3200); return; }
        const maxRows = 12;
        const tracksWithClips = s.tracks.filter((t) => t && !t.isMaster && !t.isReturn && Array.isArray(t.clips) && t.clips.length > 0);
        if (engine && typeof HX.cueSetClip === 'function') {
          if (HX.editBlocked && HX.editBlocked()) { HX.toast && HX.toast('Auto Scenes: ' + HX.editBlocked(), 3600); return; }
          const already = filledSlotCount();
          if (already && HX.confirm) {
            const ok = await HX.confirm('Replace the Session clips?', 'Auto Scenes clears the ' + already + ' filled clip slot' + (already === 1 ? '' : 's')
              + ' and fills new scenes from the song. Your Arrangement and its recordings are not changed.', 'Replace');
            if (!ok) return;
          }
          autoScenesBusy = true;
          fillFromSongBtn.disabled = true;
          fillFromSongBtn.textContent = 'Listening…';
          let filled = 0;
          const tracksFilled = new Set();
          try {
            // 0. Sample-accurate sliced scenes (same bar length on every track) when the backend can slice the session
            const sliced = await fetchSlicedScenes(maxRows, s.tempo || 120);
            if (sliced.res) {
              const r = await loadSlicedScenes(sliced.res, s, (d, n) => { fillFromSongBtn.textContent = `Filling ${d}/${n}…`; });
              const stale = sliced.res.unsaved ? ' · sliced from the last save: save and run again to include newer edits' : '';
              HX.toast && HX.toast(`Created ${r.scenes} scenes from the song's audio · ${r.filled} clips across ${r.tracks} tracks` + (r.skipped ? ` (${r.skipped} skipped)` : '') + stale, stale ? 6500 : 4000);
              return;
            }
            const sliceWhy = sliced.error || '';
            fillFromSongBtn.textContent = 'Scanning…';
            // 1. Detect unique loopable scenes via backend audio+vocal+arrangement scanner (fallback to local JS)
            let secs = [];
            let analyzedAudio = false;
            if (HX.api && HX.api.inApp) {
              try {
                const res = await HX.api.post('/api/daw/auto-scenes', {
                  max_scenes: maxRows,
                  tempo: s.tempo || 120,
                  /* the arrangement as the page has it: used when the session file cannot be read (new / unsaved) */
                  tracks: tracksWithClips.map((t) => ({ id: t.id, name: t.name, clips: (t.clips || []).map((c) => ({ id: c.id, name: c.name, start: c.start, len: c.len, muted: !!c.muted, sourceId: c.sourceId })) })),
                }, { timeoutMs: 600000 });
                if (res && Array.isArray(res.scenes) && res.scenes.length) {
                  secs = res.scenes.slice(0, maxRows);
                  analyzedAudio = !!res.analyzed_audio;
                }
              } catch (_) {}
            }
            if (!secs.length) secs = autoDetectSongSections(s, maxRows);
            if (secs.length) s.sections = secs.slice();

            // 2. Clear existing cue slots first so old scenes don't linger
            fillFromSongBtn.textContent = 'Clearing…';
            await clearCueSlots();

            // 3. Set Scene 1, Scene 2, ... names and expand grid rows
            Object.keys(sceneNames).forEach((k) => { delete sceneNames[k]; });
            for (let ri = 0; ri < secs.length; ri++) {
              sceneNames[ri] = (secs[ri] && secs[ri].name) || (`Scene ${ri + 1}`);
            }
            if (C() && secs.length) C().rows = Math.max(8, Math.min(16, secs.length));

            // 4. Populate every track with clips and mark each loaded slot loopable (launch_style: 'repeat')
            // Guard against Ardour's 8192-byte MIDITrigger MidiBuffer overflow: skip MIDI tracks that already have a (stem) audio track or long (>64 beat) MIDI regions
            const audioNames = new Set(tracksWithClips.filter((t) => t.kind !== 'midi').map((t) => String(t.name || '').toLowerCase()));
            const jobs = [];
            for (let ti = 0; ti < tracksWithClips.length; ti++) {
              const t = tracksWithClips[ti];
              const clips = t.clips || [];
              if (!clips.length) continue;
              const isMidi = t.kind === 'midi';
              const hasStem = isMidi && audioNames.has(String(t.name || '').toLowerCase() + ' (stem)');
              if (hasStem) continue;
              if (secs.length) {
                for (let ri = 0; ri < secs.length; ri++) {
                  const match = bestClipForSection(clips, secs[ri]);
                  if (!match || !match.id) continue;
                  if (isMidi && (Number(match.len) || 0) > 64) continue;
                  jobs.push({ track: t, ri, clip: match });
                }
              } else {
                const sorted = clips.slice().sort((a, b) => (a.start || 0) - (b.start || 0));
                for (let ri = 0; ri < Math.min(maxRows, sorted.length); ri++) {
                  const c = sorted[ri];
                  if (!sceneNames[ri]) sceneNames[ri] = `Scene ${ri + 1}`;
                  if (!c || !c.id) continue;
                  if (isMidi && (Number(c.len) || 0) > 64) continue;
                  jobs.push({ track: t, ri, clip: c });
                }
              }
            }
            const canSetProps = !!(HX.mcp && HX.mcp.has && HX.mcp.has('cue_set_props'));
            let done = 0;
            const total = jobs.length;
            const concurrency = 4;
            let cursor = 0;
            async function worker() {
              while (cursor < jobs.length) {
                const job = jobs[cursor++];
                try {
                  await HX.cueSetClip(job.track.id, job.ri, { regionId: job.clip.id });
                  if (canSetProps) {
                    try {
                      await HX.mcp.call('cue_set_props', {
                        track_id: job.track.id,
                        slot: job.ri,
                        launch_style: 'oneshot',
                        follow_action: 'again',
                        quantize: 'bar',
                      });
                    } catch (_) {}
                  }
                  filled += 1;
                  tracksFilled.add(job.track.id);
                } catch (_) {}
                done += 1;
                if (total > 0) fillFromSongBtn.textContent = `Filling ${done}/${total}…`;
              }
            }
            await Promise.all(Array.from({ length: Math.min(concurrency, Math.max(1, total)) }, worker));
            if (C() && C().kick) C().kick();
            const why = sliceWhy ? ' (audio slices not made: ' + sliceWhy + '; the Arrangement regions were used)' : '';
            HX.toast && HX.toast(
              (secs.length
                ? `Created ${secs.length} unique loopable scenes across ${tracksFilled.size} tracks (${filled} clips${analyzedAudio ? ' · audio + vocals analyzed' : ''})`
                : (filled ? `Loaded ${filled} clips across ${tracksFilled.size} tracks` : 'No arrangement clips found to load')) + why,
              why ? 6500 : 4000
            );
          } catch (e) {
            HX.toast && HX.toast('Auto Scenes stopped: ' + ((e && e.message) || e), 5200);
          } finally {
            autoScenesBusy = false;
            fillFromSongBtn.disabled = false;
            fillFromSongBtn.textContent = '✦ Auto Scenes';
            render();
          }
        } else {
          if (!tracksWithClips.length) { HX.toast && HX.toast('Auto Scenes: no clips in the Arrangement to find sections in', 3200); return; }
          const secs = autoDetectSongSections(s, maxRows);
          if (secs.length) {
            s.sections = secs.slice();
            S.scenes = secs.map((sec, idx) => ({
              name: sec.name || (`Scene ${idx + 1}`),
              len: sec.len || 16,
              loopable: true,
              slots: s.tracks.map((t) => {
                const match = bestClipForSection(t && t.clips, sec);
                return match ? { name: match.name || t.name, len: match.len || sec.len || 16, clipId: match.id } : null;
              }),
            }));
          } else if (HX.buildScenesFromSession) {
            HX.buildScenesFromSession();
          }
          render();
          HX.toast && HX.toast(secs.length ? `Created ${secs.length} unique loopable scenes across ${tracksWithClips.length} tracks` : 'Loaded scenes from song', 2800);
        }
      }
    };
    const stopAllBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', 'data-info': 'Stop all playing clips (and Auto-Switch)',
      onclick: () => {
        if (HX.autoSwitch && HX.autoSwitch.active) HX.autoSwitch.stop();
        if (engine) HX.stopAllClips && HX.stopAllClips(); else Object.keys(S.launched).forEach(HX.stopTrackClip);
      },
    }, '■ Stop All');
    /* ── Auto-Switch: plays the scenes in Arrangement View order, queuing each next scene just before the current one ends ── */
    const autoSwitchBtn = h('button.btn.ghost.sg-bar-btn.sg-autoswitch-btn', {
      type: 'button',
      'aria-pressed': 'false',
      title: 'Auto-switch scenes in Arrangement View order',
      'data-info': 'Auto-switch scenes in Arrangement View order: each next scene is queued right before the current one ends, so it lands on the bar',
      onclick: () => HX.autoSwitch.toggle(),
    }, '\u21E2 Auto-Switch');
    const AUTO_LEAD_BEATS = 1;
    const AUTO_KEY = 'hx.autoSwitch.order';
    const bpbNow = () => {
      const m = S.session && S.session.meter;
      const n = Array.isArray(m) ? Number(m[0]) : 4, d = Array.isArray(m) ? Number(m[1]) : 4;
      return n > 0 && d > 0 ? (n * 4) / d : 4;
    };
    const sessionKey = () => String((S.session && (S.session.path || S.session.file || S.session.name)) || '');
    const validRow = (n) => Number.isInteger(n) && n >= 0 && n <= 15;
    /* arrangement_order entries are scene indices or {scene_index, bars, …}: -> {order: [row], beats: [beats|0]} */
    function normalizeOrder(raw) {
      const order = [], beats = [];
      for (const e of Array.isArray(raw) ? raw : []) {
        const idx = e && typeof e === 'object' ? (e.scene_index != null ? e.scene_index : e.scene != null ? e.scene : e.index) : e;
        const n = Number(idx);
        if (!validRow(n)) continue;
        order.push(n);
        beats.push(e && typeof e === 'object' && Number(e.bars) > 0 ? Number(e.bars) * bpbNow() : 0);
      }
      return { order, beats };
    }
    const AS = (HX.autoSwitch = {
      active: false, order: [], cur: null, queued: null, lastBeat: null, armedStep: 0, _internal: false,
      sceneName(idx) { return sceneNames[idx] || (S.scenes && S.scenes[idx] && S.scenes[idx].name) || ('Scene ' + (idx + 1)); },
      filledScenes() {
        const rows = new Set();
        if (engine && C() && C().tracks) {
          Object.values(C().tracks).forEach((t) => Object.keys((t && t.slots) || {}).forEach((k) => { if (!t.slots[k].empty) rows.add(Number(k)); }));
        } else (S.scenes || []).forEach((sc, i) => { if (sc && (sc.slots || []).some(Boolean)) rows.add(i); });
        return Array.from(rows).sort((a, b) => a - b);
      },
      /* the order that plays: the stored arrangement order, else every filled scene top to bottom */
      effectiveOrder() { return this.order.length ? this.order : this.filledScenes(); },
      sceneBeats(idx) {
        const stored = S.sceneBeats && Number(S.sceneBeats[idx]);
        if (stored > 0) return stored;
        if (engine && C() && C().tracks) {
          let b = 0;
          Object.values(C().tracks).forEach((t) => { const sl = t && t.slots && t.slots[idx]; if (sl && !sl.empty && Number(sl.beats) > b) b = Number(sl.beats); });
          if (b > 0) return b;
        } else if (S.scenes && S.scenes[idx] && Number(S.scenes[idx].len) > 0) return Number(S.scenes[idx].len);
        return 16;
      },
      stepBeats(step) {
        const own = this.order.length ? this.stepOwn && this.stepOwn[step] : 0;
        return own > 0 ? own : this.sceneBeats(this.effectiveOrder()[step]);
      },
      setOrder(raw) {
        const n = normalizeOrder(raw);
        this.order = n.order; this.stepOwn = n.beats;
        S.arrangementOrder = n.order.length ? n.order.slice() : null;
        try {
          if (typeof localStorage !== 'undefined') localStorage.setItem(AUTO_KEY, JSON.stringify({ key: sessionKey(), order: n.order, beats: n.beats, sceneBeats: S.sceneBeats || {} }));
        } catch (_) {}
        if (this.active && this.cur) {
          const step = this.effectiveOrder().indexOf(this.cur.scene);
          if (step < 0) this.stop(); else { this.cur.step = step; this.queued = null; }
        }
        this._paint();
        return this.order.slice();
      },
      restore() {
        if (this.order.length) return;
        try {
          const j = typeof localStorage !== 'undefined' && JSON.parse(localStorage.getItem(AUTO_KEY) || 'null');
          if (j && Array.isArray(j.order) && j.order.length && (!j.key || j.key === sessionKey())) {
            this.order = j.order.filter(validRow); this.stepOwn = Array.isArray(j.beats) ? j.beats : [];
            if (j.sceneBeats && !S.sceneBeats) S.sceneBeats = j.sceneBeats;
            S.arrangementOrder = this.order.slice();
          }
        } catch (_) {}
      },
      _playing() { return !!((HX.T && HX.T.playing) || (C() && C().rolling)); },
      _beat() { return typeof HX.pos === 'function' ? Math.max(0, Number(HX.pos()) || 0) : 0; },
      /* when a scene launched now starts: the next bar line while rolling (the engine's quantize), at once when stopped */
      _startFor(beat) {
        if (!this._playing()) return beat;
        const bpb = bpbNow();
        return Math.ceil(beat / bpb + 1e-4) * bpb;
      },
      _enter(step, start) {
        const scene = this.effectiveOrder()[step];
        this.cur = { step, scene, start, end: start + this.stepBeats(step) };
        this.queued = null; this.armedStep = step;
        this._paint();
      },
      _launch(scene) {
        this._internal = true;
        try { return HX.launchScene && HX.launchScene(scene); } finally { this._internal = false; }
      },
      /* begin at the scene that is already playing (a manual launch), else at step 0 */
      start(fromScene, atBeat) {
        if (this.active && this.cur && fromScene == null) return;
        this.restore();
        const ord = this.effectiveOrder();
        if (!ord.length) { HX.toast && HX.toast('Auto-Switch: no scenes to play yet \u2014 run \u2726 Auto Scenes first', 3200); this._paint(); return; }
        this.active = true; this.lastBeat = null;
        let scene = fromScene;
        if (scene == null) {
          const live = this._playingScene();
          scene = live != null && ord.indexOf(live) >= 0 ? live : null;
        }
        const beat = atBeat != null ? atBeat : this._beat();
        if (scene != null) {
          const ix = Math.max(0, ord.indexOf(scene));
          const elapsed = atBeat != null ? 0 : this._elapsedIn(scene);
          this._enter(ix, Math.max(0, beat - elapsed));   // already playing: its start is the playhead minus how far into it we are
        } else {
          this._enter(0, this._startFor(beat));
          this._launch(ord[0]);
        }
        this._paint();
      },
      stop() {
        const was = this.active;
        this.active = false; this.cur = null; this.queued = null; this.lastBeat = null; this.armedStep = 0;
        if (was) this._paint();
      },
      toggle() { if (this.active) this.stop(); else this.start(); return this.active; },
      /* beats already played of the scene that is playing (engine: the slot's position fraction; mock: since its start) */
      _elapsedIn(scene) {
        const beats = this.sceneBeats(scene);
        if (engine && C() && C().tracks) {
          for (const t of Object.values(C().tracks)) {
            const sl = t && t.playingSlot >= 0 && t.slots && t.slots[t.playingSlot];
            const f = sl && C().fraction ? C().fraction(sl) : null;
            if (f != null && isFinite(f)) return f * beats;
          }
          return 0;
        }
        for (const k of Object.keys(S.launched || {})) {
          const L = S.launched[k];
          if (L && L.scene === scene && !L.queued && Number(L.len) > 0) return Math.max(0, (this._beat() - L.startBeat) % L.len);
        }
        return 0;
      },
      /* a scene row playing right now, if the engine/mock says so */
      _playingScene() {
        if (engine && C() && C().tracks) {
          for (const t of Object.values(C().tracks)) if (t && t.playingSlot >= 0) return t.playingSlot;
          return null;
        }
        for (const k of Object.keys(S.launched || {})) if (S.launched[k] && S.launched[k].scene != null && !S.launched[k].queued) return S.launched[k].scene;
        return null;
      },
      /* a scene launched by hand while Auto-Switch is on: follow it (step = its place in the order) */
      onLaunch(scene) {
        if (!this.active || this._internal) return;
        const ord = this.effectiveOrder();
        const from = this.cur ? this.cur.step : 0;
        let step = ord.indexOf(scene, from);
        if (step < 0) step = ord.indexOf(scene);
        if (step < 0) { this.stop(); return; }
        this.lastBeat = null;
        this._enter(step, this._startFor(this._beat()));
      },
      /* called every frame with the playhead beat; queues the next scene shortly before the current one ends */
      tick(beat) {
        const b = Number(beat);
        if (!this.active || !this.cur || !Number.isFinite(b)) return false;
        if (this.lastBeat != null && b < this.lastBeat - 1) {   /* the playhead jumped back (transport loop, locate): keep the position within the scene */
          const shift = this.lastBeat - b;
          this.cur.start -= shift; this.cur.end -= shift;
          if (this.queued) { this.queued.start -= shift; this.queued.end -= shift; }
        }
        this.lastBeat = b;
        let changed = false;
        for (let guard = 0; guard < 64; guard++) {
          if (this.queued && b >= this.queued.start - 0.02) { this.cur = this.queued; this.queued = null; this.armedStep = this.cur.step; changed = true; continue; }
          if (this.queued || b < this.cur.end - AUTO_LEAD_BEATS) break;
          const ord = this.effectiveOrder();
          let next = this.cur.step + 1;
          if (next >= ord.length) {
            if (S.session && S.session.loop && S.session.loop.on) next = 0;
            else {
              if (b >= this.cur.end - 0.02) { this.stop(); if (HX.stopAllClips) HX.stopAllClips(); HX.toast && HX.toast('Auto-Switch: arrangement finished', 2200); return true; }
              break;
            }
          }
          this.queued = { step: next, scene: ord[next], start: this.cur.end, end: this.cur.end + this.stepBeats(next) };
          this._launch(ord[next]);
          changed = true;
        }
        if (changed) this._paint();
        return changed;
      },
      label() {
        if (!this.active) return '\u21E2 Auto-Switch';
        if (!this.cur) return '\u21E2 Auto armed';
        return '\u21E2 Auto ' + (this.cur.step + 1) + '/' + this.effectiveOrder().length + ' \u00b7 ' + this.sceneName(this.cur.scene);
      },
      decorate(el, idx) {
        el.classList.toggle('auto-cur', !!(this.active && this.cur && this.cur.scene === idx));
        el.classList.toggle('auto-next', !!(this.active && this.queued && this.queued.scene === idx));
      },
      _paint() {
        autoSwitchBtn.classList.toggle('on', this.active);
        autoSwitchBtn.setAttribute('aria-pressed', String(this.active));
        autoSwitchBtn.textContent = this.label();
        if (this.queued) autoSwitchBtn.setAttribute('title', 'Auto-switch scenes in Arrangement View order \u2014 next: ' + this.sceneName(this.queued.scene));
        else autoSwitchBtn.setAttribute('title', 'Auto-switch scenes in Arrangement View order');
        Object.keys(sceneEls).forEach((k) => this.decorate(sceneEls[k], Number(k)));
      },
    });
    AS.restore();
    /* a hand launch follows into the sequencer; Stop All (any route) cancels it; play after a stop re-arms from the same step */
    ['launchScene', 'stopAllClips'].forEach((fnName) => {
      const orig = HX[fnName];
      if (typeof orig !== 'function' || orig._autoSwitchWrapped) return;
      const wrapped = function (n) {
        const out = orig.apply(this, arguments);
        try { if (fnName === 'launchScene') HX.autoSwitch.onLaunch(n); else HX.autoSwitch.stop(); } catch (_) {}
        return out;
      };
      wrapped._autoSwitchWrapped = true;
      HX[fnName] = wrapped;
    });
    HX.onFrame((beat) => { if (AS.active) AS.tick(beat); });
    let asWasPlaying = !!(HX.T && HX.T.playing);
    HX.on('transport', () => {
      const p = !!(HX.T && HX.T.playing);
      if (p === asWasPlaying) return;
      asWasPlaying = p;
      if (!AS.active) return;
      if (!p) { AS.cur = null; AS.queued = null; AS.lastBeat = null; AS._paint(); return; }   /* stopped: armed on the same step */
      if (!AS.cur) {   /* playing again: start from the step it was on, unless a scene launch is already starting it */
        const ord = AS.effectiveOrder();
        const step = Math.min(AS.armedStep || 0, ord.length - 1);
        if (step >= 0) { AS._enter(step, AS._beat()); AS._launch(ord[step]); }
      }
    });

    sgBar = h('div.sg-bar', null,
      h('div.hx-width-ctl', { role: 'group', 'aria-label': 'Session track width' }, h('span.hx-width-lbl', null, 'Track Width'), sesWidthSlider, sesWidthVal, sesWidthFitBtn),
      h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Session sections' }, sesMixBtn, sesKnobsBtn, sesRegionsBtn, fillFromSongBtn, autoSwitchBtn),
      h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Mute and solo reset' }, sesClearSolo, sesUnmuteAll),
      h('div.hx-bar-spacer', { 'aria-hidden': 'true' }),
      sesAddTrkBtn, captureSceneBtn, addSceneBtn, stopAllBtn);

    scrollBox = h('div.sg-scroll', null, grid);
    scrollBox.addEventListener('scroll', () => { if (mix) mix.scrollLeft = scrollBox.scrollLeft; }, { passive: true });
    if (root && root.addEventListener) root.addEventListener('wheel', (e) => {
      if (!e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
      const raw = (Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX) * (e.deltaMode === 1 ? 16 : 1);
      if (Math.abs(raw) < 0.01) return;
      e.preventDefault();
      const baseW = fixedColW ? colMinW : fitTrackWidth();
      const step = HX.clamp(Math.round(-raw * 0.22), -24, 24) || (raw < 0 ? 4 : -4);
      const sb = scrollBox;
      let ptrX = 0, relX = 0;
      const anchor = !!(sb && sb.getBoundingClientRect && sb.scrollWidth > 0);
      if (anchor) {
        const sr = sb.getBoundingClientRect();
        ptrX = HX.clamp(e.clientX - sr.left, 0, sr.width);
        relX = (sb.scrollLeft + ptrX) / Math.max(1, sb.scrollWidth);
      }
      applyColW(baseW + step, true, true);
      if (anchor && sb.scrollWidth > 0) {
        sb.scrollLeft = Math.max(0, Math.min(sb.scrollWidth - sb.clientWidth, relX * sb.scrollWidth - ptrX));
        if (mix) mix.scrollLeft = sb.scrollLeft;
      }
    }, { passive: false });
    const syncMixPill = (isCompact) => {
      if (mixPill.classList) mixPill.classList.toggle('compact', !!isCompact);
      if (mixPill.setAttribute) mixPill.setAttribute('aria-pressed', String(!!isCompact));
    };
    const toggleMixHeight = () => {
      const [minH] = mixBounds();
      const propH = root && root.style && root.style.getPropertyValue
        ? parseFloat(root.style.getPropertyValue('--sg-mix-h'))
        : NaN;
      const rectH = mix && mix.getBoundingClientRect ? mix.getBoundingClientRect().height : 0;
      const curH = (Number.isFinite(propH) && propH > 0) ? propH : rectH;
      const isCompact = Number.isFinite(curH) && curH > 0 && curH <= minH + 4;
      if (isCompact) {
        if (root && root.style && root.style.removeProperty) root.style.removeProperty('--sg-mix-h');
        if (!inDjHost() && HX.prefs) HX.prefs.set('sesMixH', null);
        HX.fitSession && HX.fitSession({ auto: true });
        syncMixPill(false);
      } else {
        applyMixHeight(minH, !inDjHost());
        fitSceneRows();
        syncMixPill(true);
      }
    };
    const mixPill = h('button.split-pill.split-pill-h', {
      type: 'button',
      'aria-label': 'Reset or toggle Session mixer height',
      'aria-pressed': 'false',
      title: 'Toggle Session mixer height',
      'data-info': 'Click to toggle between compact and default Session mixer height',
      onpointerdown: (e) => { e.stopPropagation(); },
      ondblclick: (e) => { e.stopPropagation(); },
      onclick: (e) => {
        e.stopPropagation();
        toggleMixHeight();
      },
    });
    if (savedMixH != null && !inDjHost()) {
      syncMixPill(savedMixH <= mixBounds()[0] + 4);
    }
    const mixResizer = h('div.sg-mix-resizer', {
      role: 'separator',
      'aria-orientation': 'horizontal',
      'aria-label': 'Resize Session mixer height',
      'data-info': 'Drag up or down to resize the Session mixer bar · double-click to reset',
    }, mixPill);
    mixResizer.ondblclick = () => {
      if (root && root.style && root.style.removeProperty) root.style.removeProperty('--sg-mix-h');
      if (HX.prefs) HX.prefs.set('sesMixH', null);
      HX.fitSession && HX.fitSession({ auto: true });
      syncMixPill(false);
    };
    mixResizer.onpointerdown = (e) => {
      if (e.target && e.target.closest && e.target.closest('.split-pill')) return;
      if (e.button !== 0 || !mix || !mix.getBoundingClientRect) return;
      e.preventDefault();
      mixResizer.classList.add('dragging');
      const startY = e.clientY;
      const startH = mix.getBoundingClientRect().height || 108;
      const mv = (ev) => {
        applyMixHeight(startH - (ev.clientY - startY), false);
        fitSceneRows();
      };
      const up = () => {
        mixResizer.classList.remove('dragging');
        window.removeEventListener('pointermove', mv);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        if (mix && mix.getBoundingClientRect) {
          const nextH = applyMixHeight(mix.getBoundingClientRect().height, !inDjHost());
          const [minH] = mixBounds();
          syncMixPill(nextH != null && nextH <= minH + 4);
        }
        fitSceneRows();
      };
      window.addEventListener('pointermove', mv);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
    };
    if (typeof ResizeObserver === 'function') {
      let sesRoRaf = 0;
      const sesRO = new ResizeObserver(() => {
        if (sesRoRaf) return;
        if (typeof requestAnimationFrame === 'function') {
          sesRoRaf = requestAnimationFrame(() => { sesRoRaf = 0; HX.fitSession({ auto: true }); });
        } else {
          HX.fitSession({ auto: true });
        }
      });
      sesRO.observe(scrollBox);
      if (root) sesRO.observe(root);
    }
    /* ── Bottom tab switcher: Mini-Mixer (default) vs DJ Mode ── */
    S.ui.sesBottomTab = S.ui.sesBottomTab === 'dj' ? 'dj' : 'mixer';
    const djDock = h('div.sg-dj-dock');
    djDock.hidden = true;
    let djHomeParent = null, djHomeNext = null;
    const restoreDjHome = () => {
      const viewDj = typeof document !== 'undefined' && document.getElementById ? document.getElementById('viewDj') : null;
      if (viewDj && djDock.contains(viewDj) && djHomeParent) {
        viewDj.classList.remove('dj-docked-in-session');
        if (djHomeNext && djHomeNext.parentNode === djHomeParent) djHomeParent.insertBefore(viewDj, djHomeNext);
        else djHomeParent.appendChild(viewDj);
      }
    };
    const tabMixBtn = h('button.sg-btab.on', {
      type: 'button', 'aria-pressed': 'true',
      title: 'Show compact Mini-Mixer faders & knobs at the bottom of Session View',
      onclick: () => setBottomTab('mixer'),
    }, 'Mini-Mixer');
    const tabDjBtn = h('button.sg-btab', {
      type: 'button', 'aria-pressed': 'false',
      title: 'Switch the Session bottom panel to DJ Mode (Entrancer EQ, Filter & FX)',
      onclick: () => setBottomTab('dj'),
    }, 'DJ Mode');
    const bottomTabsBar = h('div.sg-bottom-tabs', { role: 'group', 'aria-label': 'Session bottom panel' }, tabMixBtn, tabDjBtn);
    bottomTabsBar.hidden = !!(S.ui && S.ui.view && S.ui.view !== 'session');
    function setBottomTab(which) {
      const next = which === 'dj' ? 'dj' : 'mixer';
      S.ui.sesBottomTab = next;
      const isDj = next === 'dj';
      tabMixBtn.classList.toggle('on', !isDj);
      tabMixBtn.setAttribute('aria-pressed', String(!isDj));
      tabDjBtn.classList.toggle('on', isDj);
      tabDjBtn.setAttribute('aria-pressed', String(isDj));
      root.classList.toggle('sg-bottom-dj', isDj);
      mixResizer.hidden = isDj;
      if (isDj) {
        mix.hidden = true;
        djDock.hidden = false;
        const viewDj = typeof document !== 'undefined' && document.getElementById ? document.getElementById('viewDj') : null;
        if (viewDj && !djDock.contains(viewDj)) {
          djHomeParent = viewDj.parentNode;
          djHomeNext = viewDj.nextSibling;
          viewDj.classList.add('dj-docked-in-session');
          djDock.appendChild(viewDj);
        }
        if (HX.djActivate) HX.djActivate(); else if (HX.renderDj) HX.renderDj();
      } else {
        if (HX.djDeactivate) HX.djDeactivate();
        restoreDjHome();
        djDock.hidden = true;
        mix.hidden = false;
      }
      fitSceneRows();
      syncMixScrollbar();
    }
    HX.setSessionBottomTab = setBottomTab;
    /* DJ Mode lives in one element: give it back before any other view shows (the DJ view, or the Session peek inside
       it, which then shows its mini-mixer); the tab choice is kept and comes back with the Session view */
    HX.on('view', () => {
      bottomTabsBar.hidden = !!(S.ui && S.ui.view !== 'session');
      if (S.ui && S.ui.view !== 'session') {
        restoreDjHome();
        djDock.hidden = true; mix.hidden = false; mixResizer.hidden = false;
        root.classList.remove('sg-bottom-dj');
      } else if (S.ui && S.ui.sesBottomTab === 'dj') setBottomTab('dj');
    });
    root._syncFitSlider = () => HX.fitSession({ auto: true });
    root._fitSceneRows = fitSceneRows;
    root._reclampMixHeight = reclampMixHeight;
    root._syncMixScrollbar = syncMixScrollbar;
    if (findClipViewChain()) root.append(sgBar, scrollBox, strip, mixResizer, mix, djDock, bottomTabsBar);
    else root.append(sgBar, scrollBox, propsPanel, strip, mixResizer, mix, djDock, bottomTabsBar);
    if (HX.bindToolbarOverflow) HX.bindToolbarOverflow(sgBar, { keepFirst: 1, label: 'More' });
    render();
    if (HX.syncMuteSoloButtons) HX.syncMuteSoloButtons();
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => HX.fitSession({ auto: true }));
  };

  function inDjHost() {
    return !!(S.ui && S.ui.view === 'dj') || !!(root && root.closest && root.closest('#djTrackDeck'));
  }

  function scenesHeaderCell() {
    return h('div.col-h.col-h-scenes', null,
      qbarEl,
      h('span.col-h-scenes-lbl', null, 'Scenes'));
  }

  function render() {
    const refocus = !!(grid && grid.contains(document.activeElement) && document.activeElement.closest('.cell-k'));
    draw();
    rove();
    if (refocus) { const el = navEls[focusKey]; if (el) el.focus({ preventScroll: true }); }
    if (root && root._fitSceneRows) {
      root._fitSceneRows();
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(root._fitSceneRows);
    }
  }
  function makeColHead(t, infoText) {
    const grp = HX.groups && HX.groups.ofBus && HX.groups.ofBus(t);
    const memGrp = !grp && HX.groups && HX.groups.ofMember && HX.groups.ofMember(t);
    const cls = 'div.col-h' + (S.ui.trackId === t.id ? '.sel' : '') + (grp ? '.col-group.is-group' : '') + (memGrp ? '.col-member' : '');
    const foldBtn = grp ? h('button.grp-fold', {
      type: 'button',
      tabindex: '-1',
      'aria-expanded': String(!grp.folded),
      'aria-label': (grp.folded ? 'Unfold ' : 'Fold ') + grp.name,
      onclick: (e) => { e.stopPropagation(); HX.groups.toggleFold(grp); },
    }, grp.folded ? '▸' : '▾') : null;
    const el = h(cls, { 'data-tid': t.id, onclick: (e) => HX.selectClick(e, t.id), 'data-info': infoText }, foldBtn, h('i', { style: { background: t.color } }), h('span.col-h-name', null, t.name), h('i.col-h-play', { 'aria-hidden': 'true' }));
    colHeadEls[t.id] = el;
    return el;
  }

  function draw() {
    cells = [];
    engine = live();
    strip.hidden = !engine || inDjHost() || (root && root.dataset.showRegions !== '1');
    if (!engine && propsPanel) propsPanel.hidden = true;
    if (engine) return renderEngine();
    const allTracks = S.session.tracks;
    const tracks = allTracks.filter((t) => !(HX.groups && HX.groups.hidden && HX.groups.hidden(t)));
    grid.style.gridTemplateColumns = colTemplate(tracks.length);
    grid.innerHTML = ''; slotEls = {}; slotMeta = {}; colHeadEls = {}; statusRefs = {}; sceneEls = {}; navEls = {};
    tracks.forEach((t) => {
      const colH = makeColHead(t, t.name + ' · click to select (shift-click a range, ⌘-click one more)');
      colH.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        if (!HX.openContextMenu) return;
        HX.select(t.id);
        HX.openContextMenu(e.clientX, e.clientY, [
          { header: t.name },
          { label: 'Stop Track Clips', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
          { label: t.mute ? 'Unmute Track' : 'Mute Track', checked: !!t.mute, run: () => HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name) },
          { label: t.solo ? 'Unsolo Track' : 'Solo Track', checked: !!t.solo, run: () => HX.soloTrack && HX.soloTrack(t, false) },
          { sep: true },
          { label: 'Insert Audio Track', kbd: '⌘T', run: () => HX.addTrack && HX.addTrack('audio') },
          { label: 'Insert MIDI Track', kbd: '⇧⌘T', run: () => HX.addTrack && HX.addTrack('midi') },
          { sep: true },
          { swatches: HX.STUDIO_COLORS, active: t.color, onPick: (col) => HX.edit({ trackId: t.id, param: 'color' }, col, t.name + ' color') },
          { label: 'Delete Track', danger: true, run: () => HX.deleteTrack && HX.deleteTrack(t) },
        ], t.name + ' options');
      });
      grid.append(colH);
    });
    grid.append(scenesHeaderCell());
    const baseScenes = Array.isArray(S.scenes) ? S.scenes : [];
    const minScenes = inDjHost() ? 4 : 0;
    const sceneList = baseScenes.length >= minScenes
      ? baseScenes
      : baseScenes.concat(Array.from({ length: minScenes - baseScenes.length }, (_, idx) => ({
          name: 'Scene ' + (baseScenes.length + idx + 1),
          len: 16,
          slots: allTracks.map(() => null),
          _virtual: true,
        })));
    sceneList.forEach((sc, si) => {
      tracks.forEach((t, ti) => {
        const origIdx = allTracks.indexOf(t);
        const s = sc.slots[origIdx >= 0 ? origIdx : ti];
        const slotIdx = origIdx >= 0 ? origIdx : ti;
        let el;
        if (s) {
          const launchDemo = () => {
            if (selectOnLaunch()) selectSlotCell(el, t.id, si, s.clipId, { openClipView: false });
            else { focusKey = t.id + ':' + si; rove(); }
            HX.launch(t.id, si);
          };
          const launchBtn = h('button.slot-launch', {
            type: 'button', tabindex: '-1', 'aria-label': 'Launch ' + s.name,
            'data-info': 'Launch ' + s.name + ' (quantised)',
            onclick: (e) => { e.stopPropagation(); launchDemo(); },
          }, h('i.tri'));
          const progEl = h('i.prog');
          el = h('div.slot.clip', { style: { '--c': t.color }, 'data-info': s.name + ' · click triangle or Enter to launch, click name to select in Clip View · ' + sc.name },
            launchBtn, h('span.slot-name', null, s.name), progEl);
          el._prog = progEl;
          el._launch = launchDemo;
          el.addEventListener('click', (e) => {
            selectSlotCell(el, t.id, si, s.clipId, { shiftKey: !!e.shiftKey, modKey: !!(e.metaKey || e.ctrlKey), openClipView: true });
          });
          el.addEventListener('dblclick', (e) => {
            if (e.target && e.target.closest && e.target.closest('.slot-launch')) return;
            selectSlotCell(el, t.id, si, s.clipId, { openClipView: true, forceExpand: true });
          });
          el.addEventListener('contextmenu', (e) => {
            e.preventDefault();
            if (!HX.openContextMenu) return;
            selectSlotCell(el, t.id, si, s.clipId, { openClipView: false });
            HX.openContextMenu(e.clientX, e.clientY, [
              { header: s.name },
              { label: 'Launch Clip', run: () => HX.launch(t.id, si) },
              { label: 'Stop Track', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
              { sep: true },
              { label: 'Show Clip in Bottom Bar', run: () => openBottomClipView(true) },
              { label: 'Rename Slot…', run: () => { const next = typeof prompt === 'function' ? prompt('Rename clip:', s.name) : null; if (next && next.trim()) { s.name = next.trim(); render(); } } },
              { label: 'Duplicate to Next Scene', run: () => { if (S.scenes[si + 1]) { S.scenes[si + 1].slots[slotIdx] = Object.assign({}, s); render(); HX.toast('Duplicated ' + s.name); } else HX.toast('No scene below'); } },
              { sep: true },
              { label: 'Remove Clip from Slot', danger: true, run: () => { sc.slots[slotIdx] = null; render(); HX.toast('Removed ' + s.name); } },
            ], s.name + ' slot actions');
          });
        } else {
          const stopDemo = () => { HX.select(t.id); HX.stopTrackClip(t.id); };
          el = h('div.slot.empty', { 'data-info': 'Empty slot · click to stop this track\'s clip' });
          el._launch = stopDemo;
          el.addEventListener('click', () => { focusKey = t.id + ':' + si; rove(); if (el.focus) el.focus({ preventScroll: true }); stopDemo(); });
          el.addEventListener('contextmenu', (e) => {
            e.preventDefault();
            if (!HX.openContextMenu) return;
            HX.select(t.id);
            HX.openContextMenu(e.clientX, e.clientY, [
              { header: t.name + ' · ' + sc.name },
              { label: 'Insert Clip Here', run: () => { sc.slots[slotIdx] = { name: t.name + ' ' + sc.name, clipId: t.id + '_s' + si + '_' + Date.now() }; render(); } },
              { label: 'Stop Track', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
            ], 'Empty slot actions');
          });
        }
        cell(el, t, si, ti, t.name + ', slot ' + (si + 1) + ' (' + sc.name + '), ' + (s ? s.name : 'empty'));
        slotEls[t.id + ':' + si] = el;
        slotMeta[t.id + ':' + si] = { el, prog: el._prog || null, tid: t.id, row: si, isGroup: false };
        grid.append(el);
      });
      const n = sc.slots.filter(Boolean).length;
      const hdrMeta = HX.parseSceneHeader(sc.name);
      const scn = h('div.scene' + (hdrMeta.bpm != null || hdrMeta.meter != null ? '.has-tempo' : ''), {
        onclick: () => HX.launchScene(si),
        ondblclick: (e) => { e.stopPropagation(); editSceneName(scn, si, sc.name); },
        'data-info': 'Launch scene “' + sc.name + '” (' + n + ' clips) · double-click to edit name/tempo/meter · keys 1–8',
      }, h('i.tri'), h('span.scene-name', null, sc.name), h('small', null, (sc.len / 4) + ' bars'));
      scn.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        if (!HX.openContextMenu) return;
        HX.openContextMenu(e.clientX, e.clientY, [
          { header: sc.name },
          { label: 'Launch Scene', run: () => HX.launchScene(si) },
          { label: 'Rename Scene…', run: () => editSceneName(scn, si, sc.name) },
          { label: 'Duplicate Scene', kbd: '⌘D', run: () => { S.scenes.splice(si + 1, 0, { name: sc.name + ' (Copy)', len: sc.len, slots: sc.slots.map((x) => (x ? Object.assign({}, x) : null)) }); render(); HX.toast('Duplicated scene ' + sc.name); } },
          { label: 'Insert Empty Scene', run: () => { S.scenes.splice(si + 1, 0, { name: 'Scene ' + (S.scenes.length + 1), len: 16, slots: tracks.map(() => null) }); render(); } },
          { sep: true },
          S.scenes.length > 1 && { label: 'Delete Scene', danger: true, run: () => { S.scenes.splice(si, 1); render(); HX.toast('Deleted scene ' + sc.name); } },
        ], sc.name + ' scene options');
      });
      sceneEls[si] = scn; if (HX.autoSwitch) HX.autoSwitch.decorate(scn, si);
      cell(scn, null, si, tracks.length, 'Launch scene ' + (si + 1) + ', ' + sc.name + ', ' + n + ' clip' + (n === 1 ? '' : 's'), 'scene:' + si);
      grid.append(scn);
    });
    stopRow(tracks, sceneList.length, () => Object.keys(S.launched).forEach(HX.stopTrackClip));
    renderMix(tracks);
    syncLaunch();
  }

  /* ── the engine's cue slots ── */
  const C = () => HX.cues;
  function renderEngine() {
    const tracks = C().columns(), rows = Math.max(inDjHost() ? 4 : 1, C().rows || 0);
    grid.style.gridTemplateColumns = colTemplate(tracks.length);
    grid.innerHTML = ''; slotEls = {}; slotMeta = {}; colHeadEls = {}; statusRefs = {}; sceneEls = {}; navEls = {};
    tracks.forEach((t) => grid.append(makeColHead(t, t.name + ' · click to select, shift-click a range, ⌘-click one more (its regions show under the grid, to drag into a slot)')));
    grid.append(scenesHeaderCell());
    for (let n = 0; n < rows; n++) {
      let filled = 0;
      tracks.forEach((t, ti) => {
        const s = C().slot(t.id, n);
        const grp = t.isGroup && HX.groups && HX.groups.ofBus ? HX.groups.ofBus(t) : null;
        const grpMemSlots = grp
          ? (grp.members || []).map((m) => ({ tid: m.trackId, sl: C().slot(m.trackId, n) })).filter((x) => x.sl && !x.sl.empty)
          : [];
        let el;
        if (s && !s.empty) {
          filled++;
          const cueId = 'cue:' + t.id + ':' + n;
          const launchEng = () => {
            if (selectOnLaunch()) selectSlotCell(el, t.id, n, cueId, { openClipView: false });
            else { focusKey = t.id + ':' + n; rove(); }
            HX.launch(t.id, n);
          };
          const launchBtn = h('button.slot-launch', {
            type: 'button', tabindex: '-1', 'aria-label': 'Launch ' + s.name,
            'data-info': 'Launch ' + s.name + ' (' + quantWords(s.quantize) + ')',
            onclick: (e) => { e.stopPropagation(); launchEng(); },
          }, h('i.tri'));
          const x = h('button.cue-x', { tabindex: '-1', 'aria-label': 'Clear the slot of ' + t.name, 'data-info': 'Clear this slot (the clip goes; the Arrangement is not touched) · Delete on the focused slot', onclick: (e) => { e.stopPropagation(); HX.cueClear(t.id, n); } }, '×');
          const hasFa = prop(s, 'followAction', 'follow_action', 'none') !== 'none';
          const progEl = h('i.prog');
          el = h('div.slot.clip' + (hasFa ? '.has-follow' : ''), { style: { '--c': t.color }, 'data-info': slotInfo(s) },
            launchBtn, h('span.slot-name', null, s.name), x, progEl);
          el._prog = progEl;
          el._launch = launchEng;
          el.addEventListener('click', (e) => {
            selectSlotCell(el, t.id, n, cueId, { shiftKey: !!e.shiftKey, modKey: !!(e.metaKey || e.ctrlKey), openClipView: true });
          });
          el.addEventListener('dblclick', (e) => {
            if (e.target && e.target.closest && e.target.closest('.slot-launch, .cue-x')) return;
            selectSlotCell(el, t.id, n, cueId, { openClipView: true, forceExpand: true });
          });
        } else if (grpMemSlots.length > 0) {
          /* a member shown in its own column already counts its clip; a folded group's members count here */
          filled += grpMemSlots.filter((m) => HX.groups.hidden && HX.groups.hidden(HX.track(m.tid))).length;
          const lbl = grpMemSlots.length === 1 ? grpMemSlots[0].sl.name : (grpMemSlots.length + ' clips');
          const launchGrp = () => { HX.select(t.id); grpMemSlots.forEach((m) => HX.launch(m.tid, n)); };
          const launchBtn = h('button.slot-launch', {
            type: 'button', tabindex: '-1', 'aria-label': 'Launch ' + t.name + ' group scene ' + (n + 1),
            onclick: (e) => { e.stopPropagation(); launchGrp(); },
          }, h('i.tri'));
          const progEl = h('i.prog');
          el = h('div.slot.clip.group-slot', { style: { '--c': t.color }, 'data-info': t.name + ' group · click to launch all ' + grpMemSlots.length + ' member clip(s) in Scene ' + (n + 1) },
            launchBtn, h('span.slot-name', null, lbl), progEl);
          el._prog = progEl;
          el._launch = launchGrp;
          el.addEventListener('click', launchGrp);
        } else {
          const stopEng = () => { HX.select(t.id); if (grp) (grp.members || []).forEach((m) => HX.stopTrackClip(m.trackId)); else HX.stopTrackClip(t.id); };
          const isIsoEmpty = !!(s && prop(s, 'cueIsolated', 'cue_isolated', false));
          const isArmedEmpty = !!(t.arm && !grp && !isIsoEmpty);
          el = h('div.slot.empty' + (isIsoEmpty ? '.no-stop' : '') + (isArmedEmpty ? '.armed' : ''), { 'data-info': grp ? ('Empty slot · click to stop the clips of ' + t.name + '’s members · drop a region or an audio file here') : isArmedEmpty ? ('Armed empty slot on ' + t.name + ' · clip record ready') : isIsoEmpty ? ('Empty slot (stop button removed · scenes do not stop ' + t.name + ')') : ('Empty slot · click to stop ' + t.name + '’s clip · drop a region or an audio file here') });
          el._launch = stopEng;
          el.addEventListener('click', () => { focusKey = t.id + ':' + n; rove(); if (el.focus) el.focus({ preventScroll: true }); stopEng(); });
        }
        cell(el, t, n, ti, t.name + ', slot ' + (n + 1) + ', ' + (s && !s.empty ? s.name
          : grpMemSlots.length ? ('group, launches ' + grpMemSlots.length + ' member clip' + (grpMemSlots.length === 1 ? '' : 's')) : 'empty'));
        el.addEventListener('dragover', (e) => { if (dragOk(e, t)) { e.preventDefault(); el.classList.add('drop'); } });
        el.addEventListener('dragleave', () => el.classList.toggle('drop', false));
        el.addEventListener('drop', (e) => { e.preventDefault(); el.classList.toggle('drop', false); HX.cueDrop(t.id, n, e); });
        slotEls[t.id + ':' + n] = el;
        slotMeta[t.id + ':' + n] = { el, prog: el._prog || null, tid: t.id, row: n, isGroup: !!grp, grp };
        grid.append(el);
      });
      const sName = sceneNames[n] || ('Scene ' + (n + 1));
      const hdrMeta = HX.parseSceneHeader(sName);
      const scn = h('div.scene' + (hdrMeta.bpm != null || hdrMeta.meter != null ? '.has-tempo' : ''), {
        onclick: () => { HX.applySceneHeader(sName); HX.launchScene(n); },
        ondblclick: (e) => { e.stopPropagation(); editSceneName(scn, n, sName); },
        'data-info': 'Launch ' + sName + ' (' + filled + ' clips): every track’s clip in this row, on the bar · double-click to edit · keys 1–8',
      }, h('i.tri'), h('span.scene-name', null, sName), h('small', null, filled ? filled + '' : ''));
      sceneEls[n] = scn; if (HX.autoSwitch) HX.autoSwitch.decorate(scn, n);
      cell(scn, null, n, tracks.length, 'Launch ' + (sceneNames[n] ? sName : ('scene ' + (n + 1))) + ', ' + filled + ' clip' + (filled === 1 ? '' : 's'), 'scene:' + n);
      grid.append(scn);
    }
    stopRow(tracks, rows, () => HX.stopAllClips(), ' (on the bar)');
    renderMix(tracks);
    renderStrip();
    renderProps();
    syncLaunch();
  }
  const dragOk = (e, t) => { const ty = Array.from(e.dataTransfer.types || []); return ty.includes('application/x-hx-region') || (ty.includes('Files') && t.kind === 'audio'); };
  const quantWords = (q) => ({ none: 'at once', bar: 'on the next bar', '2bars': 'on the next 2 bars', '4bars': 'on the next 4 bars', '8bars': 'on the next 8 bars', half: 'on the next half bar', beat: 'on the next beat', eighth: 'on the next eighth', sixteenth: 'on the next sixteenth' })[q] || 'quantised';
  const styleWords = (st) => ({ oneshot: 'one-shot', retrigger: 'retrigger', gate: 'gate', toggle: 'toggle', repeat: 'repeat' })[st] || '';
  const loopWords = (s) => {
    const fa = prop(s, 'followAction', 'follow_action', 'none');
    return fa === 'again' ? 'loops' : fa === 'stop' ? 'plays once' : fa === 'none' ? 'no follow action' : 'then ' + fa;
  };
  const slotInfo = (s) => {
    const st = styleWords(prop(s, 'launchStyle', 'launch_style', ''));
    return s.name + ' · click or Enter to launch (' + quantWords(s.quantize) + (st ? ', ' + st : '') + ') · ' + loopWords(s) + ' · Delete clears';
  };
  const prop = (s, camel, snake, fallback) => (s && s[camel] !== undefined ? s[camel] : s && s[snake] !== undefined ? s[snake] : fallback);

  /* exact cue_set_props schema options and plain-English labels */
  const LAUNCH_STYLES = [
    ['oneshot', 'One-shot'], ['retrigger', 'Retrigger'], ['gate', 'Gate'],
    ['toggle', 'Toggle'], ['repeat', 'Repeat'],
  ];
  const QUANTIZES = [
    ['none', 'At once (none)'], ['sixteenth', '1/16'], ['eighth', '1/8'],
    ['beat', '1 beat'], ['half', '1/2 bar'], ['bar', '1 bar'],
    ['2bars', '2 bars'], ['4bars', '4 bars'], ['8bars', '8 bars'],
  ];
  const FOLLOW_ACTIONS = [
    ['none', 'None'], ['stop', 'Stop'], ['again', 'Loop (again)'],
    ['next', 'Next slot'], ['prev', 'Previous slot'], ['first', 'First slot'],
    ['last', 'Last slot'], ['jump', 'Jump to slot'],
  ];

  function selectedCue() {
    if (!engine || !S.ui.clipId || !String(S.ui.clipId).startsWith('cue:')) return null;
    const rest = String(S.ui.clipId).slice(4), i = rest.lastIndexOf(':');
    if (i < 0) return null;
    const tid = rest.slice(0, i), n = +rest.slice(i + 1);
    const s = C().slot(tid, n);
    if (!s || s.empty) return null;
    return { tid, n, slot: s, track: HX.track(tid) };
  }

  function renderProps() {
    if (!propsPanel) return;
    const act = document.activeElement, had = !!(act && propsPanel.contains(act));
    if (had && act.tagName === 'INPUT' && act.type !== 'checkbox') return;
    /* a rebuild keeps the keyboard where it was: the control with the same id, or the same jump button */
    const keep = had ? (act.id || (act.parentNode && act.parentNode.dataset && act.parentNode.dataset.prop ? act.parentNode.dataset.prop + ':' + act.textContent : '')) : '';
    const sel = selectedCue();
    if (!sel) { propsPanel.hidden = true; propsPanel.innerHTML = ''; dockPropsPanel(); return; }
    const { tid, n, slot: s, track: t } = sel;
    propsPanel.hidden = false;
    propsPanel.innerHTML = '';

    const send = (field, value) => HX.cueSetProps(tid, n, { [field]: value });
    const wrap = (id, label, ctl, info) => {
      const box = h('div.cue-prop', info ? { 'data-info': info } : null, h('label', { for: id }, label), ctl);
      return box;
    };
    const mkSelect = (id, field, opts, cur, info) => {
      const selEl = h('select', { id, 'data-prop': field }, ...opts.map(([v, txt]) => {
        const o = h('option', { value: v }, txt);
        if (v === cur) o.selected = true;
        return o;
      }));
      selEl.addEventListener('change', () => {
        /* the engine takes a jump only with its target slots, so picking jump sends both (the slot below by default) */
        if (selEl.value === 'jump') {
          const tk = field === 'follow_action' ? 'jump_targets' : 'jump_targets2';
          const had0 = prop(s, field === 'follow_action' ? 'jumpTargets' : 'jumpTargets2', tk, []);
          const tg = Array.isArray(had0) && had0.length ? had0 : [(n + 1) % 16];
          HX.cueSetProps(tid, n, { [field]: 'jump', [tk]: tg });
        } else send(field, selEl.value);
      });
      return selEl;
    };
    const mkNum = (id, field, val, min, max, step, opts) => {
      const o = opts || {};
      const inp = h('input', { id, type: 'number', 'data-prop': field, value: val == null ? '' : String(val), min: String(min), max: String(max), step: String(step) });
      inp.addEventListener('change', () => {
        const raw = Number(inp.value);
        if (!Number.isFinite(raw) || (o.exclusiveMin && raw <= min) || (!o.exclusiveMin && raw < min) || raw > max) {
          inp.value = val == null ? '' : String(val);
          return;
        }
        const v = o.integer ? Math.round(raw) : raw;
        inp.value = String(v);
        send(field, v);
      });
      return inp;
    };
    const mkJumps = (field, cur) => {
      const set = new Set((Array.isArray(cur) ? cur : []).filter((x) => Number.isInteger(x) && x >= 0 && x <= 15));
      const row = h('div.cue-jumps', { 'data-prop': field, role: 'group', 'aria-label': field === 'jump_targets' ? 'Jump target slots' : 'Second jump target slots' });
      for (let i = 0; i < 16; i++) {
        const on = set.has(i);
        const btn = h('button.cue-jump', { type: 'button', 'aria-pressed': String(on), 'aria-label': 'Slot ' + (i + 1) }, String(i + 1));
        btn.addEventListener('click', () => {
          const next = new Set(set);
          if (next.has(i)) next.delete(i); else next.add(i);
          if (!next.size) { HX.toast('A jump needs at least one slot to jump to', 2600); return; }
          /* the engine reads jump targets only with their jump follow action, so both go in the one call */
          HX.cueSetProps(tid, n, { [field === 'jump_targets' ? 'follow_action' : 'follow_action2']: 'jump', [field]: Array.from(next).sort((a, b) => a - b) });
        });
        row.append(btn);
      }
      return row;
    };

    const head = h('div.cue-props-head', null,
      h('i', { style: { background: (t && t.color) || 'var(--acc)' } }),
      (t ? t.name + ' · ' : '') + 'Slot ' + (n + 1),
      h('small', null, s.name || ''));

    const gridEl = h('div.cue-props-grid');

    /* name */
    const nameInp = h('input', { id: 'cuePropName', type: 'text', 'data-prop': 'name', value: s.name || '' });
    nameInp.addEventListener('change', () => { if (nameInp.value !== (s.name || '')) send('name', nameInp.value); });
    gridEl.append(wrap('cuePropName', 'Name', nameInp, 'Clip name in this slot'));

    /* launch_style */
    const launchStyle = prop(s, 'launchStyle', 'launch_style', 'oneshot');
    gridEl.append(wrap('cuePropStyle', 'Launch style', mkSelect('cuePropStyle', 'launch_style', LAUNCH_STYLES, launchStyle), 'How pressing the slot behaves'));

    /* quantize */
    const quantize = prop(s, 'quantize', 'quantize', 'bar');
    gridEl.append(wrap('cuePropQuant', 'Launch quantise', mkSelect('cuePropQuant', 'quantize', QUANTIZES, quantize), 'When the clip starts after you trigger it'));

    /* follow_action */
    const followAction = prop(s, 'followAction', 'follow_action', 'none');
    gridEl.append(wrap('cuePropFollow', 'Follow action', mkSelect('cuePropFollow', 'follow_action', FOLLOW_ACTIONS, followAction), 'What happens after the clip finishes'));

    if (followAction === 'jump') {
      gridEl.append(h('div.cue-prop', { 'data-info': 'Slots this clip can jump to (1–16)' }, h('label', null, 'Jump targets'), mkJumps('jump_targets', prop(s, 'jumpTargets', 'jump_targets', []))));
    }

    if (followAction !== 'none') {
      const followAction2 = prop(s, 'followAction2', 'follow_action2', 'none');
      gridEl.append(wrap('cuePropFollow2', 'Second follow action', mkSelect('cuePropFollow2', 'follow_action2', FOLLOW_ACTIONS, followAction2), 'Optional alternative follow action'));
      if (followAction2 === 'jump') {
        gridEl.append(h('div.cue-prop', { 'data-info': 'Slots the second follow action can jump to (1–16)' }, h('label', null, 'Second jump targets'), mkJumps('jump_targets2', prop(s, 'jumpTargets2', 'jump_targets2', []))));
      }
      if (followAction2 !== 'none') {
        const prob = prop(s, 'followProbability', 'follow_probability', 0);
        gridEl.append(wrap('cuePropProb', 'Second action chance %', mkNum('cuePropProb', 'follow_probability', prob, 0, 100, 1), 'Chance (0–100%) that the second follow action is taken instead of the first'));
      }
      const count = prop(s, 'followCount', 'follow_count', 1);
      gridEl.append(wrap('cuePropCount', 'Follow after (plays)', mkNum('cuePropCount', 'follow_count', count, 1, 128, 1, { integer: true }), 'Number of plays (1–128) before the follow action runs'));
      /* the engine reports useFollowLength and followLength {bars}; 0 bars means the clip's own length */
      const lenBars = prop(s, 'followLengthBars', 'follow_length_bars', s.useFollowLength && s.followLength ? s.followLength.bars : 0);
      gridEl.append(wrap('cuePropLenBars', 'Follow length (bars)', mkNum('cuePropLenBars', 'follow_length_bars', lenBars, 0, 1024, 1, { integer: true }), 'Length in bars before following (0 = clip length)'));
    }

    /* gain_db */
    const gainDb = prop(s, 'gainDb', 'gain_db', 0);
    gridEl.append(wrap('cuePropGain', 'Gain (dB)', mkNum('cuePropGain', 'gain_db', gainDb, -60, 12, 0.5), 'Clip gain in decibels (-60 to +12 dB)'));

    /* stretchable, tempo, beats */
    const stretchable = !!prop(s, 'stretchable', 'stretchable', false);
    const stretchCb = h('input', { id: 'cuePropStretch', type: 'checkbox', 'data-prop': 'stretchable' });
    stretchCb.checked = stretchable;
    stretchCb.addEventListener('change', () => send('stretchable', stretchCb.checked));
    gridEl.append(wrap('cuePropStretch', 'Time-stretch', stretchCb, 'Match the clip to the session tempo'));

    if (stretchable) {
      const tempo = prop(s, 'tempo', 'tempo', S.session.tempo || 120);
      gridEl.append(wrap('cuePropTempo', 'Clip tempo (BPM)', mkNum('cuePropTempo', 'tempo', tempo, 20, 400, 0.5), 'Original tempo of the clip (20–400 BPM)'));
      /* cue_list reports beats for an audio clip only; a MIDI clip's box starts empty */
      const beats = prop(s, 'beats', 'beats', null);
      gridEl.append(wrap('cuePropBeats', 'Length (beats)', mkNum('cuePropBeats', 'beats', beats, 0, 4096, 0.25, { exclusiveMin: true }), 'Clip length in beats (must be greater than 0, up to 4096)'));
    }

    /* cue_isolated */
    const isolated = !!prop(s, 'cueIsolated', 'cue_isolated', false);
    const isoCb = h('input', { id: 'cuePropIso', type: 'checkbox', 'data-prop': 'cue_isolated' });
    isoCb.checked = isolated;
    isoCb.addEventListener('change', () => send('cue_isolated', isoCb.checked));
    gridEl.append(wrap('cuePropIso', 'Isolate from scenes', isoCb, 'Keep this slot from being triggered or stopped by scenes'));

    propsPanel.append(head, gridEl);
    scheduleDockProps();
    if (keep) {
      const ci = keep.indexOf(':');
      let to = ci < 0 ? propsPanel.querySelector('#' + keep) : null;
      if (ci >= 0) {
        const row = propsPanel.querySelector('[data-prop="' + keep.slice(0, ci) + '"]');
        to = row ? Array.from(row.children).find((b) => b.textContent === keep.slice(ci + 1)) : null;
      }
      if (to && to.focus) to.focus();
    }
  }

  function fmtRemTime(sec) {
    const s = Math.max(0, Math.ceil(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return m + ':' + (r < 10 ? '0' : '') + r;
  }
  function isSlotPlayingState(st) {
    return st === 'running' || st === 'waiting_to_stop' || st === 'waiting_to_switch' || st === 'stopping';
  }
  function isSlotQueuedState(s) {
    const st = s && s.state;
    return !!(s && s.queued) || st === 'waiting_to_start' || st === 'waiting_for_retrigger';
  }
  function isSlotRecordingState(s) {
    const st = s && s.state;
    return st === 'recording' || !!(s && (s.recording || s.recordState === 'recording'));
  }
  function slotPlaybackInfo(tid, n, s, beat) {
    if (!engine) {
      const L = S.launched && S.launched[tid];
      if (!L || L.queued || L.scene !== n) return null;
      const lenB = Math.max(0.25, Number(L.len) || 16);
      const b = Number.isFinite(Number(beat)) ? Number(beat) : (typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0);
      const elapsedB = Math.max(0, b - (Number(L.startBeat) || 0));
      const fraction = ((elapsedB % lenB) / lenB + 1) % 1;
      const playCount = Math.floor(elapsedB / lenB) + 1;
      const tempo = (S.session && Number(S.session.tempo)) || 120;
      const lengthSec = (lenB * 60) / tempo;
      return { fraction, lengthSec, lengthBeats: lenB, remainingSec: Math.max(0, lengthSec * (1 - fraction)), looping: true, playCount };
    }
    if (!s || s.empty || !isSlotPlayingState(s.state)) return null;
    const tempo = (S.session && Number(S.session.tempo)) || 120;
    const t = HX.track ? HX.track(tid) : null;
    const reg = s.regionId && t && Array.isArray(t.clips) ? t.clips.find((c) => c && c.id === s.regionId) : null;
    let lengthBeats = Number(s.beats) > 0 ? Number(s.beats)
      : Number(s.lengthBeats) > 0 ? Number(s.lengthBeats)
      : (reg && Number(reg.len) > 0) ? Number(reg.len)
      : Number(s.lengthSeconds) > 0 ? Number(s.lengthSeconds) * (tempo / 60)
      : (S.sceneBeats && Number(S.sceneBeats[n]) > 0) ? Number(S.sceneBeats[n])
      : 4;
    if (!Number.isFinite(lengthBeats) || lengthBeats <= 0) lengthBeats = 4;
    const lengthSec = Number(s.lengthSeconds) > 0 ? Number(s.lengthSeconds) : (lengthBeats * 60) / tempo;
    const fa = prop(s, 'followAction', 'follow_action', 'none');
    const ls = prop(s, 'launchStyle', 'launch_style', 'oneshot');
    const looping = s.looping !== undefined ? !!s.looping : (s.loop !== undefined ? !!s.loop : (fa === 'again' || ls === 'repeat' || (fa === 'none' && ls !== 'oneshot')));
    const key = tid + ':' + n;
    const now = typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now();
    let ps = slotPlayState[key];
    if (!ps) { ps = { startedAt: now, lastFrac: null, count: 1 }; slotPlayState[key] = ps; }
    let fraction = (C() && typeof C().fraction === 'function') ? C().fraction(s) : null;
    if (fraction == null || !Number.isFinite(fraction)) {
      const rawPos = s.progress != null && Number.isFinite(Number(s.progress))
        ? Number(s.progress)
        : (s.positionFraction != null && Number.isFinite(Number(s.positionFraction)) ? Number(s.positionFraction) : null);
      const rolling = !!(C() && !C().error && (C().rolling || (HX.T && HX.T.playing)));
      if (rawPos != null) {
        const dt = (rolling && C().at) ? Math.max(0, (now - C().at) / 1000) : 0;
        const f = rawPos + (lengthSec > 0 ? dt / lengthSec : 0);
        fraction = looping ? ((f % 1) + 1) % 1 : Math.min(1, Math.max(0, f));
      } else {
        const dt = Math.max(0, (now - ps.startedAt) / 1000);
        const f = lengthSec > 0 ? dt / lengthSec : 0;
        fraction = looping ? ((f % 1) + 1) % 1 : Math.min(1, Math.max(0, f));
      }
    }
    let playCount;
    if (Number(s.playCount) > 0) playCount = Math.floor(Number(s.playCount));
    else if (Number(s.loopCount) > 0) playCount = Math.floor(Number(s.loopCount));
    else {
      if (ps.lastFrac != null && fraction < ps.lastFrac - 0.35) ps.count += 1;
      ps.lastFrac = fraction;
      playCount = ps.count;
    }
    const remainingSec = Math.max(0, lengthSec * (1 - fraction));
    return { fraction, lengthSec, lengthBeats: Math.round(lengthBeats * 100) / 100, remainingSec, looping, playCount };
  }
  function paintStatusRef(ref, info) {
    if (!ref) return;
    if (!info) {
      if (ref._active) {
        ref._active = false;
        ref.cell.classList.remove('playing', 'group-playing');
        if (ref.info && ref.info.dataset) ref.info.dataset.mode = '';
      }
      return;
    }
    const mode = ref.isGroup ? 'group' : (info.looping ? 'loop' : 'oneshot');
    if (!ref._active || ref._mode !== mode) {
      ref._active = true;
      ref._mode = mode;
      ref.cell.classList.add('playing');
      ref.cell.classList.toggle('group-playing', !!ref.isGroup);
      if (ref.info && ref.info.dataset) ref.info.dataset.mode = mode;
    }
    const frac = Math.max(0, Math.min(1, Number(info.fraction) || 0));
    if (mode === 'loop' || mode === 'group') {
      const deg = (frac * 360).toFixed(1) + 'deg';
      if (ref._deg !== deg && ref.pie && ref.pie.style && ref.pie.style.setProperty) {
        ref._deg = deg;
        ref.pie.style.setProperty('--pie-deg', deg);
      }
      if (mode === 'loop') {
        const cntTxt = String(info.playCount || 1);
        if (ref._cnt !== cntTxt && ref.cnt) { ref._cnt = cntTxt; ref.cnt.textContent = cntTxt; }
        const lenTxt = String(Math.round(info.lengthBeats || 4));
        if (ref._len !== lenTxt && ref.len) { ref._len = lenTxt; ref.len.textContent = lenTxt; }
      }
    } else {
      const pct = (frac * 100).toFixed(1) + '%';
      if (ref._bw !== pct && ref.barFill && ref.barFill.style) { ref._bw = pct; ref.barFill.style.width = pct; }
      const remTxt = fmtRemTime(info.remainingSec);
      if (ref._rem !== remTxt && ref.rem) { ref._rem = remTxt; ref.rem.textContent = remTxt; }
    }
  }

  /* the stop buttons & Ableton-style Track Status fields under the grid: one per track, and Stop all under the scenes */
  function stopRow(tracks, row, stopAll, when) {
    tracks.forEach((t, ti) => {
      const isGrp = !!(t.isGroup || (HX.groups && HX.groups.ofBus && HX.groups.ofBus(t)));
      const stopSq = h('b.stop-sq');
      const cntEl = h('span.tstat-cnt');
      const pieEl = h('i.tstat-pie');
      const lenEl = h('span.tstat-len');
      const barFill = h('i.tstat-bar-fill');
      const barEl = h('span.tstat-bar', null, barFill);
      const remEl = h('span.tstat-rem');
      const infoEl = h('span.tstat-info', { 'aria-hidden': 'true' }, cntEl, pieEl, lenEl, barEl, remEl);
      const stopFn = () => {
        const grp = HX.groups && HX.groups.ofBus && HX.groups.ofBus(t);
        if (grp && Array.isArray(grp.members) && grp.members.length) grp.members.forEach((m) => HX.stopTrackClip(m.trackId));
        else HX.stopTrackClip(t.id);
      };
      const el = h('div.stoprow.tstat', { onclick: stopFn, 'data-info': 'Track status & stop ' + t.name + ' clip' + (when || '') }, stopSq, infoEl);
      el._launch = stopFn;
      cell(el, null, row, ti, 'Stop the clip of ' + t.name, 'stop:' + t.id);
      statusRefs[t.id] = { cell: el, stopSq, info: infoEl, cnt: cntEl, pie: pieEl, len: lenEl, bar: barEl, barFill, rem: remEl, isGroup: isGrp, _active: false, _mode: '' };
      grid.append(el);
    });
    const allSq = h('b.stop-sq');
    const allBadge = h('span.tstat-all-cnt');
    const all = h('div.stoprow.tstat.stoprow-all', { onclick: stopAll, 'data-info': 'Stop all clips' + (when || '') }, allSq, allBadge);
    all._launch = stopAll;
    cell(all, null, row, tracks.length, 'Stop all clips', 'stop:all');
    statusRefs.__all = { cell: all, stopSq: allSq, badge: allBadge, _cnt: -1 };
    grid.append(all);
  }
  function cell(el, t, row, col, label, key) {
    el.dataset.key = key || t.id + ':' + row;
    if (t) el.dataset.tid = t.id;
    el.classList.add('cell-k');
    navEls[el.dataset.key] = el;
    el.dataset.label = label;
    el.setAttribute('role', 'button');
    el.setAttribute('aria-label', label);
    el.tabIndex = -1;
    (cells[row] || (cells[row] = []))[col] = el;
  }
  /* one slot holds the Tab stop: the one last focused, else the first */
  function rove() {
    let keep = focusKey && navEls[focusKey];
    if (!keep) { keep = cells[0] && cells[0][0]; focusKey = keep ? keep.dataset.key : null; }
    for (const k in navEls) navEls[k].tabIndex = navEls[k] === keep ? 0 : -1;
  }
  /* a region chip picked by keyboard (or a click): Enter on a slot puts it there, the same call as a drop */
  function setPick(p) {
    pick = p;
    if (strip) strip.querySelectorAll('.cue-chip').forEach((c) => c.setAttribute('aria-pressed', String(!!(p && c.getAttribute('data-rid') === p.regionId))));
  }
  function where(el) {
    for (let r = 0; r < cells.length; r++) { const c = (cells[r] || []).indexOf(el); if (c >= 0) return [r, c]; }
    return null;
  }
  function slotKey(e) {
    const el = e.target;
    if (!el.classList || !el.classList.contains('cell-k') || e.altKey || e.metaKey || e.ctrlKey) return;
    const k = e.key;
    /* Space launches only when the user Tabbed into the grid; after a mouse click, Space stays play/pause transport.
       Arrows, Home/End/PageUp/PageDown, Enter, Delete/Backspace and Escape always work on the focused grid cell. */
    if (k === ' ' && HX.keyboardFocus && !HX.keyboardFocus()) return;
    const at = where(el); if (!at) return;
    let r = at[0], c = at[1];
    if (k === 'Escape' && pick) { e.preventDefault(); e.stopPropagation(); setPick(null); HX.toast('Let go of the region'); return; }
    if (k === 'Enter' && pick && el.classList.contains('slot') && engine) {
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      const p = pick, tid = el.dataset.tid, n = +el.dataset.key.slice(el.dataset.key.lastIndexOf(':') + 1);
      setPick(null);
      HX.cuePut(tid, n, p.regionId);                   /* the same call, toasts and unsaved mark as a drop on the slot */
      return;
    }
    if (k === 'Enter' || k === ' ') {
      e.preventDefault(); e.stopPropagation();
      if (!e.repeat) {
        if (typeof el._launch === 'function') el._launch();
        else el.click();
      }
      return;
    }
    if (k === 'Delete' || k === 'Backspace') {
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      const x = el.querySelector('.cue-x');
      if (x) x.click();                                /* the slot's own ×: the same call, toast and unsaved mark */
      else if (el.classList.contains('clip')) HX.toast('Slots are cleared on the engine (the demo song keeps its clips)');
      return;
    }
    const row = (i) => cells[i] || [];
    if (k === 'ArrowUp') r = Math.max(0, r - 1);
    else if (k === 'ArrowDown') r = Math.min(cells.length - 1, r + 1);
    else if (k === 'ArrowLeft') c = Math.max(0, c - 1);
    else if (k === 'ArrowRight') c = Math.min(row(r).length - 1, c + 1);
    else if (k === 'Home') { c = 0; if (e.shiftKey) r = 0; }
    else if (k === 'End') { c = row(r).length - 1; if (e.shiftKey) r = cells.length - 1; }
    else if (k === 'PageUp') r = 0;
    else if (k === 'PageDown') r = cells.length - 1;
    else return;                                       /* 1-8, M, S, ? and the rest stay the page's keys */
    e.preventDefault(); e.stopPropagation();
    const to = row(r)[Math.min(c, row(r).length - 1)];
    if (to && to !== el) {
      focusKey = to.dataset.key; rove(); to.focus(); to.scrollIntoView({ block: 'nearest', inline: 'nearest' });
      if (to.dataset.tid && HX.select) {
        const key = to.dataset.key;
        if (!e.shiftKey) selectedSlots.clear();
        selectedSlots.add(key);
        if (engine && to.classList.contains('clip') && !to.classList.contains('group-slot')) {
          HX.select(to.dataset.tid, 'cue:' + key);
        } else if (!engine && to.classList.contains('clip')) {
          const rIdx = +key.slice(key.lastIndexOf(':') + 1);
          const allTracks = S.session && S.session.tracks ? S.session.tracks : [];
          const ti = allTracks.findIndex((tr) => tr && tr.id === to.dataset.tid);
          const dSlot = S.scenes && S.scenes[rIdx] && S.scenes[rIdx].slots && S.scenes[rIdx].slots[ti];
          HX.select(to.dataset.tid, dSlot ? dSlot.clipId : null);
        } else if (to.dataset.tid !== S.ui.trackId) {
          HX.select(to.dataset.tid);
        }
      }
    }
  }
  /* what a screen reader hears follows the lights: queued, playing, stopping */
  function speak(el) {
    const st = el.classList.contains('stopping') ? ', stopping' : el.classList.contains('playing') ? ', playing' : el.classList.contains('queued') ? ', queued' : '';
    const v = (el.dataset.label || '') + st;
    if (el.getAttribute('aria-label') !== v) el.setAttribute('aria-label', v);
  }

  function renderStrip() {
    if (!engine || !strip) return;
    if (inDjHost() || (root && root.dataset.showRegions !== '1')) {
      strip.hidden = true;
      strip.innerHTML = '';
      return;
    }
    strip.innerHTML = '';
    const t = HX.track(S.ui.trackId);
    const clips = t && t.real && t.clips ? t.clips.filter((c) => c.real && !c.temp && (c.kind === 'audio' || c.kind === 'midi')) : [];
    strip.append(h('span.label', null, t ? t.name + ' regions' : 'Select a track'));
    const others = clips.length || !t ? [] : C().columns().filter((o) => o.id !== t.id && (o.clips || []).some((c) => c.real && !c.temp && (c.kind === 'audio' || c.kind === 'midi'))).map((o) => o.name);
    if (!clips.length) strip.append(h('span.hint', null, t ? 'no regions on this track' + (others.length ? ' (regions are on ' + others.join(', ') + ': select one of those)' : ': drop an audio file from the Finder on a slot instead') : ''));
    clips.slice(0, 60).forEach((c) => {
      const chip = h('button.cue-chip', { type: 'button', draggable: 'true', style: { '--c': t.color }, 'data-rid': c.id, 'aria-pressed': String(!!(pick && pick.regionId === c.id)),
        'aria-label': 'Region ' + c.name + ' of ' + t.name + ': Enter picks it, then Enter on a slot puts it there',
        'data-info': 'Drag ' + c.name + ' onto a slot, or press it (Enter) and then Enter on a slot: a copy goes into it (trimming the region later does not change the clip)' }, c.name);
      chip.addEventListener('dragstart', (e) => { e.dataTransfer.setData('application/x-hx-region', c.id); e.dataTransfer.effectAllowed = 'copy'; });
      chip.addEventListener('click', () => {
        if (pick && pick.regionId === c.id) { setPick(null); return; }
        setPick({ regionId: c.id, name: c.name });
        HX.toast('Picked ' + c.name + ': press Enter on a slot to put it there (Esc lets go)', 3600);
        const back = navEls[focusKey]; if (back) back.focus();   /* back to the grid, where the arrows choose the slot */
      });
      strip.append(chip);
    });
    if (clips.length > 60) strip.append(h('span.hint', null, '+ ' + (clips.length - 60) + ' more'));
    if (C().error) strip.append(h('span.hint.err', null, 'cue slots: ' + C().error));
    strip.hidden = !t || !!t.isMaster || (!clips.length && !C().error);
  }

  function findSend(t, re, fallbackIdx) {
    const list = Array.isArray(t && t.sends) ? t.sends : [];
    const byName = list.find((s) => s && re.test(s.name || ''));
    if (byName) return byName;
    if (list[fallbackIdx]) return list[fallbackIdx];
    return null;
  }

  function makeMiniFader(t, labelPrefix) {
    const cap = h('div.cap');
    const fill = h('div.fill');
    const fader = h('div.sg-fader', {
      style: { '--c': t.color || 'var(--acc)' },
      'data-info': labelPrefix + ' volume · drag up/down, shift = fine, double-click = 0 dB',
      title: labelPrefix + ' volume (drag up/down · double-click 0 dB)',
    }, h('div.track'), fill, cap);
    HX.bindDrag(fader, () => ({ trackId: t.id, param: 'fader' }), {
      toPos: HX.dbToPos,
      fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10,
      get sens() { return 1 / Math.max(40, (fader.clientHeight || 64) - 8); },
      reset: 0,
      label: (o, v) => labelPrefix + ' volume ' + HX.fmtDb(v) + ' dB',
    });
    return { fader, cap, fill };
  }

  function renderMix(tracks) {
    mix.innerHTML = ''; mixRefs = {};
    tracks.forEach((t) => {
      const r = {};
      const revSend = findSend(t, /reverb|hall|room|plate|verb/i, 0);
      const dlySend = findSend(t, /delay|echo|dub|tape/i, 1);

      /* 3 mini knobs: Reverb send, Delay send, Pan */
      r.revK = h('div.knob.sm', {
        style: { '--c': '#8eaab8' },
        'data-info': t.name + ' Reverb send · drag up/down, double-click = off',
        title: 'Reverb Send',
      });
      r.dlyK = h('div.knob.sm', {
        style: { '--c': '#b098f0' },
        'data-info': t.name + ' Delay send · drag up/down, double-click = off',
        title: 'Delay Send',
      });
      r.panK = h('div.knob.sm.bi', {
        style: { '--c': 'var(--acc)' },
        'data-info': t.name + ' Pan · drag up/down, double-click = centre',
        title: 'Pan',
      });
      if (revSend) {
        r.revIdx = revSend.index;
        HX.bindDrag(r.revK, () => ({ trackId: t.id, param: 'send', key: revSend.index }), {
          toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10,
          sens: 0.005, reset: -193, label: (o, val) => t.name + ' → ' + revSend.name + ' ' + HX.fmtDb(val) + ' dB',
        });
      }
      if (dlySend) {
        r.dlyIdx = dlySend.index;
        HX.bindDrag(r.dlyK, () => ({ trackId: t.id, param: 'send', key: dlySend.index }), {
          toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10,
          sens: 0.005, reset: -193, label: (o, val) => t.name + ' → ' + dlySend.name + ' ' + HX.fmtDb(val) + ' dB',
        });
      }
      HX.bindDrag(r.panK, () => ({ trackId: t.id, param: 'pan' }), {
        min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0, label: (o, v) => t.name + ' pan ' + HX.fmtPan(v),
      });

      const knobsRow = h('div.sg-knobs', null,
        h('div.sg-kitem', null, h('span.sg-klbl', null, 'Rev'), r.revK),
        h('div.sg-kitem', null, h('span.sg-klbl', null, 'Dly'), r.dlyK),
        h('div.sg-kitem', null, h('span.sg-klbl', null, 'Pan'), r.panK));

      /* Mini vertical fader + live meter + readouts + M/S */
      const mf = makeMiniFader(t, t.name);
      r.fader = mf.fader; r.cap = mf.cap; r.fill = mf.fill;
      r.meter = h('canvas.sg-meter');
      r.vol = h('span.val');
      r.pan = h('span.val.sg-pan-read');
      r.m = h('button.tog.m', { 'aria-label': 'Mute ' + t.name, onclick: (e) => { e.stopPropagation(); HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name); } }, 'M');
      r.s = h('button.tog.s', { 'aria-label': 'Solo ' + t.name, 'data-info': 'Solo · Alt-click for exclusive solo', onclick: (e) => { e.stopPropagation(); HX.soloTrack(t, !!e.altKey); } }, 'S');
      HX.bindDrag(r.vol, () => ({ trackId: t.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: 0, label: (o, v) => t.name + ' volume ' + HX.fmtDb(v) + ' dB' });
      HX.bindDrag(r.pan, () => ({ trackId: t.id, param: 'pan' }), { min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0, label: (o, v) => t.name + ' pan ' + HX.fmtPan(v) });

      const faderRow = h('div.sg-fader-row', null,
        h('div.sg-ctl-col', null,
          h('div.sg-top-reads', null, r.vol, r.pan),
          knobsRow,
          h('div.sg-togs', null, r.m, r.s)),
        h('div.sg-fader-stage', null, r.meter, r.fader));

      const cellEl = h('div.cell.trk-cell' + (HX.isTrackSelected(t.id) ? '.sel' : ''), {
        'data-tid': t.id,
        onpointerdown: (e) => { if (!e.target.closest || !e.target.closest('button')) HX.selectPress(e, t.id); },
      }, faderRow);
      r.cell = cellEl;
      mix.append(cellEl);
      mixRefs[t.id] = r; sync(t);
    });
    const m = S.session.master;
    const mf = makeMiniFader(m, 'Master');
    const r = {
      fader: mf.fader, cap: mf.cap, fill: mf.fill,
      meter: h('canvas.sg-meter', { style: { width: '9px' } }),
      vol: h('span.val.sg-master-vol'),
    };
    HX.bindDrag(r.vol, () => ({ trackId: m.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: 0, label: (o, v) => 'Master volume ' + HX.fmtDb(v) + ' dB' });
    mix.append(h('div.cell.master-cell', {
      style: { width: SCN + 'px', flexBasis: SCN + 'px' },
      'data-info': 'Master output · double-click to open Master device chain',
      onclick: () => { if (S.session && S.session.master && HX.select) HX.select(S.session.master.id); },
      ondblclick: (e) => {
        if (e && e.target && e.target.closest && e.target.closest('.sg-fader, .sg-master-vol, .val, button, input')) return;
        if (HX.openMasterDevices) HX.openMasterDevices();
      },
    },
      h('div.sg-fader-row', null,
        h('div.sg-m-meta', null,
          h('span.label', null, 'Master'),
          r.vol,
          h('span.sg-m-sub', null, 'Out 1/2')),
        h('div.sg-fader-stage', null, r.meter, r.fader))));
    mixRefs[m.id] = r; sync(m);
    if (scrollBox) mix.scrollLeft = scrollBox.scrollLeft;
    if (root && root._syncMixScrollbar) root._syncMixScrollbar();
  }
  function sync(t) {
    const r = mixRefs[t.id]; if (!r) return;
    r.vol.textContent = HX.fmtDb(t.faderDb);
    const pos = HX.dbToPos ? HX.dbToPos(t.faderDb) : 0.75;
    if (r.cap) r.cap.style.top = 'calc(6px + (100% - 12px) * ' + (1 - pos).toFixed(4) + ')';
    if (r.fill) r.fill.style.height = (pos * 100).toFixed(2) + '%';
    HX.markHeld(r.vol, { trackId: t.id, param: 'fader' }); HX.markHeld(r.pan, { trackId: t.id, param: 'pan' });
    if (r.pan) r.pan.textContent = HX.fmtPan(t.pan);
    if (r.panK) {
      r.panK.style.setProperty('--v', (((t.pan || 0) + 1) / 2).toFixed(3));
      r.panK.title = 'Pan: ' + HX.fmtPan(t.pan);
    }
    if (r.revK && r.revIdx !== undefined) {
      const sv = (t.sends || []).find((x) => x.index === r.revIdx);
      const db = sv ? sv.db : -193;
      r.revK.style.setProperty('--v', (HX.dbToPos ? HX.dbToPos(db) : 0).toFixed(3));
      r.revK.title = 'Reverb: ' + HX.fmtDb(db) + ' dB';
    }
    if (r.dlyK && r.dlyIdx !== undefined) {
      const sv = (t.sends || []).find((x) => x.index === r.dlyIdx);
      const db = sv ? sv.db : -193;
      r.dlyK.style.setProperty('--v', (HX.dbToPos ? HX.dbToPos(db) : 0).toFixed(3));
      r.dlyK.title = 'Delay: ' + HX.fmtDb(db) + ' dB';
    }
    r.m && r.m.classList.toggle('on', t.mute);
    r.s && r.s.classList.toggle('on', t.solo);
    r.cell && r.cell.classList.toggle('sel', HX.isTrackSelected(t.id));
  }

  function syncLaunch() {
    if (engine) return syncEngine();
    playingSlotKeys = [];
    playingStatusTids = [];
    const playTracks = new Set(), queuedTracks = new Set();
    const scenePlayCounts = {}, sceneQueuedCounts = {};
    for (const k in slotEls) {
      const el = slotEls[k];
      el.classList.remove('playing', 'queued', 'stopping', 'recording', 'sel');
      const meta = slotMeta[k];
      if (meta && meta.prog && meta.prog._pw && meta.prog._pw !== '0') { meta.prog._pw = '0'; meta.prog.style.width = '0'; }
    }
    const beat = typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0;
    for (const tid in S.launched) {
      const L = S.launched[tid], key = tid + ':' + L.scene, el = slotEls[key];
      if (el) el.classList.add(L.queued ? 'queued' : 'playing');
      if (L.queued) {
        queuedTracks.add(tid);
        sceneQueuedCounts[L.scene] = (sceneQueuedCounts[L.scene] || 0) + 1;
      } else {
        playTracks.add(tid);
        scenePlayCounts[L.scene] = (scenePlayCounts[L.scene] || 0) + 1;
        playingSlotKeys.push({ key, tid, row: L.scene, srcTid: tid });
        playingStatusTids.push({ tid, srcTid: tid, row: L.scene });
        const info = slotPlaybackInfo(tid, L.scene, null, beat);
        const meta = slotMeta[key];
        if (info && meta && meta.prog) {
          const nw = (info.fraction * 100).toFixed(2) + '%';
          meta.prog._pw = nw; meta.prog.style.width = nw;
        }
        paintStatusRef(statusRefs[tid], info);
      }
    }
    for (const tid in statusRefs) {
      if (tid === '__all') continue;
      if (!playTracks.has(tid)) paintStatusRef(statusRefs[tid], null);
      statusRefs[tid].cell.classList.remove('queued-stop');
    }
    if (statusRefs.__all) {
      const cnt = playTracks.size;
      statusRefs.__all.cell.classList.toggle('has-playing', cnt > 0);
      if (statusRefs.__all._cnt !== cnt) {
        statusRefs.__all._cnt = cnt;
        statusRefs.__all.badge.textContent = cnt > 0 ? cnt + ' playing' : '';
      }
    }
    S.scenes.forEach((sc, si) => S.session.tracks.forEach((t, ti) => { const k = t.id + ':' + si, el = slotEls[k]; if (el && ((sc.slots[ti] && sc.slots[ti].clipId === S.ui.clipId) || selectedSlots.has(k))) el.classList.add('sel'); }));
    for (const k in slotEls) speak(slotEls[k]);
    for (const tid in colHeadEls) {
      const el = colHeadEls[tid];
      el.classList.toggle('sel', HX.isTrackSelected(tid));
      el.classList.toggle('playing', playTracks.has(tid));
      el.classList.toggle('queued', queuedTracks.has(tid));
    }
    for (const id in mixRefs) {
      if (mixRefs[id] && mixRefs[id].cell) mixRefs[id].cell.classList.toggle('sel', HX.isTrackSelected(id));
    }
    for (const si in sceneEls) {
      sceneEls[si].classList.toggle('playing', !!(scenePlayCounts[si] > 0));
      sceneEls[si].classList.toggle('queued', !!(sceneQueuedCounts[si] > 0));
    }
  }

  function syncEngine() {
    playingSlotKeys = [];
    playingStatusTids = [];
    const activeSlotMap = {};     /* tid -> { row, slot } */
    const queuedTrackSet = new Set();
    const stoppingTrackSet = new Set();
    const scenePlayCounts = {}, sceneQueuedCounts = {};
    const liveKeys = new Set();

    /* First pass: collect real track playback states */
    for (const k in slotMeta) {
      const m = slotMeta[k];
      if (m.isGroup) continue;
      const s = C().slot(m.tid, m.row);
      const playing = !!(s && !s.empty && isSlotPlayingState(s.state));
      const queued = !!(s && !s.empty && isSlotQueuedState(s));
      const stopping = !!(s && !s.empty && (s.state === 'waiting_to_stop' || s.state === 'waiting_to_switch'));
      const recording = !!(s && !s.empty && isSlotRecordingState(s));
      m.el.classList.toggle('playing', playing);
      m.el.classList.toggle('queued', queued);
      m.el.classList.toggle('stopping', stopping);
      m.el.classList.toggle('recording', recording);
      m.el.classList.toggle('sel', S.ui.clipId === 'cue:' + k || selectedSlots.has(k));
      if (playing) {
        liveKeys.add(k);
        activeSlotMap[m.tid] = { row: m.row, slot: s };
        scenePlayCounts[m.row] = (scenePlayCounts[m.row] || 0) + 1;
        playingSlotKeys.push({ key: k, tid: m.tid, row: m.row, srcTid: m.tid });
        const info = slotPlaybackInfo(m.tid, m.row, s);
        if (info && m.prog) {
          const nw = (info.fraction * 100).toFixed(2) + '%';
          if (m.prog._pw !== nw) { m.prog._pw = nw; m.prog.style.width = nw; }
        }
      } else if (m.prog && m.prog._pw && m.prog._pw !== '0') {
        m.prog._pw = '0'; m.prog.style.width = '0';
      }
      if (queued) {
        queuedTrackSet.add(m.tid);
        sceneQueuedCounts[m.row] = (sceneQueuedCounts[m.row] || 0) + 1;
      }
      if (s && s.state === 'waiting_to_stop') stoppingTrackSet.add(m.tid);
      speak(m.el);
    }

    /* Clean play-count state for slots no longer playing */
    for (const k in slotPlayState) {
      if (!liveKeys.has(k)) delete slotPlayState[k];
    }

    /* Second pass: update Group slots (reflecting children playing/queued/stopping even when folded) */
    const groupPlayingSrc = {};   /* gid -> { tid, row, slot } */
    const groupQueuedSet = new Set();
    const groupStoppingSet = new Set();
    for (const k in slotMeta) {
      const m = slotMeta[k];
      if (!m.isGroup || !m.grp) continue;
      let anyPlay = false, anyQueue = false, anyStop = false, firstPlay = null;
      const members = m.grp.members || [];
      for (let mi = 0; mi < members.length; mi++) {
        const mtid = members[mi].trackId;
        const ms = C().slot(mtid, m.row);
        if (!ms || ms.empty) continue;
        if (isSlotPlayingState(ms.state)) { anyPlay = true; if (!firstPlay) firstPlay = { tid: mtid, row: m.row, slot: ms }; }
        if (isSlotQueuedState(ms)) anyQueue = true;
        if (ms.state === 'waiting_to_stop' || ms.state === 'waiting_to_switch') anyStop = true;
      }
      m.el.classList.toggle('playing', anyPlay);
      m.el.classList.toggle('queued', anyQueue);
      m.el.classList.toggle('stopping', anyStop);
      m.el.classList.toggle('sel', selectedSlots.has(k));
      if (anyPlay && firstPlay) {
        if (!groupPlayingSrc[m.tid]) groupPlayingSrc[m.tid] = firstPlay;
        playingSlotKeys.push({ key: k, tid: m.tid, row: m.row, srcTid: firstPlay.tid });
        const info = slotPlaybackInfo(firstPlay.tid, firstPlay.row, firstPlay.slot);
        if (info && m.prog) {
          const nw = (info.fraction * 100).toFixed(2) + '%';
          if (m.prog._pw !== nw) { m.prog._pw = nw; m.prog.style.width = nw; }
        }
      } else if (m.prog && m.prog._pw && m.prog._pw !== '0') {
        m.prog._pw = '0'; m.prog.style.width = '0';
      }
      if (anyQueue) groupQueuedSet.add(m.tid);
      if (anyStop) groupStoppingSet.add(m.tid);
      speak(m.el);
    }

    /* Also check folded groups whose members play in any row */
    for (const tid in colHeadEls) {
      const t = HX.track ? HX.track(tid) : null;
      const grp = t && t.isGroup && HX.groups && HX.groups.ofBus ? HX.groups.ofBus(t) : null;
      if (grp && !groupPlayingSrc[tid]) {
        for (const mem of (grp.members || [])) {
          const mt = C().tracks && C().tracks[mem.trackId];
          if (!mt || !mt.slots) continue;
          for (const rk in mt.slots) {
            const ms = mt.slots[rk];
            if (ms && !ms.empty && isSlotPlayingState(ms.state)) {
              groupPlayingSrc[tid] = { tid: mem.trackId, row: +rk, slot: ms };
              break;
            }
          }
          if (groupPlayingSrc[tid]) break;
        }
      }
    }

    /* Update track headers, Track Status indicators, mini-mixer selection, and scene lights */
    let totalPlaying = 0;
    for (const tid in statusRefs) {
      if (tid === '__all') continue;
      const ref = statusRefs[tid];
      if (ref.isGroup) {
        const gsrc = groupPlayingSrc[tid];
        if (gsrc) {
          playingStatusTids.push({ tid, srcTid: gsrc.tid, row: gsrc.row });
          paintStatusRef(ref, slotPlaybackInfo(gsrc.tid, gsrc.row, gsrc.slot));
        } else {
          paintStatusRef(ref, null);
        }
        ref.cell.classList.toggle('queued-stop', groupStoppingSet.has(tid));
      } else {
        const act = activeSlotMap[tid];
        if (act) {
          totalPlaying += 1;
          playingStatusTids.push({ tid, srcTid: tid, row: act.row });
          paintStatusRef(ref, slotPlaybackInfo(tid, act.row, act.slot));
        } else {
          paintStatusRef(ref, null);
        }
        ref.cell.classList.toggle('queued-stop', stoppingTrackSet.has(tid));
      }
    }
    if (statusRefs.__all) {
      statusRefs.__all.cell.classList.toggle('has-playing', totalPlaying > 0);
      if (statusRefs.__all._cnt !== totalPlaying) {
        statusRefs.__all._cnt = totalPlaying;
        statusRefs.__all.badge.textContent = totalPlaying > 0 ? totalPlaying + ' playing' : '';
      }
    }
    for (const tid in colHeadEls) {
      const el = colHeadEls[tid];
      const isPlay = !!(activeSlotMap[tid] || groupPlayingSrc[tid]);
      const isQueue = queuedTrackSet.has(tid) || groupQueuedSet.has(tid);
      el.classList.toggle('sel', HX.isTrackSelected(tid));
      el.classList.toggle('playing', isPlay);
      el.classList.toggle('queued', isQueue);
    }
    for (const id in mixRefs) {
      if (mixRefs[id] && mixRefs[id].cell) mixRefs[id].cell.classList.toggle('sel', HX.isTrackSelected(id));
    }
    for (const rn in sceneEls) {
      sceneEls[rn].classList.toggle('playing', !!(scenePlayCounts[rn] > 0));
      sceneEls[rn].classList.toggle('queued', !!(sceneQueuedCounts[rn] > 0));
    }
  }

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('keydown', (e) => {
      if (!grid || !S.ui || S.ui.view !== 'session') return;
      if (e.altKey || e.metaKey || e.ctrlKey) return;
      if (HX.modalOpen && HX.modalOpen()) return;
      const act = document.activeElement;
      if (act && grid.contains(act)) return; /* handled directly by grid's slotKey */
      const tag = act && act.tagName ? String(act.tagName).toUpperCase() : '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (act && act.isContentEditable)) return;
      if (act && act.closest && act.closest('#devices, .cue-props, .modal, .menu-pop, .top-pop')) return;
      const k = e.key;
      if (k !== 'Enter' && k !== 'ArrowUp' && k !== 'ArrowDown' && k !== 'ArrowLeft' && k !== 'ArrowRight') return;
      const target = (focusKey && navEls[focusKey]) || (cells[0] && cells[0][0]);
      if (!target) return;
      slotKey({
        target,
        key: k,
        shiftKey: !!e.shiftKey,
        altKey: !!e.altKey,
        metaKey: !!e.metaKey,
        ctrlKey: !!e.ctrlKey,
        repeat: !!e.repeat,
        preventDefault: () => e.preventDefault(),
        stopPropagation: () => { e.stopPropagation(); if (e.stopImmediatePropagation) e.stopImmediatePropagation(); },
      });
    });
  }

  HX.on('launch', () => grid && syncLaunch());
  HX.on('select', () => { if (!grid) return; syncLaunch(); if (engine) { renderStrip(); renderProps(); } });
  HX.on('bottom', () => { if (grid && engine) { renderProps(); scheduleDockProps(); } });
  HX.on('param', (op) => {
    const t = HX.track(op.trackId);
    if (!t) return;
    sync(t);
    if (op.param === 'arm' && grid) {
      for (const k in slotMeta) {
        const m = slotMeta[k];
        if (m.tid === t.id && !m.isGroup && m.el.classList.contains('empty')) {
          m.el.classList.toggle('armed', !!(t.arm && !m.el.classList.contains('no-stop')));
        }
      }
    }
  });
  HX.on('session', () => root && render());
  HX.on('session-light', () => root && render());
  HX.on('live', () => root && live() !== engine && render());
  HX.on('cues-structure', () => root && render());
  HX.on('regions', () => { if (grid && engine) renderStrip(); });
  HX.on('view', (v) => {
    if ((v === 'session' || v === 'dj') && grid) {
      if (engine) renderStrip();
      else if (strip) strip.hidden = true;
      render();
      if (HX.fitSession) requestAnimationFrame(() => HX.fitSession({ auto: true }));
    }
  });
  HX.on('cues-error', () => { if (grid && engine) renderStrip(); });
  HX.on('cues', () => { if (!grid) return; if (live() !== engine) render(); else syncLaunch(); });
  HX.on('scale', () => {
    if (!root) return;
    if (root._reclampMixHeight) root._reclampMixHeight();
    if (root._fitSceneRows) root._fitSceneRows();
    if (root._syncMixScrollbar) root._syncMixScrollbar();
  });

  const mctx = new WeakMap();
  HX.onFrame((beat) => {
    const djPeekSession = S.ui.view === 'dj' && HX.djState && HX.djState.peek === 'session';
    if ((S.ui.view !== 'session' && !djPeekSession) || !grid) return;
    // Batch layout reads BEFORE style mutations so Session view never triggers 60fps synchronous reflow
    const meterJobs = [];
    for (const id in mixRefs) {
      const cv = mixRefs[id].meter, t = HX.track(id);
      if (!t || !cv) continue;
      const mw = cv._mwCached || (cv._mwCached = Math.max(6, Math.round(cv.clientWidth || 7)));
      const mh = cv._mhCached || (cv._mhCached = Math.max(22, Math.round(cv.clientHeight || 64)));
      meterJobs.push({ cv, mw, mh, m: t.mute ? { l: -100, r: -100, pk: -100, pkL: -100, pkR: -100, clip: false } : t.meter });
    }
    /* O(active) per-frame updates: only update actively playing slots and track status indicators (zero DOM queries or rebuilds) */
    for (let pi = 0; pi < playingSlotKeys.length; pi++) {
      const item = playingSlotKeys[pi];
      const meta = slotMeta[item.key];
      if (!meta || !meta.prog) continue;
      const s = engine ? C().slot(item.srcTid, item.row) : null;
      const info = slotPlaybackInfo(item.srcTid, item.row, s, beat);
      const nextW = info ? (info.fraction * 100).toFixed(2) + '%' : '0';
      if (meta.prog._pw !== nextW) { meta.prog._pw = nextW; meta.prog.style.width = nextW; }
    }
    for (let si = 0; si < playingStatusTids.length; si++) {
      const item = playingStatusTids[si];
      const ref = statusRefs[item.tid];
      if (!ref) continue;
      const s = engine ? C().slot(item.srcTid, item.row) : null;
      paintStatusRef(ref, slotPlaybackInfo(item.srcTid, item.row, s, beat));
    }
    for (let i = 0; i < meterJobs.length; i++) {
      const { cv, mw, mh, m } = meterJobs[i];
      let c = mctx.get(cv);
      if (!c || cv._mw !== mw || cv._mh !== mh) {
        cv.style.width = ''; cv.style.height = '';
        c = HX.fitCanvas(cv, mw, mh);
        cv.style.width = ''; cv.style.height = '';
        cv._mw = mw; cv._mh = mh;
        mctx.set(cv, c); HX.watchVisible(cv); cv._ep = -1;
      }
      HX.drawMeterIfChanged(cv, c, mw, mh, m, { noTicks: true });
    }
  });
})();
