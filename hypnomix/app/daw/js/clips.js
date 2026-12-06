/* HypnoMix · Session view: clip grid (tracks × scenes), launches quantised to the next bar.
   On the engine (cues.js): the tracks' real cue slots (cue_list), launched with cue_launch / scene_launch / cue_stop,
   filled by dragging a region from the strip under the grid (or an audio file) onto a slot (cue_set_clip).
   On the mock session: scenes from the arrangement's sections, launched locally. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const COL = 118, SCN = 176;
  let root, sgBar, scrollBox, grid, mix, strip, propsPanel, qbarEl = null, slotEls = {}, navEls = {}, mixRefs = {}, engine = false;
  let colMinW = COL, fixedColW = false;
  const colTemplate = (n) => ('repeat(' + n + ', ' + colMinW + 'px) ' + SCN + 'px');
  /* the keyboard: the grid is one Tab stop (a roving tabindex: the cell last focused holds it): the slots, each row's
     scene at its right and the stop buttons under them. Arrows move as the grid looks (left / right between tracks,
     up / down between slots), Enter or Space is a click, Delete or Backspace is the slot's ×; moving onto a track's
     slot selects that track, so the strip under the grid shows its regions. A region chip (a button) is picked with
     Enter, then Enter on a slot puts it there (as a drop does; Esc lets go). cells[row][col] is the grid as shown;
     focusKey ('trackId:row', 'scene:row', 'stop:trackId', 'stop:all') survives a redraw. */
  let cells = [], focusKey = null, pick = null;
  const live = () => !!(HX.cues && HX.cues.available());
  const sceneNames = {};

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
    function autoDetectSongSections(session, maxRows) {
      if (!session || !Array.isArray(session.tracks)) return [];
      const activeTracks = session.tracks.filter((t) => t && !t.isMaster && !t.isReturn && !t.mute && Array.isArray(t.clips) && t.clips.length > 0);
      if (!activeTracks.length) return [];
      let minStart = Infinity, maxEnd = 0;
      activeTracks.forEach((t) => t.clips.forEach((c) => {
        if (!c || c.muted) return;
        const st = Number(c.start) || 0;
        const en = st + Math.max(1, Number(c.len) || 4);
        if (st < minStart) minStart = st;
        if (en > maxEnd) maxEnd = en;
      }));
      if (!Number.isFinite(minStart) || maxEnd <= minStart) return [];
      const totalBeats = maxEnd - minStart;
      const stepBeats = totalBeats >= 256 ? 32 : totalBeats >= 96 ? 16 : 8;
      const gridStart = Math.floor(minStart / stepBeats) * stepBeats;
      const blocks = [];
      for (let b = gridStart; b < maxEnd; b += stepBeats) {
        const bEnd = Math.min(maxEnd, b + stepBeats);
        const present = [];
        activeTracks.forEach((t, idx) => {
          const hit = t.clips.some((c) => c && !c.muted && (Number(c.start) || 0) < bEnd && ((Number(c.start) || 0) + (Number(c.len) || 4)) > b);
          if (hit) present.push(idx);
        });
        if (present.length > 0) blocks.push({ start: b, end: bEnd, count: present.length, sig: present.join(',') });
      }
      if (!blocks.length) return [];
      const merged = [];
      for (const blk of blocks) {
        const prev = merged[merged.length - 1];
        const densityClose = prev && Math.abs(prev.count - blk.count) <= Math.max(1, Math.round(activeTracks.length * 0.15));
        if (prev && (prev.sig === blk.sig || densityClose) && (blk.end - prev.start) <= stepBeats * 2) {
          prev.end = blk.end;
          prev.count = Math.max(prev.count, blk.count);
        } else {
          merged.push({ start: blk.start, end: blk.end, count: blk.count, sig: blk.sig });
        }
      }
      const cap = Math.max(2, Math.min(maxRows || 8, merged.length));
      const picked = merged.slice(0, cap);
      const maxCount = Math.max(...picked.map((p) => p.count), 1);
      let verseIdx = 0, chorusIdx = 0;
      return picked.map((p, i) => {
        const ratio = p.count / maxCount;
        let name;
        if (i === 0 && ratio < 0.72) name = 'Intro';
        else if (i === picked.length - 1 && picked.length >= 3 && ratio < 0.72) name = 'Outro';
        else if (ratio >= 0.82) { chorusIdx += 1; name = chorusIdx > 1 ? `Drop / Chorus ${chorusIdx}` : 'Drop / Chorus'; }
        else if (i > 0 && i < picked.length - 1 && ratio < 0.52) name = 'Break / Bridge';
        else { verseIdx += 1; name = verseIdx > 1 ? `Verse ${verseIdx}` : 'Verse'; }
        return { name, start: p.start, end: p.end, len: p.end - p.start };
      });
    }
    const fillFromSongBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button',
      title: 'Auto-find song sections from arrangement clips and add them as Session scenes',
      'data-info': 'Auto-detect song sections (Intro, Verse, Drop/Chorus, Outro) and populate Session scenes',
      onclick: async () => {
        const s = S.session;
        if (!s || !s.tracks || !s.tracks.length) return;
        const maxRows = (engine && C() && C().rows) ? Math.min(8, C().rows) : 8;
        let secs = (s.sections && s.sections.length >= 2) ? s.sections.slice(0, maxRows) : autoDetectSongSections(s, maxRows);
        if (secs.length && (!s.sections || s.sections.length < 2)) {
          s.sections = secs.slice();
        }
        if (engine && typeof HX.cueSetClip === 'function') {
          fillFromSongBtn.disabled = true;
          fillFromSongBtn.textContent = 'Finding…';
          let filled = 0;
          try {
            const cols = C().columns();
            for (let ri = 0; ri < secs.length; ri++) {
              if (secs[ri] && secs[ri].name) sceneNames[ri] = secs[ri].name;
            }
            for (let ti = 0; ti < cols.length; ti++) {
              const t = cols[ti];
              const clips = (t && t.clips) || [];
              if (!clips.length) continue;
              if (secs.length) {
                for (let ri = 0; ri < secs.length; ri++) {
                  const sec = secs[ri];
                  const match = clips.find((c) => c && c.id && !c.muted && c.start < (sec.end ?? (sec.start + (sec.len || 16))) && (c.start + (c.len || 4)) > (sec.start || 0));
                  if (match) {
                    try { await HX.cueSetClip(t.id, ri, { regionId: match.id }); filled++; } catch (_) {}
                  }
                }
              } else {
                const sorted = clips.slice().sort((a, b) => (a.start || 0) - (b.start || 0));
                for (let ri = 0; ri < Math.min(maxRows, sorted.length); ri++) {
                  const c = sorted[ri];
                  if (c && c.name && !sceneNames[ri]) sceneNames[ri] = c.name;
                  if (c && c.id) {
                    try { await HX.cueSetClip(t.id, ri, { regionId: c.id }); filled++; } catch (_) {}
                  }
                }
              }
            }
            HX.toast && HX.toast(
              secs.length
                ? `Found ${secs.length} song sections and loaded ${filled} clips into scenes`
                : (filled ? `Loaded ${filled} clips into Session scenes` : 'No arrangement regions found to load'),
              3200
            );
          } finally {
            fillFromSongBtn.disabled = false;
            fillFromSongBtn.textContent = '✦ Auto Sections';
            render();
          }
        } else {
          if (secs.length) {
            S.scenes = secs.map((sec) => ({
              name: sec.name,
              len: sec.len || 16,
              slots: s.tracks.map((t) => {
                const match = (t.clips || []).find((c) => c && !c.muted && c.start < sec.end && (c.start + (c.len || 4)) > sec.start);
                return match ? { name: match.name || t.name, len: match.len || sec.len || 16, clipId: match.id } : null;
              }),
            }));
          } else if (HX.buildScenesFromSession) {
            HX.buildScenesFromSession();
          }
          render();
          HX.toast && HX.toast(secs.length ? `Added ${secs.length} auto-detected song sections as scenes` : 'Loaded scenes from song sections', 2600);
        }
      },
    }, '✦ Auto Sections');
    const stopAllBtn = h('button.btn.ghost.sg-bar-btn', {
      type: 'button', 'data-info': 'Stop all playing clips',
      onclick: () => { if (engine) HX.stopAllClips && HX.stopAllClips(); else Object.keys(S.launched).forEach(HX.stopTrackClip); },
    }, '■ Stop All');
    sgBar = h('div.sg-bar', null,
      h('div.hx-width-ctl', { role: 'group', 'aria-label': 'Session track width' }, h('span.hx-width-lbl', null, 'Track Width'), sesWidthSlider, sesWidthVal, sesWidthFitBtn),
      h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Session sections' }, sesMixBtn, sesKnobsBtn, sesRegionsBtn, fillFromSongBtn),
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
    root.append(sgBar, scrollBox, propsPanel, strip, mixResizer, mix, djDock, bottomTabsBar);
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
    return h(cls, { 'data-tid': t.id, onclick: (e) => HX.selectClick(e, t.id), 'data-info': infoText }, foldBtn, h('i', { style: { background: t.color } }), t.name);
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
    grid.innerHTML = ''; slotEls = {}; navEls = {};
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
          el = h('div.slot.clip', { style: { '--c': t.color }, 'data-info': s.name + ' · click or Enter to launch (quantised to the next bar) · ' + sc.name },
            h('i.tri'), h('span', null, s.name), h('i.prog'));
          el.addEventListener('click', () => { HX.select(t.id, s.clipId); HX.launch(t.id, si); });
          el.addEventListener('contextmenu', (e) => {
            e.preventDefault();
            if (!HX.openContextMenu) return;
            HX.select(t.id, s.clipId);
            HX.openContextMenu(e.clientX, e.clientY, [
              { header: s.name },
              { label: 'Launch Clip', run: () => HX.launch(t.id, si) },
              { label: 'Stop Track', run: () => HX.stopTrackClip && HX.stopTrackClip(t.id) },
              { sep: true },
              { label: 'Show Clip in Bottom Bar', run: () => { const app = HX.$('#app'); if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom(); S.ui.bottom = 'clip'; HX.emit('bottom'); } },
              { label: 'Rename Slot…', run: () => { const next = typeof prompt === 'function' ? prompt('Rename clip:', s.name) : null; if (next && next.trim()) { s.name = next.trim(); render(); } } },
              { label: 'Duplicate to Next Scene', run: () => { if (S.scenes[si + 1]) { S.scenes[si + 1].slots[slotIdx] = Object.assign({}, s); render(); HX.toast('Duplicated ' + s.name); } else HX.toast('No scene below'); } },
              { sep: true },
              { label: 'Remove Clip from Slot', danger: true, run: () => { sc.slots[slotIdx] = null; render(); HX.toast('Removed ' + s.name); } },
            ], s.name + ' slot actions');
          });
        } else {
          el = h('div.slot.empty', { 'data-info': 'Empty slot · click to stop this track\'s clip' });
          el.addEventListener('click', () => { HX.select(t.id); HX.stopTrackClip(t.id); });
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
        grid.append(el);
      });
      const n = sc.slots.filter(Boolean).length;
      const scn = h('div.scene', {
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
    grid.innerHTML = ''; slotEls = {}; navEls = {};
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
          const x = h('button.cue-x', { tabindex: '-1', 'aria-label': 'Clear the slot of ' + t.name, 'data-info': 'Clear this slot (the clip goes; the Arrangement is not touched) · Delete on the focused slot', onclick: (e) => { e.stopPropagation(); HX.cueClear(t.id, n); } }, '×');
          el = h('div.slot.clip', { style: { '--c': t.color }, 'data-info': slotInfo(s) },
            h('i.tri'), h('span', null, s.name), x, h('i.prog'));
          el.addEventListener('click', () => { HX.select(t.id, 'cue:' + t.id + ':' + n); HX.launch(t.id, n); });
        } else if (grpMemSlots.length > 0) {
          /* a member shown in its own column already counts its clip; a folded group's members count here */
          filled += grpMemSlots.filter((m) => HX.groups.hidden && HX.groups.hidden(HX.track(m.tid))).length;
          const lbl = grpMemSlots.length === 1 ? grpMemSlots[0].sl.name : (grpMemSlots.length + ' clips');
          el = h('div.slot.clip.group-slot', { style: { '--c': t.color }, 'data-info': t.name + ' group · click to launch all ' + grpMemSlots.length + ' member clip(s) in Scene ' + (n + 1) },
            h('i.tri'), h('span', null, lbl), h('i.prog'));
          el.addEventListener('click', () => { HX.select(t.id); grpMemSlots.forEach((m) => HX.launch(m.tid, n)); });
        } else {
          el = h('div.slot.empty', { 'data-info': grp ? ('Empty slot · click to stop the clips of ' + t.name + '’s members · drop a region or an audio file here') : ('Empty slot · click to stop ' + t.name + '’s clip · drop a region or an audio file here') });
          el.addEventListener('click', () => { HX.select(t.id); if (grp) (grp.members || []).forEach((m) => HX.stopTrackClip(m.trackId)); else HX.stopTrackClip(t.id); });
        }
        cell(el, t, n, ti, t.name + ', slot ' + (n + 1) + ', ' + (s && !s.empty ? s.name
          : grpMemSlots.length ? ('group, launches ' + grpMemSlots.length + ' member clip' + (grpMemSlots.length === 1 ? '' : 's')) : 'empty'));
        el.addEventListener('dragover', (e) => { if (dragOk(e, t)) { e.preventDefault(); el.classList.add('drop'); } });
        el.addEventListener('dragleave', () => el.classList.toggle('drop', false));
        el.addEventListener('drop', (e) => { e.preventDefault(); el.classList.toggle('drop', false); HX.cueDrop(t.id, n, e); });
        slotEls[t.id + ':' + n] = el;
        grid.append(el);
      });
      const sName = sceneNames[n] || ('Scene ' + (n + 1));
      const scn = h('div.scene', {
        onclick: () => { HX.applySceneHeader(sName); HX.launchScene(n); },
        ondblclick: (e) => { e.stopPropagation(); editSceneName(scn, n, sName); },
        'data-info': 'Launch ' + sName + ' (' + filled + ' clips): every track’s clip in this row, on the bar · double-click to edit · keys 1–8',
      }, h('i.tri'), h('span.scene-name', null, sName), h('small', null, filled ? filled + '' : ''));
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
    if (!sel) { propsPanel.hidden = true; propsPanel.innerHTML = ''; return; }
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

  /* the stop buttons under the grid: one per track, and Stop all under the scenes */
  function stopRow(tracks, row, stopAll, when) {
    tracks.forEach((t, ti) => {
      const el = h('div.stoprow', { onclick: () => HX.stopTrackClip(t.id), 'data-info': 'Stop ' + t.name + ' clip' + (when || '') }, h('b'));
      cell(el, null, row, ti, 'Stop the clip of ' + t.name, 'stop:' + t.id);
      grid.append(el);
    });
    const all = h('div.stoprow', { onclick: stopAll, 'data-info': 'Stop all clips' + (when || '') }, h('b'));
    cell(all, null, row, tracks.length, 'Stop all clips', 'stop:all');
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
    /* a slot the mouse just clicked: Space still plays, arrows still move; Delete and Backspace clear it too */
    if (HX.keyboardFocus && !HX.keyboardFocus() && k !== 'Delete' && k !== 'Backspace') return;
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
      if (!e.repeat) el.click();                       /* the same as a click: launch, stop the track on an empty slot, a scene, a stop button */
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
        if (engine && to.classList.contains('clip')) HX.select(to.dataset.tid, 'cue:' + to.dataset.key);
        else if (to.dataset.tid !== S.ui.trackId) HX.select(to.dataset.tid);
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
    Object.values(slotEls).forEach((el) => el.classList.remove('playing', 'queued', 'sel'));
    for (const tid in S.launched) {
      const L = S.launched[tid], el = slotEls[tid + ':' + L.scene];
      if (el) el.classList.add(L.queued ? 'queued' : 'playing');
    }
    S.scenes.forEach((sc, si) => S.session.tracks.forEach((t, ti) => { const el = slotEls[t.id + ':' + si]; if (sc.slots[ti] && sc.slots[ti].clipId === S.ui.clipId && el) el.classList.add('sel'); }));
    Object.values(slotEls).forEach(speak);
    HX.$$('.col-h[data-tid]', grid).forEach((el) => el.classList.toggle('sel', HX.isTrackSelected(el.dataset.tid)));
    HX.$$('.trk-cell[data-tid]', mix).forEach((el) => el.classList.toggle('sel', HX.isTrackSelected(el.dataset.tid)));
  }

  function syncEngine() {
    for (const k in slotEls) {
      const el = slotEls[k], i = k.lastIndexOf(':'), s = C().slot(k.slice(0, i), +k.slice(i + 1));
      const st = s && s.state;
      el.classList.toggle('playing', st === 'running' || st === 'waiting_to_stop' || st === 'waiting_to_switch' || st === 'stopping');
      el.classList.toggle('queued', !!(s && s.queued) || st === 'waiting_to_start' || st === 'waiting_for_retrigger');
      el.classList.toggle('stopping', st === 'waiting_to_stop' || st === 'waiting_to_switch');
      el.classList.toggle('sel', S.ui.clipId === 'cue:' + k);
      speak(el);
    }
    HX.$$('.col-h[data-tid]', grid).forEach((el) => el.classList.toggle('sel', HX.isTrackSelected(el.dataset.tid)));
    HX.$$('.trk-cell[data-tid]', mix).forEach((el) => el.classList.toggle('sel', HX.isTrackSelected(el.dataset.tid)));
  }

  HX.on('launch', () => grid && syncLaunch());
  HX.on('select', () => { if (!grid) return; syncLaunch(); if (engine) { renderStrip(); renderProps(); } });
  HX.on('param', (op) => { const t = HX.track(op.trackId); t && sync(t); });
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
    if (engine) {
      for (const k in slotEls) {
        const i = k.lastIndexOf(':'), s = C().slot(k.slice(0, i), +k.slice(i + 1)), bar = slotEls[k].lastChild;
        const f = s && !s.empty ? C().fraction(s) : null;
        if (bar && bar.classList.contains('prog')) {
          const nextW = f == null ? '0' : (f * 100).toFixed(2) + '%';
          if (bar._pw !== nextW) { bar._pw = nextW; bar.style.width = nextW; }
        }
      }
    } else for (const tid in S.launched) {
      const L = S.launched[tid], el = slotEls[tid + ':' + L.scene];
      if (!el || L.queued) continue;
      const p = ((beat - L.startBeat) % L.len) / L.len;
      const nextW = (p * 100).toFixed(2) + '%';
      if (el.lastChild._pw !== nextW) { el.lastChild._pw = nextW; el.lastChild.style.width = nextW; }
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
