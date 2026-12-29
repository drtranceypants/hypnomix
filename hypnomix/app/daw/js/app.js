/* Hypnomix · wiring: views, theme, transport bar, keyboard, info line, Connect. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h, T = HX.T;
  const app = HX.$('#app');

  HX.RAINBOW_PALETTE = HX.RAINBOW_PALETTE || [
    '#e05a54', '#e07b53', '#de9b52', '#d2ba57',
    '#8cbe68', '#56b986', '#4fb3a9', '#56a6cf',
    '#6488dc', '#8578de', '#ab75da', '#cf72b2',
  ];
  HX.STUDIO_COLORS = HX.RAINBOW_PALETTE;
  HX.applyRainbowTrackColors = HX.applyRainbowTrackColors || function (sess) {
    if (!sess) return sess;
    const pal = HX.RAINBOW_PALETTE;
    const tracks = Array.isArray(sess.tracks) ? sess.tracks : [];
    if (!tracks.length || !pal || !pal.length) return sess;
    let ci = 0;
    tracks.forEach((t) => {
      if (!t || t.isMaster || t.isReturn || t.kind === 'bus' || t.isGroup) return;
      t.color = pal[ci++ % pal.length];
    });
    /* a group bus takes its first track's colour (the track right under it), so grouping never shifts the others' */
    tracks.forEach((t, i) => {
      if (!t || !t.isGroup) return;
      const next = tracks.slice(i + 1).find((x) => x && !x.isGroup && !x.isMaster && !x.isReturn);
      if (next && next.color) t.color = next.color;
    });
    return sess;
  };
  HX.isInternalSidechainSend = HX.isInternalSidechainSend || function (s, returnsList) {
    if (!s) return false;
    const rawName = String(s.rawName != null ? s.rawName : (s.name || '')).trim();
    const targetName = s.targetRouteName != null ? String(s.targetRouteName).trim() : '';
    const effName = targetName || String(s.name || '').trim();
    if (s.targetRouteName !== undefined && !targetName && /^send\s+\d+$/i.test(rawName)) return true;
    if (/^send\s+\d+$/i.test(effName)) {
      const rets = Array.isArray(returnsList) ? returnsList : (S.session && Array.isArray(S.session.returns) ? S.session.returns : []);
      const matchesReturn = rets.some((r) => r && String(r.name || '').trim().toLowerCase() === effName.toLowerCase());
      if (!matchesReturn) return true;
    }
    return false;
  };
  HX.openMasterDevices = function () {
    const m = S.session && S.session.master;
    if (!m) return;
    if (HX.select) HX.select(m.id);
    else { S.ui.trackId = m.id; S.ui.clipId = null; HX.emit('select'); }
    S.ui.bottom = 'devices';
    if (app && app.classList.contains('bottom-min')) {
      if (HX.toggleBottom) HX.toggleBottom();
      else {
        app.classList.remove('bottom-min');
        if (HX.prefs) HX.prefs.set('bottomMin', false);
        if (HX.syncPanelToggles) HX.syncPanelToggles();
      }
    }
    HX.emit('bottom');
    HX.emit('devices', m.id);
  };
  HX.autoFitActiveView = function () {
    const run = () => {
      const v = S.ui && S.ui.view;
      if (v === 'arrange') { if (HX.zoomFit) HX.zoomFit({ vertical: true }); }
      else if (v === 'session') { if (HX.fitSession) HX.fitSession({ auto: true }); }
      else if (v === 'mixer') { if (HX.fitMixer) HX.fitMixer(); }
    };
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run);
    else run();
  };

  /* ── unified hover tooltips (replaces bottom status-bar info text so every control explains itself on hover) ── */
  HX.info = (txt) => { const el = HX.$('#infoLine'); if (el && el.textContent !== txt) el.textContent = txt; };
  {
    let tipEl = null, tipTimer = 0, tipTarget = null;
    const ensureTip = () => {
      if (!tipEl && document.body) {
        tipEl = h('div.hx-tooltip', { role: 'tooltip', hidden: true });
        document.body.append(tipEl);
      }
      return tipEl;
    };
    const hideTip = () => {
      if (tipTimer) { clearTimeout(tipTimer); tipTimer = 0; }
      tipTarget = null;
      if (tipEl) { tipEl.hidden = true; tipEl.classList.remove('show'); }
    };
    const showTip = (el, txt) => {
      const box = ensureTip();
      if (!box || !txt || !el || !el.isConnected) return;
      box.textContent = txt;
      box.hidden = false;
      const r = el.getBoundingClientRect ? el.getBoundingClientRect() : { left: 12, top: 40, bottom: 60, width: 40 };
      const bw = box.offsetWidth || 200;
      const bh = box.offsetHeight || 28;
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 720;
      let left = Math.round(r.left + r.width / 2 - bw / 2);
      left = Math.max(8, Math.min(vw - bw - 8, left));
      let top = Math.round(r.top - bh - 8);
      if (top < 8) top = Math.round(r.bottom + 8);
      if (top + bh > vh - 8) top = Math.max(8, vh - bh - 8);
      box.style.left = left + 'px';
      box.style.top = top + 'px';
      box.classList.add('show');
    };
    document.addEventListener('mouseover', (e) => {
      const el = e.target && e.target.closest ? e.target.closest('[data-info],[title],[data-hx-tip]') : null;
      if (!el) { hideTip(); return; }
      if (el.dataset && el.dataset.info) {
        if (!el.title) el.title = el.dataset.info;
      }
      let txt = (el.dataset && (el.dataset.info || el.dataset.hxTip)) || '';
      if (el.hasAttribute && el.hasAttribute('title')) {
        const rawTitle = el.getAttribute('title') || '';
        if (!txt) txt = rawTitle;
        if (el.dataset && !el.dataset.hxTip && rawTitle) el.dataset.hxTip = rawTitle;
        el.removeAttribute('title');
      }
      if (!txt) { hideTip(); return; }
      if (el === tipTarget) return;
      hideTip();
      tipTarget = el;
      tipTimer = setTimeout(() => { tipTimer = 0; showTip(el, txt); }, 320);
    });
    document.addEventListener('mouseout', (e) => {
      if (!tipTarget) return;
      const rel = e.relatedTarget;
      if (rel && tipTarget.contains && tipTarget.contains(rel)) return;
      hideTip();
    });
    document.addEventListener('pointerdown', hideTip, true);
    document.addEventListener('keydown', hideTip, true);
    window.addEventListener('scroll', hideTip, true);
    window.addEventListener('blur', hideTip);
  }

  /* ── section show/hide toggles (Ableton-style) ── */
  let djSavedPanels = null;
  HX.syncPanelToggles = function () {
    /* Every change of the panels ends here. Guided Review has its own chat: whatever opened the dock (a layout, a preset,
       the demo song), it stays closed there, or it is an empty strip along the bottom. */
    const guidedChat = app.classList.contains('review-guided-full') && !app.classList.contains('as-floating');
    if (guidedChat) app.classList.add('dock-min');
    const set = (id, shown) => {
      const b = HX.$('#' + id);
      if (!b) return;
      b.classList.toggle('on', shown);
      b.setAttribute('aria-pressed', String(shown));
    };
    set('togTopbar', !app.classList.contains('top-min'));
    const narrow = window.matchMedia && window.matchMedia('(max-width: 1100px)').matches;   /* the layout hides the Library below 1101 px */
    const libShown = !narrow && !app.classList.contains('browser-min');
    set('togBrowser', libShown);
    set('btnTopLibrary', libShown);
    {
      const tb = HX.$('#togBrowser');
      if (tb) { tb.disabled = !!narrow; tb.dataset.info = narrow ? 'The Library needs a window at least 1101 px wide' : 'Show or hide the Library (folders; their items open in the pop-out) · ⌘⌥B'; }
      const tl = HX.$('#btnTopLibrary');
      if (tl) { tl.disabled = !!narrow; tl.dataset.info = narrow ? 'The Library needs a window at least 1101 px wide' : 'Show or hide the Library sidebar · ⌘⌥B'; }
    }
    set('togDevices', !app.classList.contains('bottom-min') && S.ui.view !== 'review');
    const dockOpen = !app.classList.contains('dock-min') && !app.classList.contains('as-clip-hide') && !app.classList.contains('as-view-hide');
    const asTab = (HX.getAssistantTab && HX.getAssistantTab()) || 'chat';
    set('togAssistant', guidedChat || (dockOpen && asTab === 'chat'));
    set('togHistory', dockOpen && asTab === 'history');
    set('togLog', dockOpen && asTab === 'log');
    set('togControls', !!(HX.controlsOpen && HX.controlsOpen()));
    {
      const sf = HX.$('#btnStatusFit');
      if (sf) sf.hidden = !['arrange', 'session', 'mixer'].includes((S.ui && S.ui.view) || 'arrange');
    }
    if (typeof HX.flushDevicesIfVisible === 'function') HX.flushDevicesIfVisible();
  };
  if (window.matchMedia) { const mq = window.matchMedia('(max-width: 1100px)'); if (mq.addEventListener) mq.addEventListener('change', () => HX.syncPanelToggles()); }
  HX.toggleTopbar = function () {
    /* Top bar is always visible */
    app.classList.remove('top-min');
    HX.prefs.set('topMin', false);
    HX.arrange.dirty = true;
    HX.syncPanelToggles();
  };
  HX.toggleBrowser = function () {
    const on = app.classList.toggle('browser-min');
    if (on && HX.browserPopout) HX.browserPopout.close();
    if (!on && !app.classList.contains('as-bottom-dock') && !app.classList.contains('dock-min') && HX.toggleAssistantBottomDock) {
      HX.toggleAssistantBottomDock(true);
    }
    HX.prefs.set('browserMin', !!on);
    HX.arrange.dirty = true;
    HX.syncPanelToggles();
    HX.autoFitActiveView();
  };
  { const tt = HX.$('#togTopbar'); if (tt) tt.onclick = () => HX.toggleTopbar(); }
  { const tb = HX.$('#togBrowser'); if (tb) tb.onclick = () => HX.toggleBrowser(); }
  { const tl = HX.$('#btnTopLibrary'); if (tl) tl.onclick = () => HX.toggleBrowser(); }
  { const tc = HX.$('#togControls'); if (tc) tc.onclick = () => HX.toggleControls && HX.toggleControls(); }
  {
    const sf = HX.$('#btnStatusFit');
    if (sf) sf.onclick = () => {
      const v = S.ui && S.ui.view;
      if (v === 'mixer' && HX.fitMixer) HX.fitMixer();
      else if (v === 'session' && HX.fitSession) HX.fitSession();
      else if (HX.zoomFit) HX.zoomFit({ vertical: true });
    };
  }
  /* ── Ableton-style Automation Arm (live parameter automation recording) ── */
  HX.autoArm = false;
  HX.setEngineStatus = function (msg) {
    const es = HX.$('#engineStatus');
    if (!es) return;
    es.textContent = msg || '';
    es.hidden = !(msg && String(msg).trim());
  };
  HX.toggleAutoArm = function (force) {
    HX.autoArm = typeof force === 'boolean' ? force : !HX.autoArm;
    const b = HX.$('#btnAutoArm');
    if (b) { b.classList.toggle('on', HX.autoArm); b.setAttribute('aria-pressed', String(HX.autoArm)); }
    HX.info(HX.autoArm ? 'Automation Arm ON — parameter moves will record during playback' : 'Automation Arm OFF');
  };
  HX.recordAutomationPoint = function (param, value) {
    if (!HX.autoArm) return;
    const playing = !!(HX.T && (HX.T.playing || HX.T.rec));
    if (!playing) return;
    const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
    S.ui.recordedAuto = S.ui.recordedAuto || [];
    S.ui.recordedAuto.push({ beat: +beat.toFixed(3), param, value });
    if (HX.auto && HX.auto.recordPoint && S.ui.trackId) HX.auto.recordPoint(S.ui.trackId, param, value, beat);
    HX.info(`Rec auto: ${param} = ${value} @ beat ${beat.toFixed(2)}`);
  };
  { const aa = HX.$('#btnAutoArm'); if (aa) aa.onclick = () => HX.toggleAutoArm(); }
  /* ── Ableton Live transport extras (C1-C7): Session Rec, Overdub, Back to Arr, Re-enable Auto, MIDI/Key Map ── */
  const bindToggle = (id, key, onMsg, offMsg, onAction) => {
    const el = HX.$('#' + id);
    if (!el) return;
    el.onclick = () => {
      if (onAction) {
        onAction(el);
        return;
      }
      const on = !S.ui[key];
      S.ui[key] = on;
      el.classList.toggle('on', on);
      el.setAttribute('aria-pressed', String(on));
      if (key === 'midiMap' && HX.djState) { HX.djState.midiLearn = on; HX.djState.learningParam = null; HX.renderDj && HX.renderDj(); }
      HX.info(on ? onMsg : offMsg);
    };
  };
  bindToggle('btnSessionRec', 'sessionRec', 'Session Record ON — overdub into Session clips', 'Session Record OFF');
  bindToggle('btnOverdub', 'overdub', 'MIDI Arrangement Overdub ON', 'MIDI Arrangement Overdub OFF');
  bindToggle('btnBackToArr', 'backToArr', 'Back to Arrangement — arrangement playback resumed', 'Back to Arrangement', (el) => {
    if (HX.backToArrangement) {
      HX.backToArrangement();
    } else {
      S.ui.backToArr = false;
      el.classList.remove('on');
      el.setAttribute('aria-pressed', 'false');
    }
    HX.info('Back to Arrangement — returned tracks to Arrangement playback');
    HX.toast && HX.toast('Back to Arrangement');
  });
  bindToggle('btnReenableAuto', 'reenableAuto', 'Re-enabled overridden automation lanes', 'Re-enable Automation', (el) => {
    S.ui.reenableAuto = false;
    el.classList.remove('on');
    el.setAttribute('aria-pressed', 'false');
    if (HX.auto && HX.auto.reenableAll) HX.auto.reenableAll();
    else HX.info('Re-enabled overridden automation lanes');
  });
  bindToggle('btnMidiMap', 'midiMap', 'MIDI Map Mode ON (⌘M) — click any control to map MIDI CC', 'MIDI Map Mode OFF', (el) => {
    if (HX.midiMap && HX.midiMap.toggleMapMode) {
      const on = HX.midiMap.toggleMapMode();
      S.ui.midiMap = !!on;
      el.classList.toggle('on', !!on);
      el.setAttribute('aria-pressed', String(!!on));
      if (HX.djState) { HX.djState.midiLearn = !!on; HX.djState.learningParam = null; HX.renderDj && HX.renderDj(); }
    } else {
      const on = !S.ui.midiMap;
      S.ui.midiMap = on;
      el.classList.toggle('on', on);
      el.setAttribute('aria-pressed', String(on));
      if (HX.djState) { HX.djState.midiLearn = on; HX.djState.learningParam = null; HX.renderDj && HX.renderDj(); }
      HX.info(on ? 'MIDI Map Mode ON (⌘M) — click any control to map MIDI CC' : 'MIDI Map Mode OFF');
    }
  });
  bindToggle('btnKeyMap', 'keyMap', 'Key Map Mode ON (⌥⌘K) — click any control to map a key', 'Key Map Mode OFF', (el) => {
    if (HX.keyMap && HX.keyMap.toggleMode) {
      const on = HX.keyMap.toggleMode();
      S.ui.keyMap = !!on;
      el.classList.toggle('on', !!on);
      el.setAttribute('aria-pressed', String(!!on));
    } else {
      const on = !S.ui.keyMap;
      S.ui.keyMap = on;
      el.classList.toggle('on', on);
      el.setAttribute('aria-pressed', String(on));
      HX.info(on ? 'Key Map Mode ON (⌥⌘K) — click any control to map a key' : 'Key Map Mode OFF');
    }
  });
  { const gq = HX.$('#globalQuant'); if (gq) gq.onchange = (e) => { S.ui.globalQuant = e.target.value; if (HX.launch && HX.launch.setGlobalQuantize) HX.launch.setGlobalQuantize(e.target.value); HX.info('Global Launch Quantisation: ' + e.target.value); }; }
  { const ci = HX.$('#topCountIn'); if (ci) ci.onchange = (e) => { S.ui.countIn = e.target.value; if (HX.batchd && HX.batchd.setCountIn) HX.batchd.setCountIn(e.target.value); HX.info('Count-in: ' + e.target.value); }; }
  { const bSt = HX.$('#btnSettings'); if (bSt) bSt.onclick = () => { if (HX.settings) HX.settings.toggle(); }; }
  { const bEx = HX.$('#btnQuickExport'); if (bEx) bEx.onclick = () => { if (HX.exportDialog) HX.exportDialog.open(); }; }
  { const bLL = HX.$('#btnLowLatency'); if (bLL) bLL.onclick = () => { if (HX.lowLatency) HX.lowLatency.toggle(); }; }
  { const bSC = HX.$('#btnSoloCueMode'); if (bSC) bSC.onclick = () => { if (HX.cueMon) HX.cueMon.toggleSoloMode(); }; }
  { const td = HX.$('#togDevices'); if (td) td.onclick = () => HX.toggleBottom && HX.toggleBottom(); }
  const toggleAssistantTab = (mode) => {
    app.classList.remove('ai-float');
    if (HX.focusGuidedChat && HX.focusGuidedChat()) return;
    if (app.classList.contains('as-clip-hide') || app.classList.contains('as-view-hide')) {
      if (HX.showAssistantInClip) HX.showAssistantInClip();
      if (app.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
      HX.setAssistantTab && HX.setAssistantTab(mode);
      return;
    }
    const hidden = app.classList.contains('dock-min');
    const cur = (HX.getAssistantTab && HX.getAssistantTab()) || 'chat';
    if (hidden) {
      HX.toggleDock && HX.toggleDock();
      HX.setAssistantTab && HX.setAssistantTab(mode);
    } else if (cur !== mode) {
      HX.setAssistantTab && HX.setAssistantTab(mode);
    } else {
      HX.toggleDock && HX.toggleDock();
    }
  };
  { const ta = HX.$('#togAssistant'); if (ta) ta.onclick = () => toggleAssistantTab('chat'); }
  { const th = HX.$('#togHistory'); if (th) th.onclick = () => toggleAssistantTab('history'); }
  { const tl = HX.$('#togLog'); if (tl) tl.onclick = () => toggleAssistantTab('log'); }

  /* ── workspace layout presets & Reset Layout (unified in top Layout ▾ menu #emulatorPop) ── */
  const layoutBtn = HX.$('#btnLayoutMenu'), layoutPop = HX.$('#layoutPop');
  const emuPop = HX.$('#emulatorPop');
  function closeLayoutMenu() {
    if (layoutPop && !layoutPop.hidden) {
      layoutPop.hidden = true;
      if (layoutBtn) layoutBtn.setAttribute('aria-expanded', 'false');
    }
    if (HX.emulator && typeof HX.emulator.closeMenu === 'function') {
      HX.emulator.closeMenu(false);
    }
  }
  HX.applyLayoutPreset = function (preset) {
    closeLayoutMenu();
    const setClass = (cls, on, prefKey) => {
      app.classList.toggle(cls, !!on);
      if (prefKey && HX.prefs) HX.prefs.set(prefKey, !!on);
    };
    if (preset === 'reset') {
      const resetVars = [
        '--browser-w', '--br-h', '--as-h', '--as-solo-h', '--as-bot-w', '--as-default-h',
        '--bottom-h', '--arrg-w', '--sg-mix-h', '--sg-col-w', '--mx-strip-w',
        '--dj-peek-arr-h', '--dj-peek-ses-h', '--dj-peek-plr-h', '--dj-peek-arr-min',
      ];
      [app, document.documentElement, HX.$('#main'), HX.$('#sidecol'), HX.$('#viewSession'), HX.$('#viewMixer')].forEach((el) => {
        if (!el || !el.style || typeof el.style.removeProperty !== 'function') return;
        resetVars.forEach((v) => el.style.removeProperty(v));
      });
      if (app && app.dataset) delete app.dataset.brAutoClamp;
      const resetKeys = [
        'assistantUserH', 'assistantSoloH', 'assistantBotW', 'asFloatRect',
        'browserPopW', 'sesMixH', 'sesColW', 'mixStripW',
        'djPeekArrH', 'djPeekSesH', 'djPeekPlrH', 'arrangerW',
        'browserW', 'browserH', 'bottomH', 'assistantH',
        'topMin', 'browserMin', 'bottomMin', 'dockMin', 'asFloating',
      ];
      resetKeys.forEach((k) => {
        if (HX.prefs) HX.prefs.set(k, null);
        try { localStorage.removeItem('hx.pref.' + k); } catch (e) {}
      });
      if (HX.toggleAssistantFloat) HX.toggleAssistantFloat(false, { skipSave: true });
      if (HX.toggleBrowserFullHeight) HX.toggleBrowserFullHeight(false);
      ['top-min', 'browser-min', 'bottom-min', 'dock-min', 'ai-float', 'as-floating', 'browser-full-h'].forEach((c) => app.classList.remove(c));
      if (HX.browserPopout) HX.browserPopout.close();
      HX.syncPanelToggles();
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.clampBottomHeight) HX.clampBottomHeight();
      HX.autoFitActiveView();
      if (HX.reflowToolbars) HX.reflowToolbars();
      HX.toast && HX.toast('Layout reset to default');
      return;
    }
    if (preset === 'edit') {
      setClass('top-min', false, 'topMin');
      setClass('browser-min', false, 'browserMin');
      setClass('bottom-min', false, 'bottomMin');
      setClass('dock-min', false, 'dockMin');
      if (HX.setView) HX.setView('arrange');
      HX.toast && HX.toast('Layout: Edit');
    } else if (preset === 'mix') {
      setClass('top-min', false, 'topMin');
      setClass('browser-min', true, 'browserMin');
      setClass('bottom-min', false, 'bottomMin');
      setClass('dock-min', true, 'dockMin');
      if (HX.browserPopout) HX.browserPopout.close();
      if (HX.setView) HX.setView('mixer');
      HX.toast && HX.toast('Layout: Mix');
    } else if (preset === 'focus') {
      setClass('top-min', false, 'topMin');
      setClass('browser-min', true, 'browserMin');
      setClass('bottom-min', true, 'bottomMin');
      setClass('dock-min', true, 'dockMin');
      if (HX.browserPopout) HX.browserPopout.close();
      HX.toast && HX.toast('Layout: Focus');
    }
    HX.syncPanelToggles();
    HX.arrange.dirty = true;
    HX.autoFitActiveView();
  };
  if (emuPop) {
    emuPop.addEventListener('click', (ev) => {
      const item = ev.target.closest('[data-layout-preset]');
      if (item) HX.applyLayoutPreset(item.dataset.layoutPreset);
    });
  }
  if (layoutBtn && layoutPop) {
    layoutBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const willOpen = layoutPop.hidden;
      if (!willOpen) { closeLayoutMenu(); return; }
      const r = layoutBtn.getBoundingClientRect();
      layoutPop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 210)) + 'px';
      layoutPop.style.bottom = Math.max(36, window.innerHeight - r.top + 6) + 'px';
      layoutPop.hidden = false;
      layoutBtn.setAttribute('aria-expanded', 'true');
    });
    layoutPop.addEventListener('click', (ev) => {
      const item = ev.target.closest('[data-layout-preset]');
      if (item) HX.applyLayoutPreset(item.dataset.layoutPreset);
    });
    document.addEventListener('click', (ev) => {
      if (!layoutPop.hidden && !layoutPop.contains(ev.target) && ev.target !== layoutBtn) closeLayoutMenu();
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && !layoutPop.hidden) closeLayoutMenu();
    });
  }

  /* ── monitor controls (Mono check, Dim -12 dB) & Reset Peaks in status bar ── */
  HX.resetPeaks = function () {
    for (const t of HX.allTracks()) {
      if (t.meter) { t.meter.pk = -120; t.meter.clip = false; t.meter.pkT = 0; }
    }
    const tp = HX.$('#loudTP');
    if (tp && tp.textContent !== '–') tp.textContent = '–';
    if (HX.arrange) HX.arrange.dirty = true;
    HX.toast && HX.toast('Peaks reset');
  };
  {
    const ls = HX.$('#loudStatus');
    if (ls) {
      ls.addEventListener('click', () => HX.resetPeaks());
      ls.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); HX.resetPeaks(); } });
    }
  }
  HX.toggleMonitorDim = function (force) {
    const m = S.session && S.session.master;
    if (!m) return false;
    const next = typeof force === 'boolean' ? force : !S.ui.monDim;
    if (next === !!S.ui.monDim) return next;
    const dimDb = (HX.cueMon && typeof HX.cueMon.getState === 'function' && Number.isFinite(Number(HX.cueMon.getState().dimDb)))
      ? Number(HX.cueMon.getState().dimDb)
      : -12;
    S.ui.monDim = next;
    if (next) {
      S.ui.monDimPrev = m.faderDb;
      const dimmed = HX.clamp(Math.round((m.faderDb + dimDb) * 10) / 10, -60, 6);
      HX.live({ trackId: m.id, param: 'fader' }, dimmed);
    } else if (S.ui.monDimPrev != null) {
      const prev = S.ui.monDimPrev;
      S.ui.monDimPrev = null;
      HX.live({ trackId: m.id, param: 'fader' }, prev);
    }
    if (typeof document !== 'undefined' && document.body && document.body.classList) {
      document.body.classList.toggle('mon-dim', next);
    }
    ['#btnMonDim', '#btnMasterDim'].forEach((sel) => {
      const b = HX.$(sel);
      if (b) { b.classList.toggle('on', next); b.setAttribute('aria-pressed', String(next)); }
    });
    if (HX.emit) HX.emit('cue-mon-dim', next);
    HX.info(next ? ('Monitor DIM ON (' + dimDb + ' dB on Master)') : 'Monitor DIM OFF');
    return next;
  };
  HX.toggleMonitorMono = function (force) {
    if (HX.cueMon && HX.cueMon.setMono) {
      const cur = !!(HX.cueMon.getState && HX.cueMon.getState().mono);
      const next = typeof force === 'boolean' ? force : !cur;
      S.ui.monMono = next;
      HX.cueMon.setMono(next);
      return next;
    }
    const next = typeof force === 'boolean' ? force : !S.ui.monMono;
    if (next === !!S.ui.monMono) return next;
    S.ui.monMono = next;
    if (HX.djState) {
      if (next) {
        S.ui.monMonoPrevWidth = HX.djState.width_mod;
        HX.djState.width_mod = 0;
      } else if (S.ui.monMonoPrevWidth != null) {
        HX.djState.width_mod = S.ui.monMonoPrevWidth;
        S.ui.monMonoPrevWidth = null;
      }
      if (HX.djPushState) HX.djPushState();
      if (HX.renderDj) HX.renderDj();
    }
    const b = HX.$('#btnMonMono');
    if (b) { b.classList.toggle('on', next); b.setAttribute('aria-pressed', String(next)); }
    const bt = HX.$('#btnTopMono');
    if (bt) { bt.classList.toggle('on', next); bt.setAttribute('aria-pressed', String(next)); }
    HX.info(next ? 'Monitor MONO ON — checking mono compatibility' : 'Monitor STEREO');
    return next;
  };
  { const bm = HX.$('#btnMonMono'); if (bm) bm.onclick = () => HX.toggleMonitorMono(); }
  { const btm = HX.$('#btnTopMono'); if (btm) btm.onclick = () => HX.toggleMonitorMono(); }
  { const bd = HX.$('#btnMonDim'); if (bd) bd.onclick = () => HX.toggleMonitorDim(); }

  /* ── shared Track Search & Role Filter (Arrange + Mixer) ── */
  S.ui.trackFilter = '';
  S.ui.trackRoleFilter = 'all';
  const TRACK_ROLE_RULES = [
    { id: 'drums',  rx: /\b(drums?|kicks?|snares?|hihats?|hats?|claps?|perc\w*|toms?|cym\w*|overheads?|kits?|808\s*kick)/i },
    { id: 'bass',   rx: /\b(bass\w*|808s?|sub\s*bass|reese|low\s*end)/i },
    { id: 'keys',   rx: /\b(keys?|pianos?|rhodes|synths?|pads?|arps?|organs?|bells?|plucks?|chords?|brass)/i },
    { id: 'guitar', rx: /\b(gtrs?|guitars?|elec\w*\s*gtr|acoustic\s*gtr|strings?|violins?|cellos?|ukuleles?)/i },
    { id: 'vox',    rx: /\b(vox|vocals?|lead\s*vox|lead\s*vocals?|harm\w*|bgvs?|choirs?|sing\w*|rap\w*|adlibs?|speech|voices?)/i },
    { id: 'bus',    rx: /\b(fx|risers?|sweeps?|reverbs?|delays?|aux\w*|returns?|bus\w*|sends?|amb\w*)/i },
  ];
  HX.classifyTrackRole = function (t) {
    if (!t) return 'other';
    if (t.isReturn || t.type === 'return' || t.type === 'bus' || t.kind === 'return' || t.isGroup || t.kind === 'group') return 'bus';
    const name = String(t.name || '');
    for (let i = 0; i < TRACK_ROLE_RULES.length; i++) {
      if (TRACK_ROLE_RULES[i].rx.test(name)) return TRACK_ROLE_RULES[i].id;
    }
    return 'other';
  };
  HX.trackMatchesFilter = function (t) {
    if (!t || t.isMaster) return true;
    const role = S.ui.trackRoleFilter || 'all';
    if (role !== 'all' && HX.classifyTrackRole(t) !== role) return false;
    const q = (S.ui.trackFilter || '').trim().toLowerCase();
    if (!q) return true;
    return String(t.name || '').toLowerCase().includes(q);
  };
  HX.setTrackFilter = function (q) {
    const next = String(q || '');
    if (S.ui.trackFilter === next) return;
    S.ui.trackFilter = next;
    ['#trackFilter', '#mixTrackFilter'].forEach((sel) => {
      const el = HX.$(sel);
      if (el && el.value !== next) el.value = next;
    });
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.mountMixer && S.ui.view === 'mixer') HX.mountMixer();
    HX.emit('track-filter', next);
  };
  HX.setTrackRoleFilter = function (role) {
    const valid = ['all', 'vox', 'drums', 'bass', 'guitar', 'keys', 'bus'];
    const next = valid.includes(role) ? role : 'all';
    if (S.ui.trackRoleFilter === next) return;
    S.ui.trackRoleFilter = next;
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.mountMixer && S.ui.view === 'mixer') HX.mountMixer();
    HX.emit('track-filter', S.ui.trackFilter || '');
  };
  {
    let lastSessionKey = null;
    if (HX.on) {
      HX.on('session', () => {
        const key = S.session ? (S.session.path || S.session.id || S.session.name || '') : '';
        if (lastSessionKey !== null && key && key !== lastSessionKey && S.ui.trackRoleFilter !== 'all') {
          HX.setTrackRoleFilter('all');
        }
        if (key) lastSessionKey = key;
      });
    }
  }

  /* ── Discrete opt-in Generative Music Mode (off by default, toggled in Settings → Look & Feel) ── */
  HX.getGenerativeMode = function () {
    return !!(HX.prefs && HX.prefs.get('generativeMusicMode', false));
  };
  HX.setGenerativeMode = function (on) {
    const val = !!on;
    if (HX.prefs) HX.prefs.set('generativeMusicMode', val);
    if (typeof document !== 'undefined' && document.documentElement && document.documentElement.classList) {
      document.documentElement.classList.toggle('gen-music-on', val);
    }
    const tab = HX.$('#tabCreate');
    if (tab) tab.hidden = !val;
    const aiBtn = HX.$('#aiPartBtn');
    if (aiBtn) aiBtn.hidden = !val;
    if (!val && S.ui.view === 'create' && HX.setView) HX.setView('arrange');
    HX.emit('generative-mode', val);
    if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function' && typeof Event === 'function') {
      window.dispatchEvent(new Event('resize'));
    }
    return val;
  };
  /* "Open Full Compose Studio" in a dialog or the side panel: the person asked for Compose, so its tab is switched on when it was off */
  HX.openCompose = function () {
    if (!HX.getGenerativeMode()) {
      HX.setGenerativeMode(true);
      if (HX.toast) HX.toast('The Compose tab is on now. You can hide it again in Settings, under Generative Music.', 5000);
    }
    if (HX.setView) HX.setView('create');
  };

  /* ── views ── */
  let recordSavedBottom = null;
  let mixerSavedBottom = null;
  if (HX.on) {
    HX.on('emulator', () => {
      mixerSavedBottom = null;
      recordSavedBottom = null;
      looperSavedBottom = null;
    });
  }
  let mixerDirty = false;
  if (HX.on) HX.on('track-filter', () => { if (S.ui.view !== 'mixer') mixerDirty = true; });
  let reviewSavedDock = null;
  let modularSavedPanels = null;
  let looperSavedBottom = null;
  let controllerSavedPanels = null;
  HX.setView = function (v) {
    if (v === 'modular') {
      if (HX.modularPlugin && typeof HX.modularPlugin.open === 'function') {
        HX.modularPlugin.open({ mode: 'full' });
      }
      return;
    }
    if (HX.modularPlugin && typeof HX.modularPlugin.isOpen === 'function' && HX.modularPlugin.isOpen() && v !== S.ui.view) {
      HX.modularPlugin.close();
    }
    if (v === 'create' && !(HX.getGenerativeMode && HX.getGenerativeMode())) v = 'arrange';
    const prev = S.ui.view;
    if (prev !== v) {                 // a view switch shows and hides whole panels: their hover/fade transitions only cost frames here
      app.classList.add('view-switching');
      clearTimeout(HX._viewSwitchT);
      HX._viewSwitchT = setTimeout(() => app.classList.remove('view-switching'), 120);
    }
    if (prev === 'dj' && v !== 'dj' && djSavedPanels) {
      app.classList.toggle('bottom-min', djSavedPanels.bottom);
      djSavedPanels = null;
    } else if (prev === 'remix' && v !== 'remix') {
      if (HX.remixView && typeof HX.remixView.unmount === 'function') HX.remixView.unmount();
    } else if (prev === 'looper' && v !== 'looper') {
      if (looperSavedBottom !== null) {
        app.classList.toggle('bottom-min', looperSavedBottom);
        looperSavedBottom = null;
      }
      if (HX.looperView && typeof HX.looperView.unmount === 'function') HX.looperView.unmount();
    } else if (prev === 'controller' && v !== 'controller') {
      if (controllerSavedPanels) {
        app.classList.toggle('browser-min', controllerSavedPanels.browser);
        app.classList.toggle('bottom-min', controllerSavedPanels.bottom);
        app.classList.toggle('dock-min', controllerSavedPanels.dock);
        controllerSavedPanels = null;
      }
      if (HX.controllerCompanion && typeof HX.controllerCompanion.unmount === 'function') HX.controllerCompanion.unmount();
    } else if (prev === 'record' && v !== 'record' && recordSavedBottom !== null) {
      app.classList.toggle('bottom-min', recordSavedBottom);
      recordSavedBottom = null;
    } else if (prev === 'mixer' && v !== 'mixer' && mixerSavedBottom !== null) {
      app.classList.toggle('bottom-min', mixerSavedBottom);
      mixerSavedBottom = null;
    } else if (prev === 'review' && v !== 'review' && reviewSavedDock) {
      const saved = reviewSavedDock;
      reviewSavedDock = null;
      if (HX.toggleAssistantBottomDock) HX.toggleAssistantBottomDock(saved.wasBot, true);
      app.classList.remove('review-guided-full');   /* moving the dock told Review, which is still the view here, to close it again */
      app.classList.toggle('dock-min', saved.wasDockMin);
      app.classList.toggle('browser-min', saved.wasBrowserMin);
    }
    if (v === 'dj' && prev !== 'dj') {
      djSavedPanels = {
        bottom: app.classList.contains('bottom-min'),
      };
      app.classList.add('bottom-min');
      if (!app.dataset.djPeek) app.dataset.djPeek = 'arrange';
      if (HX.arrange) HX.arrange.dirty = true;
    } else if (v === 'mixer' && (prev !== 'mixer' || !app.dataset.view)) {
      if (mixerSavedBottom === null) mixerSavedBottom = app.classList.contains('bottom-min');
      const keepOpen = !!(HX.prefs && HX.prefs.get && HX.prefs.get('mixerBottomOpen', false));
      app.classList.toggle('bottom-min', !keepOpen);
      if (HX.arrange) HX.arrange.dirty = true;
    } else if (v === 'record' && prev !== 'record') {
      recordSavedBottom = app.classList.contains('bottom-min');
      app.classList.add('bottom-min');
      if (HX.arrange) HX.arrange.dirty = true;
    } else if (v === 'record' && prev === 'record' && !app.dataset.view) {
      recordSavedBottom = app.classList.contains('bottom-min');
      app.classList.add('bottom-min');
    } else if (v === 'remix' && (prev !== 'remix' || !app.dataset.view)) {
      const rxHost = HX.$('#viewRemix');
      if (rxHost && HX.remixView && typeof HX.remixView.mount === 'function') {
        HX.remixView.mount(rxHost);
      }
    } else if (v === 'looper' && (prev !== 'looper' || !app.dataset.view)) {
      if (looperSavedBottom === null) looperSavedBottom = app.classList.contains('bottom-min');
      app.classList.add('bottom-min');
      const lpHost = HX.$('#viewLooper');
      if (lpHost && HX.looperView && typeof HX.looperView.mount === 'function') {
        HX.looperView.mount(lpHost);
      }
    } else if (v === 'controller' && (prev !== 'controller' || !app.dataset.view)) {
      if (!controllerSavedPanels) {
        controllerSavedPanels = {
          browser: app.classList.contains('browser-min'),
          bottom: app.classList.contains('bottom-min'),
          dock: app.classList.contains('dock-min'),
        };
      }
      app.classList.add('browser-min', 'bottom-min', 'dock-min');
      if (HX.browserPopout && HX.browserPopout.close) HX.browserPopout.close();
      const ctrlHost = HX.$('#viewController');
      if (ctrlHost && HX.controllerCompanion && typeof HX.controllerCompanion.mount === 'function') {
        HX.controllerCompanion.mount(ctrlHost);
      }
    } else if ((v === 'review' && prev !== 'review') || (v === 'review' && prev === 'review' && !app.dataset.view)) {
      reviewSavedDock = {
        wasBot: app.classList.contains('as-bottom-dock'),
        wasDockMin: app.classList.contains('dock-min'),
        wasBrowserMin: app.classList.contains('browser-min'),
      };
      if (HX.guidedReview && HX.guidedReview.shouldRenderGuided && HX.guidedReview.shouldRenderGuided()) {
        app.classList.add('dock-min', 'review-guided-full');
      } else {
        if (HX.toggleAssistantBottomDock) HX.toggleAssistantBottomDock(true, true);
        app.classList.remove('dock-min', 'review-guided-full');
      }
      app.classList.add('browser-min');
      if (HX.browserPopout && HX.browserPopout.close) HX.browserPopout.close();
      if (HX.arrange) HX.arrange.dirty = true;
    }
    S.ui.view = v; app.dataset.view = v;
    HX.$$('#viewTabs button, #emuViewTabs button').forEach((b) => b.classList.toggle('on', b.dataset.view === v));
    try { localStorage.setItem('hx.view', v); } catch (e) {}
    HX.syncPanelToggles && HX.syncPanelToggles();
    if (v === 'mixer' && mixerDirty && HX.mountMixer) { mixerDirty = false; HX.mountMixer(); }
    HX.emit('view', v);
    if (HX.reflowToolbars) {
      const refit = () => (HX.reflowToolbarsIfResized || HX.reflowToolbars)();
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(refit);
      else refit();
    }
  };
  HX.toggleSessionArrange = function () {
    return HX.setView(S.ui.view === 'session' ? 'arrange' : 'session');
  };
  HX.openLooperView = function () {
    if (
      HX.controllerCompanion &&
      typeof HX.controllerCompanion.getConnectedControllerId === 'function' &&
      typeof HX.controllerCompanion.open === 'function'
    ) {
      const connId = HX.controllerCompanion.getConnectedControllerId();
      if (connId) {
        HX.controllerCompanion.open(connId, 'looper');
        return;
      }
    }
    HX.setView('looper');
  };
  HX.$$('#viewTabs button, #emuViewTabs button').forEach((b) => b.addEventListener('click', () => {
    if (b.dataset.view === 'looper') {
      HX.openLooperView();
      return;
    }
    HX.setView(b.dataset.view);
  }));
  (function wireEmuQuickBtns() {
    const scanBtn = HX.$('#emuBtnScan');
    if (scanBtn) scanBtn.addEventListener('click', () => {
      const topScan = HX.$('#btnTopScan');
      if (topScan) topScan.click();
      else HX.setView('review');
    });
    const themeBtn = HX.$('#emuBtnTheme');
    if (themeBtn) themeBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (HX.themes && typeof HX.themes.togglePopover === 'function') HX.themes.togglePopover(themeBtn);
      else {
        const t = HX.$('#btnTheme');
        if (t) t.click();
      }
    });
    const zoomBtn = HX.$('#emuBtnZoom');
    if (zoomBtn) zoomBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (HX.themes && typeof HX.themes.toggleZoomPopover === 'function') HX.themes.toggleZoomPopover(zoomBtn);
      else {
        const z = HX.$('#btnZoom');
        if (z) z.click();
      }
    });
    const zoomVal = HX.$('#emuZoomVal');
    const srcZoom = HX.$('#btnZoomVal');
    if (zoomVal && srcZoom && typeof MutationObserver === 'function') {
      const syncZ = () => { zoomVal.textContent = srcZoom.textContent || '100%'; };
      syncZ();
      new MutationObserver(syncZ).observe(srcZoom, { childList: true, characterData: true, subtree: true });
    }
  })();

  /* ── theme & color scheme ── */
  if (!HX.setTheme) {
    HX.setTheme = function (t) {
      t = t || 'dark';
      document.documentElement.dataset.theme = t; S.ui.theme = t;
      try { localStorage.setItem('hx_theme', t); localStorage.setItem('hx.theme', t); } catch (e) {}
      HX.emit('theme', t);
      return t;
    };
  }
  if (!HX.toggleTheme) {
    HX.toggleTheme = function (force) {
      const t = force || (document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
      return HX.setTheme(t);
    };
  }
  if (HX.themes && HX.themes.bindButton) HX.themes.bindButton(HX.$('#btnTheme'));
  else HX.$('#btnTheme').addEventListener('click', () => HX.toggleTheme());
  if (HX.themes && HX.themes.bindZoomButton) HX.themes.bindZoomButton(HX.$('#btnZoom'));

  /* ── UI size (70%–130%, default 100% = --ui-scale 1.5; persisted in hx.uiZoom) ── */
  const UI_SCALES = [
    { key: 'compact',     name: 'Compact',                val: 1.00 },
    { key: 'comfortable', name: 'Comfortable',            val: 1.15 },
    { key: 'large',       name: 'Large',                  val: 1.30 },
    { key: 'xlarge',      name: 'Extra Large (Default)',  val: 1.50 },
  ];
  const syncZoomBtnReadout = (pct) => {
    const el = HX.$('#btnZoomVal');
    if (el) el.textContent = pct + '%';
  };
  /* The top bar's fit rules (app.css, data-zoom-band) key on the nearest 10% step, so a named size
     (Large = 87%) or an in-between value from Settings fits like the step beside it. */
  const syncZoomBand = (pct) => {
    const p = Number(pct) || 100;
    document.documentElement.dataset.zoomBand = p >= 125 ? '130' : p >= 115 ? '120' : p >= 105 ? '110' : p >= 95 ? '100' : p >= 85 ? '90' : 'low';
  };
  const pctToCssScale = (pct) => Math.round(1.5 * (pct / 100) * 1000) / 1000;
  const cssScaleToPct = (val) => Math.round(Math.max(70, Math.min(130, (Number(val) / 1.5) * 100)));
  HX.getUiScaleValue = function () {
    const docEl = document.documentElement;
    const st = docEl && docEl.style;
    const raw = st && st.getPropertyValue ? parseFloat(st.getPropertyValue('--ui-scale')) : NaN;
    if (Number.isFinite(raw) && raw >= 0.80 && raw <= 2.0) return Math.round(raw * 1000) / 1000;
    try {
      const zRaw = parseFloat(localStorage.getItem('hx.uiZoom') || '');
      if (Number.isFinite(zRaw) && zRaw >= 70 && zRaw <= 130) return pctToCssScale(Math.round(zRaw));
    } catch (e) {}
    const hit = UI_SCALES.find((x) => x.key === (docEl && docEl.dataset && docEl.dataset.scale));
    return hit ? hit.val : 1.50;
  };
  HX.getUiZoomPct = function () {
    try {
      const zRaw = parseFloat(localStorage.getItem('hx.uiZoom') || '');
      if (Number.isFinite(zRaw) && zRaw >= 70 && zRaw <= 130) return Math.round(zRaw);
    } catch (e) {}
    const docEl = document.documentElement;
    if (docEl && docEl.dataset && docEl.dataset.uiZoom) {
      const d = parseFloat(docEl.dataset.uiZoom);
      if (Number.isFinite(d) && d >= 70 && d <= 130) return Math.round(d);
    }
    return cssScaleToPct(HX.getUiScaleValue());
  };
  HX.setUiZoomPct = function (pct) {
    const clampedPct = Math.round(Math.max(70, Math.min(130, Number(pct) || 100)));
    const cssScale = pctToCssScale(clampedPct);
    const docEl = document.documentElement;
    docEl.style.setProperty('--ui-scale', String(cssScale));
    docEl.dataset.uiZoom = String(clampedPct);
    syncZoomBand(clampedPct);
    if (clampedPct === 100) {
      docEl.dataset.scale = 'xlarge';
      delete docEl.dataset.customScale;
      S.ui.scale = 'xlarge';
    } else {
      docEl.dataset.customScale = '1';
      S.ui.scale = clampedPct + '%';
    }
    try {
      localStorage.setItem('hx.uiZoom', String(clampedPct));
      if (clampedPct === 100) localStorage.setItem('hx_ui_scale', 'xlarge');
      localStorage.removeItem('hx_ui_zoom');
    } catch (e) {}
    if (HX.prefs && typeof HX.prefs.set === 'function') {
      HX.prefs.set('ui.zoom', clampedPct);
      HX.prefs.set('ui.scale', cssScale);
    }
    syncZoomBtnReadout(clampedPct);
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('scale', cssScale);
    HX.emit('zoom', clampedPct);
    if (HX.reflowToolbars) HX.reflowToolbars();
    return clampedPct;
  };
  HX.setScale = function (scale) {
    const num = Number(scale);
    if (Number.isFinite(num) && num >= 70 && num <= 130) {
      return HX.setUiZoomPct(num);
    }
    const s = UI_SCALES.some((x) => x.key === scale) ? scale : 'xlarge';
    if (s === 'xlarge') {
      return HX.setUiZoomPct(100);
    }
    const entry = UI_SCALES.find((x) => x.key === s);
    document.documentElement.dataset.scale = s;
    delete document.documentElement.dataset.customScale;
    document.documentElement.style.removeProperty('--ui-scale');
    const pct = entry ? cssScaleToPct(entry.val) : 100;
    document.documentElement.dataset.uiZoom = String(pct);
    syncZoomBand(pct);
    S.ui.scale = s;
    try { localStorage.setItem('hx_ui_scale', s); localStorage.removeItem('hx_ui_zoom'); localStorage.removeItem('hx.uiZoom'); } catch (e) {}
    if (HX.prefs && typeof HX.prefs.set === 'function') {
      HX.prefs.set('ui.zoom', pct);
      HX.prefs.set('ui.scale', entry ? entry.val : 1.5);
    }
    syncZoomBtnReadout(pct);
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('scale', s);
    HX.emit('zoom', pct);
    if (HX.reflowToolbars) HX.reflowToolbars();
  };
  HX.setUiScaleValue = function (val) {
    const pct = cssScaleToPct(Number(val) || 1.50);
    HX.setUiZoomPct(pct);
    return pctToCssScale(pct);
  };
  S.ui.scale = document.documentElement.dataset.scale || 'xlarge';
  syncZoomBtnReadout(HX.getUiZoomPct());
  /* another window picked a named size (Compact … Extra Large): this window takes it too */
  const applyNamedScaleFromOtherWindow = (name) => {
    const s = UI_SCALES.some((x) => x.key === name) ? name : 'xlarge';
    document.documentElement.dataset.scale = s;
    delete document.documentElement.dataset.customScale;
    document.documentElement.style.removeProperty('--ui-scale');
    S.ui.scale = s;
    /* the percentage comes from the named size itself: data-ui-zoom still holds this window's previous value here */
    const entry = UI_SCALES.find((x) => x.key === s);
    const pct = cssScaleToPct(entry ? entry.val : 1.5);
    document.documentElement.dataset.uiZoom = String(pct);
    syncZoomBand(pct);
    syncZoomBtnReadout(pct);
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('scale', s);
    HX.emit('zoom', pct);
    if (HX.reflowToolbars) HX.reflowToolbars();
  };
  const savedZoomPct = () => {
    try {
      const z = parseFloat(localStorage.getItem('hx.uiZoom') || '');
      if (Number.isFinite(z) && z >= 70 && z <= 130) return Math.round(z);
    } catch (e) {}
    return null;
  };
  window.addEventListener('storage', (ev) => {
    if (ev.key === 'hx.uiZoom') {
      const raw = ev.newValue != null ? parseFloat(ev.newValue) : NaN;
      if (!(Number.isFinite(raw) && raw >= 70 && raw <= 130)) {
        /* the percentage was removed: the other window chose a named size (HX.setScale). Reading that as 100% put
           this window back on Extra Large whatever was chosen. */
        let named = null;
        try { named = localStorage.getItem('hx_ui_scale'); } catch (e) {}
        applyNamedScaleFromOtherWindow(named);
        return;
      }
      const pct = Math.round(raw);
      const cssScale = pctToCssScale(pct);
      document.documentElement.style.setProperty('--ui-scale', String(cssScale));
      document.documentElement.dataset.uiZoom = String(pct);
      syncZoomBand(pct);
      if (pct === 100) {
        document.documentElement.dataset.scale = 'xlarge';
        delete document.documentElement.dataset.customScale;
      } else {
        document.documentElement.dataset.customScale = '1';
      }
      syncZoomBtnReadout(pct);
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('scale', cssScale);
      HX.emit('zoom', pct);
    } else if (ev.key === 'hx_ui_scale') {
      /* setting a percentage of exactly 100 also writes 'xlarge' here: the percentage stays in charge */
      if (savedZoomPct() == null) applyNamedScaleFromOtherWindow(ev.newValue);
    } else if (ev.key === 'hx_ui_zoom') {
      /* The old size key. Every size change in another window also removes it (HX.setUiZoomPct, HX.setScale), and
         that removal used to clear --ui-scale here: the size the 'hx.uiZoom' message had just set was lost and this
         window fell back to the default. While a percentage is saved it is in charge (as at start, index.html);
         the old key only counts without one. */
      if (savedZoomPct() != null) return;
      const zn = ev.newValue != null ? parseFloat(ev.newValue) : NaN;
      if (Number.isFinite(zn) && zn >= 0.80 && zn <= 2.0) {
        document.documentElement.style.setProperty('--ui-scale', String(zn));
        document.documentElement.dataset.customScale = '1';
        document.documentElement.dataset.uiZoom = String(cssScaleToPct(zn));
      } else {
        let named = null;
        try { named = localStorage.getItem('hx_ui_scale'); } catch (e) {}
        applyNamedScaleFromOtherWindow(named);
        return;
      }
      const pct = HX.getUiZoomPct();
      syncZoomBand(pct);
      syncZoomBtnReadout(pct);
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('scale', HX.getUiScaleValue());
      HX.emit('zoom', pct);
    }
  });

  /* ── topbar popovers (File..Help, Assistant ▾, Song Key ▾ and More ▾) with auto-dismiss & gliding ── */
  const topMenus = [
    { btn: HX.$('#btnFileMenu'), pop: HX.$('#filePop'), closeOnItemClick: true, appbarMenu: true },
    { btn: HX.$('#btnEditMenu'), pop: HX.$('#editPop'), closeOnItemClick: true, appbarMenu: true },
    { btn: HX.$('#btnCreateMenu'), pop: HX.$('#createPop'), closeOnItemClick: true, appbarMenu: true },
    { btn: HX.$('#btnViewMenu'), pop: HX.$('#viewPop'), closeOnItemClick: true, appbarMenu: true },
    { btn: HX.$('#btnOptionsMenu'), pop: HX.$('#optionsPop'), closeOnItemClick: true, appbarMenu: true },
    { btn: HX.$('#btnHelpMenu'), pop: HX.$('#helpPop'), closeOnItemClick: true, appbarMenu: true },
    { btn: HX.$('#btnAssistantMenu'), pop: HX.$('#assistantPop'), closeOnItemClick: false },
    { btn: HX.$('#btnSongKey'), pop: HX.$('#songKeyPop'), closeOnItemClick: false },
    { btn: HX.$('#btnTopToolsMenu'), pop: HX.$('#topToolsPop'), closeOnItemClick: false },
    { btn: HX.$('#btnTransportMore'), pop: HX.$('#transportPop'), closeOnItemClick: false },
  ].filter((m) => m.btn && m.pop);
  const restoreTopMenuPortal = (m) => {
    if (!m || !m.pop || !m._portalParent) return;
    if (m.pop.dataset) delete m.pop.dataset.portaledFromMore;
    if (m.pop.parentNode === document.body) {
      if (m._portalNext && m._portalNext.parentNode === m._portalParent) {
        m._portalParent.insertBefore(m.pop, m._portalNext);
      } else {
        m._portalParent.appendChild(m.pop);
      }
    }
    m._portalParent = null;
    m._portalNext = null;
    m._moreAnchor = null;
    m._forceAnchor = null;
  };
  const portalTopMenu = (m, fromMore) => {
    if (!m || !m.pop || !document.body || m.pop.parentNode === document.body) return;
    m._portalParent = m.pop.parentNode;
    m._portalNext = m.pop.nextSibling;
    if (fromMore) {
      const mp = m._portalParent && m._portalParent.closest ? m._portalParent.closest('.hx-more-pop') : null;
      if (mp) {
        m._moreAnchor = (mp.previousElementSibling && mp.previousElementSibling.classList && mp.previousElementSibling.classList.contains('hx-more-btn'))
          ? mp.previousElementSibling
          : (mp.parentElement && mp.parentElement.querySelector ? mp.parentElement.querySelector('.hx-more-btn') : null);
      }
      if (m.pop.dataset) m.pop.dataset.portaledFromMore = '1';
    }
    document.body.appendChild(m.pop);
  };
  const syncTopMenuLayer = () => {
    if (typeof document === 'undefined' || !document.querySelectorAll) return;
    document.querySelectorAll('#appNav, #app .topbar').forEach((bar) => {
      bar.classList.toggle('hx-menu-open', !!bar.querySelector('.top-pop:not([hidden])'));
    });
  };
  HX.syncTopMenuLayer = syncTopMenuLayer;
  const closeAllTopMenus = (exceptPop) => {
    topMenus.forEach((m) => {
      if (m._leaveTimer) { clearTimeout(m._leaveTimer); m._leaveTimer = 0; }
      if (m.pop !== exceptPop) {
        m.pop.hidden = true;
        m.btn.setAttribute('aria-expanded', 'false');
        restoreTopMenuPortal(m);
      }
    });
    syncTopMenuLayer();
  };
  const positionTopMenu = (m) => {
    if (!m || !m.pop || m.pop.hidden || !m.btn || !m.btn.getBoundingClientRect) return;
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 800;
    const rawR = m.btn.getBoundingClientRect();
    const btnVisible = !!(rawR && rawR.width > 0 && rawR.height > 0 && !(m.btn.closest && m.btn.closest('[hidden]')));
    let r = btnVisible ? rawR : null;
    const fallbackAnchor = m._forceAnchor || m._moreAnchor;
    if (!r && fallbackAnchor) {
      const ar = (fallbackAnchor && typeof fallbackAnchor.getBoundingClientRect === 'function')
        ? fallbackAnchor.getBoundingClientRect()
        : null;
      if (ar && ar.width > 0 && ar.height > 0) r = ar;
      else r = { left: Math.max(8, Math.round(vw / 2 - 140)), top: 44, bottom: 52, width: 280, height: 8 };
    }
    if (!r) {
      m.pop.hidden = true;
      m.btn.setAttribute('aria-expanded', 'false');
      restoreTopMenuPortal(m);
      syncTopMenuLayer();
      return;
    }
    const inMorePop = !!(m._portalParent
      ? (m._portalParent.closest && m._portalParent.closest('.hx-more-pop'))
      : (m.pop.closest && m.pop.closest('.hx-more-pop')));
    if (inMorePop || m._forceAnchor) portalTopMenu(m, inMorePop);
    /* Clamp maxWidth and left first at unconstrained left=8px so flex-wrap menus don't inflate height before clamping */
    m.pop.style.position = 'fixed';
    m.pop.style.bottom = 'auto';
    m.pop.style.right = 'auto';
    m.pop.style.left = '8px';
    m.pop.style.top = '12px';
    m.pop.style.maxWidth = Math.max(160, vw - 16) + 'px';
    m.pop.style.maxHeight = Math.max(120, vh - 24) + 'px';
    m.pop.style.overflowY = 'auto';
    m.pop.style.zIndex = (inMorePop || m._forceAnchor) ? '960' : '80';
    const prW = m.pop.getBoundingClientRect();
    let left = Math.round(r.left);
    if (left + prW.width > vw - 8) left = Math.round(vw - prW.width - 8);
    if (left < 8) left = 8;
    m.pop.style.left = left + 'px';
    /* Re-measure height at the final clamped left/maxWidth, then place strictly below or above anchor (never overlapping) */
    const pr = m.pop.getBoundingClientRect();
    const availBelow = Math.max(0, Math.floor(vh - r.bottom - 12));
    const availAbove = Math.max(0, Math.floor(r.top - 12));
    let top;
    if (pr.height <= availBelow - 4) {
      top = Math.round(r.bottom + 4);
    } else if (pr.height <= availAbove - 4) {
      top = Math.round(r.top - pr.height - 4);
    } else if (availBelow >= availAbove) {
      top = Math.round(r.bottom + 4);
      m.pop.style.maxHeight = Math.max(80, availBelow - 4) + 'px';
    } else {
      const capH = Math.max(80, availAbove - 4);
      m.pop.style.maxHeight = capH + 'px';
      const pr2 = m.pop.getBoundingClientRect();
      top = Math.max(8, Math.round(r.top - Math.min(pr2.height, capH) - 4));
    }
    m.pop.style.top = top + 'px';
  };
  const repositionOpenTopMenus = () => {
    topMenus.forEach((m) => { if (m && m.pop && !m.pop.hidden) positionTopMenu(m); });
  };
  /* Menus fill in after they open (File ▾ recent sets, View ▾ checks, Assistant ▾ LLM list, Song Key ▾ tuning
     rows from other modules). Placing them only once, before that, let wider content spill past the right edge
     of the window: watch each menu's content and place it again (once per frame) whenever it changes while open. */
  const refitTopMenuSoon = (m) => {
    if (!m || !m.pop || m.pop.hidden || m._refitRaf) return;
    const run = () => { m._refitRaf = 0; if (!m.pop.hidden) positionTopMenu(m); };
    if (typeof requestAnimationFrame === 'function') m._refitRaf = requestAnimationFrame(run);
    else run();
  };
  const watchTopMenuContent = (m) => {
    if (!m || !m.pop || m._contentObs || typeof MutationObserver !== 'function') return;
    m._contentObs = new MutationObserver(() => refitTopMenuSoon(m));
    m._contentObs.observe(m.pop, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['hidden'] });
  };
  const openTopMenu = (m) => {
    closeAllTopMenus(m.pop);
    m.pop.hidden = false;
    m.btn.setAttribute('aria-expanded', 'true');
    syncTopMenuLayer();
    watchTopMenuContent(m);
    positionTopMenu(m);
    syncTopMenuLayer();
    if (m.pop.hidden || !m.onOpen) return;
    let res = null;
    try { res = m.onOpen(); } catch (e) { if (typeof console !== 'undefined') console.warn('top menu onOpen failed', e); }
    /* Re-clamp right after synchronous population, then again once async population (e.g. File ▾ recents) settles. */
    if (!m.pop.hidden) positionTopMenu(m);
    if (res && typeof res.then === 'function') {
      res.then(() => refitTopMenuSoon(m), () => refitTopMenuSoon(m));
    }
  };
  topMenus.forEach((m) => {
    m.wrap = m.btn.closest('.top-menu');
    m.btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      if (m.pop.hidden) openTopMenu(m);
      else closeAllTopMenus(null);
    });
    if (m.appbarMenu) {
      m.btn.addEventListener('pointerenter', () => {
        const anyOpen = topMenus.some((x) => x.appbarMenu && x !== m && !x.pop.hidden);
        if (anyOpen) openTopMenu(m);
      });
    }
    if (m.wrap) {
      const cancelLeave = () => { if (m._leaveTimer) { clearTimeout(m._leaveTimer); m._leaveTimer = 0; } };
      m.wrap.addEventListener('pointerenter', cancelLeave);
      m.pop.addEventListener('pointerenter', cancelLeave);
      m.wrap.addEventListener('pointerleave', () => {
        if (m.pop.hidden || m._portalParent) return;
        cancelLeave();
        m._leaveTimer = setTimeout(() => {
          m._leaveTimer = 0;
          if (!m.pop.hidden && !m._portalParent) closeAllTopMenus(null);
        }, 220);
      });
    }
    if (m.closeOnItemClick) {
      m.pop.addEventListener('click', (ev) => {
        if (ev.target.closest('button')) closeAllTopMenus(null);
      });
    }
  });
  HX.openSongKeyPopover = function () {
    const m = topMenus.find((x) => x && x.pop && x.pop.id === 'songKeyPop');
    if (!m) return false;
    m._forceAnchor = HX.$('#topbarLeft .hx-more-btn') || HX.$('#topbar') || true;
    openTopMenu(m);
    return !m.pop.hidden;
  };
  HX.openFileMenuPopover = function () {
    const m = topMenus.find((x) => x && x.pop && x.pop.id === 'filePop');
    if (!m) return false;
    const r = m.btn && m.btn.getBoundingClientRect ? m.btn.getBoundingClientRect() : null;
    if (!r || (r.width === 0 && r.height === 0)) {
      if (m.pop.parentNode !== document.body) document.body.appendChild(m.pop);
      m._forceAnchor = HX.$('#topbarLeft') || HX.$('#topbar') || true;
    } else {
      m._forceAnchor = null;
    }
    openTopMenu(m);
    return !m.pop.hidden;
  };
  const isInsideTopMenuClick = (ev) => {
    if (ev && typeof ev.composedPath === 'function') {
      const path = ev.composedPath();
      for (let i = 0; i < path.length; i++) {
        const n = path[i];
        if (n && n.classList && (n.classList.contains('top-menu') || n.classList.contains('top-pop'))) return true;
      }
    }
    return !!(ev && ev.target && ev.target.closest && (ev.target.closest('.top-menu') || ev.target.closest('.top-pop')));
  };
  document.addEventListener('click', (ev) => {
    if (!isInsideTopMenuClick(ev)) closeAllTopMenus(null);
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') closeAllTopMenus(null);
  });
  let topMenuPosRaf = 0;
  const scheduleRepositionTopMenus = () => {
    if (!topMenus.some((m) => m && m.pop && !m.pop.hidden)) return;
    if (topMenuPosRaf) return;
    if (typeof requestAnimationFrame === 'function') {
      topMenuPosRaf = requestAnimationFrame(() => { topMenuPosRaf = 0; repositionOpenTopMenus(); });
    } else {
      repositionOpenTopMenus();
    }
  };
  window.addEventListener('resize', scheduleRepositionTopMenus);
  window.addEventListener('orientationchange', scheduleRepositionTopMenus);

  /* ── Ableton-inspired top app bar menus (File, Edit, Create, View, Options, Help) ── */
  {
    const fmtAgo = (ts) => {
      if (!ts || !Number.isFinite(ts)) return '';
      const d = Math.max(0, Math.floor(Date.now() / 1000 - ts));
      if (d < 60) return 'just now';
      if (d < 3600) return Math.floor(d / 60) + 'm ago';
      if (d < 86400) return Math.floor(d / 3600) + 'h ago';
      return Math.floor(d / 86400) + 'd ago';
    };
    const shortFolder = (dir) => {
      const s = String(dir || '');
      const parts = s.split(/[\\/]/).filter(Boolean);
      return parts.slice(-2).join('/');
    };

    const fileMenu = topMenus.find((m) => m.pop && m.pop.id === 'filePop');
    const recentList = HX.$('#fileRecentList');
    const recoveryList = HX.$('#fileRecoveryList');
    const abletonHead = HX.$('#fileAbletonHead');
    const abletonList = HX.$('#fileAbletonList');
    if (fileMenu) {
      fileMenu.onOpen = async () => {
        if (!recentList) return;
        if (!HX.api || !HX.api.inApp) {
          recentList.replaceChildren(h('div.top-pop-empty', null, 'Open in HypnoDAW app to browse local sets'));
          if (recoveryList) recoveryList.replaceChildren(h('div.top-pop-empty', null, 'Available in desktop app'));
          if (abletonHead) abletonHead.hidden = true;
          if (abletonList) abletonList.hidden = true;
          return;
        }
        recentList.replaceChildren(h('div.top-pop-empty', null, 'Scanning recent sets…'));
        if (recoveryList) recoveryList.replaceChildren(h('div.top-pop-empty', null, 'Scanning autosaves & recovery…'));
        try {
          const data = await HX.api.get('/api/daw/recent');
          const rec = (data && Array.isArray(data.recent)) ? data.recent.slice(0, 10) : [];
          if (!rec.length) {
            recentList.replaceChildren(h('div.top-pop-empty', null, 'No saved sets found yet in ~/Music/HypnoMix'));
          } else {
            recentList.replaceChildren(...rec.map((item) => {
              const bestTs = Math.max(Number(item.opened_at) || 0, Number(item.mtime) || 0);
              const ts = item.time_label || (bestTs > 1 ? fmtAgo(bestTs) : '');
              const ago = bestTs > 1 ? fmtAgo(bestTs) : '';
              const timeStr = (ts && ago && ts !== ago) ? (ts + ' (' + ago + ')') : (ts || ago);
              const sub = [shortFolder(item.folder), timeStr].filter(Boolean).join(' · ');
              return h('button.top-pop-item.top-pop-recent-item' + (item.current ? '.active-view' : ''), {
                type: 'button', role: 'menuitem', title: item.path,
                onclick: () => { if (HX.menuSession) HX.menuSession({ op: 'open', path: item.path }); },
              },
                h('div.top-pop-recent-main', null,
                  h('span.top-pop-recent-name', null, item.name || item.path),
                  sub ? h('span.top-pop-recent-sub', null, sub) : null),
                item.current ? h('span.top-pop-badge', null, 'Open') : null);
            }));
          }
          if (recoveryList) {
            const auto = (data && Array.isArray(data.autosaves)) ? data.autosaves.slice(0, 8) : [];
            if (!auto.length) {
              recoveryList.replaceChildren(h('div.top-pop-empty', null, 'No autosaves or crash-recovery files found'));
            } else {
              recoveryList.replaceChildren(...auto.map((item) => {
                const ts = item.time_label || (item.mtime ? fmtAgo(item.mtime) : '');
                const sub = [shortFolder(item.folder), ts].filter(Boolean).join(' · ');
                return h('button.top-pop-item.top-pop-recent-item', {
                  type: 'button', role: 'menuitem', title: 'Restore safely from ' + item.path,
                  onclick: () => { if (HX.menuSession) HX.menuSession({ op: 'recover', path: item.path, kind: item.kind || '' }); },
                },
                  h('div.top-pop-recent-main', null,
                    h('span.top-pop-recent-name', null, item.name || item.path),
                    sub ? h('span.top-pop-recent-sub', null, sub) : null),
                  h('span.top-pop-badge', null, item.badge || 'Autosave'));
              }));
            }
          }
          const als = (data && Array.isArray(data.ableton_projects)) ? data.ableton_projects.filter((x) => x.ext === '.als').slice(0, 5) : [];
          if (abletonHead && abletonList) {
            abletonHead.hidden = !als.length;
            abletonList.hidden = !als.length;
            if (als.length) {
              abletonList.replaceChildren(...als.map((item) => h('button.top-pop-item.top-pop-recent-item', {
                type: 'button', role: 'menuitem', title: item.path,
                onclick: () => { HX.importProject && HX.importProject(item.path, false).catch((e) => HX.toast('Could not import: ' + e.message, 8000)); },
              },
                h('div.top-pop-recent-main', null,
                  h('span.top-pop-recent-name', null, item.name),
                  h('span.top-pop-recent-sub', null, shortFolder(item.folder))),
                h('kbd', null, '.als'))));
            }
          }
        } catch (e) {
          recentList.replaceChildren(h('div.top-pop-empty', null, 'Could not list recent sets'));
          if (recoveryList) recoveryList.replaceChildren(h('div.top-pop-empty', null, 'Could not scan autosaves'));
        }
      };
    }

    const bindClick = (id, fn) => { const el = HX.$('#' + id); if (el) el.addEventListener('click', fn); };
    bindClick('btnFileNew', () => HX.openNewSetDialog && HX.openNewSetDialog());
    bindClick('btnFileOpen', () => HX.openOpenSetDialog && HX.openOpenSetDialog());
    bindClick('btnFileDemoEdm', () => HX.openEdmDemoSession && HX.openEdmDemoSession());
    bindClick('btnRevealSession', async () => {
      if (!HX.api || !HX.api.inApp) { HX.toast('Sessions live in ~/Music/HypnoMix/'); return; }
      try {
        const r = await HX.api.post('/api/daw/reveal', {});
        if (r && r.path) HX.toast('Revealed: ' + r.path, 3200);
      } catch (e) { HX.toast('Could not reveal folder: ' + e.message, 4000); }
    });

    /* Edit ▾ */
    const editMenu = topMenus.find((m) => m.pop && m.pop.id === 'editPop');
    if (editMenu) {
      editMenu.onOpen = () => {
        const u = HX.$('#btnEditUndo'), r = HX.$('#btnEditRedo');
        if (u) u.disabled = !(S.history && S.history.length);
        if (r) r.disabled = !(S.future && S.future.length);
        const hasClip = !!(S.ui && (S.ui.clipId || (HX.selectedClipIds && HX.selectedClipIds().length)));
        ['#btnEditSplit', '#btnEditDuplicate', '#btnEditDelete'].forEach((s) => {
          const b = HX.$(s); if (b) b.disabled = !hasClip;
        });
      };
    }
    bindClick('btnEditUndo', () => HX.undo && HX.undo());
    bindClick('btnEditRedo', () => HX.redo && HX.redo());
    bindClick('btnEditSplit', () => {
      const f = S.ui.clipId && HX.findClip && HX.findClip(S.ui.clipId);
      if (!f) { HX.toast('Select a clip to split'); return; }
      const rawAt = HX.pos ? HX.pos() : 0;
      const at = HX.snapBeat ? HX.snapBeat(rawAt) : rawAt;
      const c = f.clip;
      if (at <= c.start + 1e-6 || at >= c.start + c.len - 1e-6) {
        HX.toast('Put the playhead inside ' + c.name + ' to split it');
        return;
      }
      HX.commit && HX.commit('Split ' + c.name + ' at ' + HX.bbtStr(at), [{
        trackId: f.track.id, param: 'regionSplit', key: c.id, before: Object.assign({}, c), after: at,
      }]);
    });
    bindClick('btnEditDuplicate', () => HX.duplicateClip && HX.duplicateClip());
    bindClick('btnEditDelete', () => {
      const ids = (HX.selectedClipIds && HX.selectedClipIds()) || (S.ui.clipId ? [S.ui.clipId] : []);
      const found = ids.map((id) => HX.findClip && HX.findClip(id)).filter(Boolean);
      if (!found.length) { HX.toast('Select a clip to delete'); return; }
      const ops = found.map((x) => ({
        trackId: x.track.id, param: 'regionRemove', key: x.clip.id,
        before: { clip: Object.assign({}, x.clip), index: x.track.clips.indexOf(x.clip) }, after: null,
      }));
      HX.commit && HX.commit(found.length > 1 ? ('Delete ' + found.length + ' clips') : ('Delete ' + found[0].clip.name), ops);
      if (HX.setSelectedClips) HX.setSelectedClips([]);
    });
    bindClick('btnEditSelectAll', () => {
      const allIds = [];
      ((S.session && S.session.tracks) || []).forEach((tr) => (tr.clips || []).forEach((cl) => allIds.push(cl.id)));
      if (HX.setSelectedClips) HX.setSelectedClips(allIds);
      if (HX.arrange) HX.arrange.dirty = true;
      HX.toast('Selected ' + allIds.length + ' clips');
    });
    bindClick('btnEditTimeOps', () => {
      if (HX.timeOps && HX.timeOps.openMenu) {
        const anchor = HX.$('#timeBtn') || HX.$('#btnEditMenu') || HX.$('#appNav') || document.body;
        const r = anchor && anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : null;
        HX.timeOps.openMenu((r && r.width > 0 && r.height > 0) ? anchor : (HX.$('#appNav') || document.body));
      } else {
        HX.toast('Switch to Arrange view for Time operations');
      }
    });

    /* Create ▾ */
    bindClick('btnCreateAudio', () => HX.addTrack && HX.addTrack('audio'));
    bindClick('btnCreateMidi', () => HX.addTrack && HX.addTrack('midi'));
    bindClick('btnCreateBus', () => HX.addTrack && HX.addTrack('bus'));
    bindClick('btnCreateGroup', () => HX.groups && HX.groups.create && HX.groups.create());
    bindClick('btnCreateLocator', () => HX.locators && HX.locators.add && HX.locators.add());
    bindClick('btnCreateAiPart', () => {
      if (HX.openAiPartModal) HX.openAiPartModal({ asked: true });
      else if (HX.setView && HX.getGenerativeMode && HX.getGenerativeMode()) HX.setView('create');
      else HX.settings && HX.settings.open('generative');
    });
    bindClick('btnCreateModular', () => HX.modularPlugin && HX.modularPlugin.open({ mode: 'full' }));
    bindClick('btnCreateBrowse', () => {
      app.classList.remove('browser-min');
      if (HX.prefs) HX.prefs.set('browserMin', false);
      HX.syncPanelToggles && HX.syncPanelToggles();
      HX.browserSearch && HX.browserSearch.focus && HX.browserSearch.focus();
    });

    /* View ▾ */
    const viewMenu = topMenus.find((m) => m.pop && m.pop.id === 'viewPop');
    if (viewMenu) {
      viewMenu.onOpen = () => {
        const curV = (S.ui && S.ui.view) || 'arrange';
        HX.$$('[data-view-menu]', viewMenu.pop).forEach((b) => {
          const on = b.dataset.viewMenu === curV;
          b.classList.toggle('checked', on);
          b.classList.toggle('active-view', on);
        });
        const tog = (id, on) => { const b = HX.$('#' + id); if (b) b.classList.toggle('checked', !!on); };
        tog('btnViewToggleBrowser', !app.classList.contains('browser-min'));
        tog('btnViewToggleDevices', !app.classList.contains('bottom-min') && curV !== 'review');
        tog('btnViewTogglePush3', curV === 'controller' || !!(HX.push3 && HX.push3.isOpen && HX.push3.isOpen()));
        tog('btnViewChordTrack', HX.chordTrack && HX.chordTrack.isShown());
        tog('btnViewToggleAssistant', !app.classList.contains('dock-min'));
        tog('btnViewFloatAssistant', app.classList.contains('as-floating'));
      };
      HX.$$('[data-view-menu]', viewMenu.pop).forEach((b) => {
        b.addEventListener('click', () => {
          const tv = b.dataset.viewMenu;
          if (tv === 'looper' && HX.openLooperView) {
            HX.openLooperView();
            return;
          }
          HX.setView && HX.setView(tv);
        });
      });
    }
    bindClick('btnViewToggleBrowser', () => HX.toggleBrowser && HX.toggleBrowser());
    bindClick('btnViewToggleDevices', () => HX.toggleBottom && HX.toggleBottom());
    bindClick('btnViewTogglePush3', () => HX.push3 && HX.push3.toggle && HX.push3.toggle());
    bindClick('btnViewToggleAssistant', () => HX.toggleDock && HX.toggleDock());
    bindClick('btnViewFloatAssistant', () => HX.toggleAssistantFloat && HX.toggleAssistantFloat());
    bindClick('btnViewFoldGroups', async () => {
      const list = (HX.groups && HX.groups.list) || [];
      if (!list.length) { HX.toast('No track groups in this session'); return; }
      const anyOpen = list.some((g) => !g.folded);
      for (const g of list) {
        if (HX.groups.fold) await HX.groups.fold(g, anyOpen);
      }
      HX.toast(anyOpen ? 'Folded all groups' : 'Unfolded all groups');
    });
    bindClick('btnViewTheme', () => { const b = HX.$('#btnTheme'); if (b) b.click(); });
    bindClick('btnViewZoomReset', () => { HX.setScale && HX.setScale('xlarge'); HX.toast && HX.toast('UI Zoom: 100%', 1400); });

    /* Options ▾ */
    const optMenu = topMenus.find((m) => m.pop && m.pop.id === 'optionsPop');
    if (optMenu) {
      optMenu.onOpen = () => {
        const tog = (id, on) => { const b = HX.$('#' + id); if (b) b.classList.toggle('checked', !!on); };
        tog('btnOptMetro', !!(HX.T && HX.T.metro));
        tog('btnOptLoop', !!(S.session && S.session.loop && S.session.loop.on));
        tog('btnOptFollow', !!(HX.arrange && HX.arrange.isFollowing ? HX.arrange.isFollowing() : true));
        tog('btnOptLowLatency', !!(HX.lowLatency && ((HX.lowLatency.getSummary && HX.lowLatency.getSummary().enabled) || (HX.lowLatency.state && HX.lowLatency.state.enabled))));
        const abBtn = HX.$('#btnTopMixAB');
        tog('btnOptMixAB', !!(abBtn && abBtn.classList.contains('on')));
        const monoBtn = HX.$('#btnTopMono');
        tog('btnOptMono', !!(monoBtn && monoBtn.classList.contains('on')));
        const curSec = typeof HX.getAutosaveIntervalSec === 'function' ? HX.getAutosaveIntervalSec() : 60;
        HX.$$('[data-autosave-sec]', optMenu.pop).forEach((b) => {
          b.classList.toggle('checked', Number(b.dataset.autosaveSec) === curSec);
        });
      };
    }
    bindClick('btnOptMetro', () => HX.toggleMetro && HX.toggleMetro());
    bindClick('btnOptLoop', () => HX.toggleLoop && HX.toggleLoop());
    bindClick('btnOptFollow', () => { const on = HX.arrange && HX.arrange.toggleFollow && HX.arrange.toggleFollow(); HX.toast && HX.toast('Follow ' + (on ? 'on' : 'off')); });
    bindClick('btnOptLowLatency', () => HX.lowLatency && HX.lowLatency.toggle && HX.lowLatency.toggle());
    bindClick('btnOptMixAB', () => { const b = HX.$('#btnTopMixAB'); if (b) b.click(); });
    bindClick('btnOptMono', () => { const b = HX.$('#btnTopMono'); if (b) b.click(); });
    HX.$$('[data-autosave-sec]', HX.$('#optionsPop')).forEach((b) => {
      b.addEventListener('click', () => {
        const sec = Number(b.dataset.autosaveSec);
        if (HX.setAutosaveIntervalSec) HX.setAutosaveIntervalSec(sec);
      });
    });
    bindClick('btnOptSettings', () => HX.settings && HX.settings.open && HX.settings.open());

    /* Help ▾ */
    bindClick('btnHelpCan', () => { if (typeof window.openWhatItCanDo === 'function') window.openWhatItCanDo(); });
    bindClick('btnHelpTour', () => { const b = HX.$('#btnTour'); if (b) b.click(); });
    bindClick('btnHelpSetup', () => { if (typeof window.openSetup === 'function') window.openSetup(); else if (HX.openAppOverlay) HX.openAppOverlay('setup'); });
    bindClick('btnHelpShortcuts', () => HX.showHelp && HX.showHelp());
    bindClick('btnHelpEdmDemo', () => HX.openEdmDemoSession && HX.openEdmDemoSession());
    bindClick('btnHelpRestartEngine', () => HX.restartEngine && HX.restartEngine());
    bindClick('btnHelpRemoteSupport', () => HX.openRemoteSupportDialog && HX.openRemoteSupportDialog());
    bindClick('btnHelpWiki', () => HX.openAppOverlay && HX.openAppOverlay('wiki'));
    bindClick('btnHelpTeacher', () => HX.openAppOverlay && HX.openAppOverlay('teach'));

    /* Bridge for native macOS system menu bar items (Hypnomix.swift): ensures clip-edit buttons
       stay synced even when their in-window dropdown menu is hidden on macOS. */
    HX.triggerNativeMenu = function (selector) {
      const el = selector ? document.querySelector(selector) : null;
      if (!el) return false;
      if (selector === '#btnEditSplit' || selector === '#btnEditDuplicate' || selector === '#btnEditDelete') {
        el.disabled = false;
      }
      if (el.disabled) return false;
      el.click();
      return true;
    };
  }

  /* ── Song Key / Scale pill + Mini Stereo Master Meter (topbar Row 1) ── */
  {
    const ROOTS = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
    const FLAT_ROOTS = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
    /* a key is named the way musicians write it: Db major and Bb minor, not C# major and A# minor */
    const rootName = (root, scaleId) => {
      const minor = /minor|aeolian|dorian|phrygian|locrian/.test(String(scaleId || ''));
      const rel = ((root + (minor ? 3 : 0)) % 12 + 12) % 12;
      return ([5, 10, 3, 8, 1].includes(rel) ? FLAT_ROOTS : ROOTS)[root] || 'C';
    };
    const SHORT_SCALE = {
      major: 'Major', minor: 'Minor', dorian: 'Dorian', phrygian: 'Phrygian',
      lydian: 'Lydian', mixolydian: 'Mixolydian', locrian: 'Locrian',
      minor_pentatonic: 'Min Pent', major_pentatonic: 'Maj Pent',
      blues: 'Blues', harmonic_minor: 'Harm Min', melodic_minor: 'Mel Min',
      whole_tone: 'Whole Tone', diminished: 'Diminished', half_whole_dim: 'Half-Whole Dim',
      whole_half_dim: 'Whole-Half Dim', chromatic: 'Chromatic',
      phrygian_dominant: 'Phrygian Dom', lydian_dominant: 'Lydian Dom',
      altered: 'Altered', hungarian_minor: 'Hungarian Min', double_harmonic: 'Double Harm',
      hirajoshi: 'Hirajoshi', in_sen: 'In Sen', iwato: 'Iwato', pelog: 'Pelog',
      kumoi: 'Kumoi', yo: 'Yo', prometheus: 'Prometheus', enigmatic: 'Enigmatic',
      neapolitan_minor: 'Neap Min', neapolitan_major: 'Neap Maj',
      persian: 'Persian', arabic: 'Arabic', spanish: 'Spanish', gypsy: 'Gypsy',
      bebop_dominant: 'Bebop Dom', bebop_major: 'Bebop Maj', super_locrian: 'Super Locrian',
      none: 'Off',
    };
    const formatScaleLabel = (sid) => {
      if (sid === 'none') return 'Scale Off';
      if (SHORT_SCALE[sid]) return SHORT_SCALE[sid];
      if (HX.midiTools && HX.midiTools.SCALES && HX.midiTools.SCALES[sid] && HX.midiTools.SCALES[sid].name) {
        return HX.midiTools.SCALES[sid].name;
      }
      return String(sid || '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
    };
    const keyLbl = HX.$('#songKeyLabel');
    const rootsBox = HX.$('#songKeyRoots');
    const scalesBox = HX.$('#songKeyScales');
    const songKey = { root: 9, scaleId: 'minor' }; /* default A Minor */
    try {
      const saved = JSON.parse(localStorage.getItem('hx_song_key_scale') || 'null');
      if (saved && typeof saved.root === 'number' && saved.root >= 0 && saved.root < 12) songKey.root = saved.root;
      if (saved && typeof saved.scaleId === 'string') songKey.scaleId = saved.scaleId;
    } catch (e) {}

    function renderSongKeyUI() {
      const noteName = rootName(songKey.root, songKey.scaleId);
      const scLabel = formatScaleLabel(songKey.scaleId);
      if (keyLbl) keyLbl.textContent = songKey.scaleId === 'none' ? 'Scale: Off' : (noteName + ' ' + scLabel);
      if (rootsBox) {
        rootsBox.replaceChildren();
        ROOTS.forEach((rn, idx) => {
          rootsBox.append(HX.h('button.sk-root-btn' + (idx === songKey.root ? '.on' : ''), {
            type: 'button',
            onclick: (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); setSongKey(idx, songKey.scaleId === 'none' ? 'minor' : songKey.scaleId, true); },
          }, rn));
        });
      }
      if (scalesBox) {
        scalesBox.replaceChildren();
        const scaleIds = (HX.midiTools && HX.midiTools.SCALES) ? Object.keys(HX.midiTools.SCALES) : ['major', 'minor', 'dorian', 'mixolydian', 'harmonic_minor', 'minor_pentatonic', 'major_pentatonic', 'blues', 'chromatic'];
        scaleIds.concat(['none']).forEach((sid) => {
          const lbl = formatScaleLabel(sid);
          scalesBox.append(HX.h('button.sk-scale-btn' + (sid === songKey.scaleId ? '.on' : ''), {
            type: 'button',
            onclick: (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); setSongKey(songKey.root, sid, true); },
          }, lbl));
        });
      }
    }

    function setSongKey(root, scaleId, broadcast) {
      songKey.root = ((parseInt(root, 10) || 0) % 12 + 12) % 12;
      songKey.scaleId = scaleId || 'minor';
      if (S.session) delete S.session._keyDefault;
      try { localStorage.setItem('hx_song_key_scale', JSON.stringify(songKey)); } catch (e) {}
      if (S.session) {
        S.session.key = rootName(songKey.root, songKey.scaleId);
        S.session.scale = songKey.scaleId === 'none' ? '' : songKey.scaleId;
      }
      renderSongKeyUI();
      if (broadcast) HX.emit('song-key', { root: songKey.root, scaleId: songKey.scaleId, source: 'topbar' });
    }
    HX.getSongKey = () => ({ root: songKey.root, scaleId: songKey.scaleId, label: rootName(songKey.root, songKey.scaleId) + ' ' + formatScaleLabel(songKey.scaleId) });
    HX.setSongKey = (root, scaleId) => setSongKey(root, scaleId, true);
    HX.on('song-key', (ev) => {
      if (!ev || ev.source === 'topbar') return;
      setSongKey(ev.root, ev.scaleId, false);
    });
    HX.on('session', () => {
      if (S.session && HX.midiTools && HX.midiTools.parseSongKeyScale) {
        const parsed = HX.midiTools.parseSongKeyScale(S.session);
        if (parsed) { setSongKey(parsed.root, parsed.scaleId, false); return; }
      }
      /* the song names no key: show the last one used, marked as a stand-in so a key the Chord Track knows can replace it */
      if (S.session) { S.session.key = rootName(songKey.root, songKey.scaleId); S.session.scale = songKey.scaleId === 'none' ? '' : songKey.scaleId; S.session._keyDefault = true; }
      renderSongKeyUI();
    });
    renderSongKeyUI();

    /* ── Native DAW-styled Modal Overlay for Top App Bar tabs (Songs, Preferences, Assistant, Wiki, Teacher, Live, Tools, Store, Setup) ── */
    {
      const APP_TABS = [
        { hash: 'home',  label: 'Songs',       sub: 'Recent scans, open projects & quick mix review' },
        { hash: 'prefs', label: 'Preferences', sub: 'Personal mixing preferences & workflow defaults (saved live)' },
        { hash: 'wiki',  label: 'Wiki',        sub: 'Guides, lessons, commands & troubleshooting' },
        { hash: 'teach', label: 'Teacher',     sub: 'Step-by-step guided songwriting & production course' },
        { hash: 'store', label: 'Store',       sub: 'Free & open-source plug-ins, instruments, soundpacks & samples' },
        { hash: 'setup', label: 'Setup',       sub: 'Studio engine, API keys, audio settings & updates' },
      ];
      let appOv = null, appPane = null, appTitleEl = null, appSubEl = null, appFullLink = null, activeHash = 'home';
      const navBtns = new Map();
      const cache = Object.create(null);

      async function fetchJson(url) {
        if (HX.api && typeof HX.api.get === 'function') return HX.api.get(url);
        const r = await fetch(url, { headers: window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {} });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      }
      async function postJson(url, body) {
        if (HX.api && typeof HX.api.post === 'function') return HX.api.post(url, body);
        const r = await fetch(url, {
          method: 'POST',
          headers: Object.assign({ 'Content-Type': 'application/json' }, window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {}),
          body: JSON.stringify(body || {}),
        });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      }

      function renderSongsTab(pane, data) {
        const scans = (data && data.scans) || [];
        const head = HX.h('div.hx-ov-toolbar', null,
          HX.h('button.btn.sm.primary', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.setView) HX.setView('review'); } }, '✦ Open Studio Review'),
          HX.h('button.btn.sm', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.settings) HX.settings.open('audio'); } }, '⚙ Audio & Engine Settings'),
          HX.h('span.hx-ov-meta', null, scans.length + ' recent song scan' + (scans.length === 1 ? '' : 's')));
        const grid = HX.h('div.hx-ov-grid');
        if (!scans.length) {
          grid.append(HX.h('div.hx-ov-card', null,
            HX.h('b', null, (S.session && S.session.name) || 'Current Studio Session'),
            HX.h('p', null, 'No saved song scans yet. Click "✦ Open Studio Review" to scan your current mix or open the full Songs view to scan a folder of stems.')));
        } else {
          scans.slice(0, 24).forEach((sc) => {
            const title = sc.name || sc.title || sc.dir || 'Song';
            const sub = [sc.when || sc.updated || '', sc.findings != null ? (sc.findings + ' findings') : '', sc.dir || ''].filter(Boolean).join(' · ');
            grid.append(HX.h('div.hx-ov-card', null,
              HX.h('b', null, title),
              HX.h('small', null, sub || 'Scanned project'),
              HX.h('div.hx-ov-card-acts', null,
                HX.h('button.btn.sm', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.setView) HX.setView('review'); } }, 'Review in Studio'))));
          });
        }
        pane.replaceChildren(head, grid);
      }

      function renderPrefsTab(pane, list) {
        const rows = Array.isArray(list) ? list : [];
        const wrap = HX.h('div.hx-ov-list');
        if (!rows.length) {
          wrap.append(HX.h('div.hx-ov-card', null, HX.h('b', null, 'Preferences'), HX.h('p', null, 'No preferences loaded from server.')));
        }
        rows.forEach((item) => {
          const words = HX.settings.prefWords(item);
          const save = async (e) => {
            const nv = e.target.value;
            try {
              await postJson('/api/prefs', { [item.key]: nv });
              item.value = nv;
              if (HX.toast) HX.toast('Saved. ' + words.title.split(' (')[0], 1800);
            } catch (err) {
              if (HX.toast) HX.toast('Could not save that: ' + err.message, 2400);
            }
          };
          let ctrl;
          if (words.options.length) {
            ctrl = HX.h('select.hx-ov-sel', { 'aria-label': words.title, onchange: save },
              ...words.options.map((o) => HX.h('option', { value: o.value, selected: o.value === words.now }, o.label)));
            ctrl.value = words.now;
          } else {
            ctrl = HX.h('input.hx-ov-in', { type: 'text', value: words.now, placeholder: item.hint || '', 'aria-label': words.title, onchange: save });
          }
          wrap.append(HX.h('div.hx-ov-row', null,
            HX.h('div.hx-ov-row-info', null,
              HX.h('b', null, words.title),
              words.why ? HX.h('small', null, words.why) : null),
            HX.h('div.hx-ov-row-ctl', null, ctrl)));
        });
        wrap.append(HX.h('div.hx-ov-row', null,
          HX.h('div.hx-ov-row-info', null,
            HX.h('b', null, 'Studio Link'),
            HX.h('small', null, 'Lets the HypnoMix app on a phone or tablet you pair play, stop and mix the open session and, if you allow it, send notes and orders for your remixes. Off unless you turn it on.')),
          HX.h('div.hx-ov-row-ctl', null, HX.h('a.btn.sm', { href: '/studio-link', target: '_blank', rel: 'noopener' }, 'Open Studio Link ↗'))));
        pane.replaceChildren(wrap);
      }

      function renderAssistantTab(pane, data) {
        const st = (data && data.settings) || {};
        const items = (data && data.items) || [];
        const topCard = HX.h('div.hx-ov-card', null,
          HX.h('div.hx-ov-card-h', null,
            HX.h('b', null, 'AI Assistant Status'),
            HX.h('button.btn.sm.primary', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.focusAssistant) HX.focusAssistant(); } }, 'Focus Studio AI Chat')),
          HX.h('div.hx-ov-kv', null,
            HX.h('span', null, 'Provider: ' + (st.provider || 'auto')),
            HX.h('span', null, 'Model: ' + (st.model || 'default')),
            HX.h('span', null, 'Messages: ' + items.length)));
        const hist = HX.h('div.hx-ov-list');
        if (!items.length) {
          hist.append(HX.h('div.hx-ov-card', null, HX.h('p', null, 'No conversation messages yet. Use the Studio AI Chat dock or click "Focus Studio AI Chat" above to start mixing with AI.')));
        } else {
          items.slice(-20).forEach((m) => {
            const role = m.role || m.kind || 'assistant';
            const text = m.text || m.content || m.body || '';
            if (!text) return;
            hist.append(HX.h('div.hx-ov-card', null,
              HX.h('small', null, role.toUpperCase()),
              HX.h('p', null, String(text).slice(0, 600))));
          });
        }
        pane.replaceChildren(topCard, hist);
      }

      function renderWikiTab(pane, data) {
        const arts = (data && data.articles) || [];
        const artCache = (cache._wikiArticles = cache._wikiArticles || Object.create(null));
        let query = '';
        let selected = arts[0] || null;
        let loadSeq = 0;
        const searchIn = HX.h('input.hx-ov-search', {
          type: 'search', placeholder: 'Search ' + arts.length + ' wiki articles, guides & commands…', 'aria-label': 'Search Wiki',
          oninput: (e) => { query = e.target.value.trim().toLowerCase(); draw(); },
        });
        const listEl = HX.h('aside.hx-wiki-nav', { 'aria-label': 'Wiki navigation' });
        const readEl = HX.h('article.hx-wiki-article');

        /* Auto-split dense wall-of-text paragraphs (> 300 chars or inline <strong>Heading:</strong> chains) into crisp scannable paragraphs */
        function breakLongParagraphs(container) {
          Array.from(container.querySelectorAll('p')).forEach((p) => {
            if (p.classList.contains('sub') || p.closest('blockquote, td, li, figcaption')) return;
            const strongs = Array.from(p.children).filter((ch) => ch.tagName === 'STRONG' && ch.previousSibling);
            /* Split paragraphs that pack multiple bold lead-ins ("First pass: ... Engineer mode: ... Hands-on mode: ...") */
            if (strongs.length >= 2 && (p.textContent || '').length > 220) {
              const chunks = [];
              let cur = document.createElement('p');
              Array.from(p.childNodes).forEach((node) => {
                if (node.nodeType === 1 && node.tagName === 'STRONG' && cur.childNodes.length > 0 && (cur.textContent || '').trim().length > 24) {
                  chunks.push(cur);
                  cur = document.createElement('p');
                }
                cur.appendChild(node.cloneNode(true));
              });
              if ((cur.textContent || '').trim()) chunks.push(cur);
              if (chunks.length > 1) {
                chunks.forEach((c) => p.parentNode.insertBefore(c, p));
                p.remove();
                return;
              }
            }
            /* Split plain long paragraphs (> 340 chars) cleanly on sentence boundaries (~2 sentences per paragraph) */
            const txt = (p.textContent || '').trim();
            if (txt.length > 340 && p.children.length <= 2) {
              const htmlNodes = Array.from(p.childNodes);
              if (htmlNodes.every((n) => n.nodeType === 3 || n.tagName === 'A' || n.tagName === 'CODE' || n.tagName === 'EM' || n.tagName === 'STRONG')) {
                const sentences = [];
                let buf = [];
                let bufLen = 0;
                const flush = () => {
                  if (!buf.length) return;
                  const np = document.createElement('p');
                  buf.forEach((n) => np.appendChild(n));
                  if ((np.textContent || '').trim()) sentences.push(np);
                  buf = []; bufLen = 0;
                };
                htmlNodes.forEach((node) => {
                  if (node.nodeType === 3) {
                    const parts = node.textContent.replace(/([.!?])\s+(?=[A-Z0-9"'])/g, '$1\u0000').split('\u0000');
                    parts.forEach((part, pi) => {
                      if (!part) return;
                      buf.push(document.createTextNode((pi > 0 ? '' : '') + part + (pi < parts.length - 1 ? ' ' : '')));
                      bufLen += part.length;
                      if (pi < parts.length - 1 && bufLen >= 190) flush();
                    });
                  } else {
                    buf.push(node.cloneNode(true));
                    bufLen += (node.textContent || '').length;
                  }
                });
                flush();
                if (sentences.length > 1) {
                  sentences.forEach((np) => p.parentNode.insertBefore(np, p));
                  p.remove();
                }
              }
            }
          });
        }

        function appendSafeHtml(target, htmlStr) {
          if (!htmlStr || typeof DOMParser === 'undefined') {
            target.append(HX.h('div.hx-ov-prose.wa', null, String(htmlStr || '')));
            return;
          }
          const parsed = new DOMParser().parseFromString(String(htmlStr), 'text/html');
          parsed.querySelectorAll('script, iframe, object, embed, style, base, meta, link, form').forEach((n) => n.remove());
          parsed.querySelectorAll('*').forEach((el) => {
            Array.from(el.attributes || []).forEach((at) => {
              const nm = at.name.toLowerCase();
              if (/^on/i.test(nm) || nm === 'srcdoc' || nm === 'formaction') el.removeAttribute(at.name);
              if ((nm === 'href' || nm === 'src' || nm === 'xlink:href') && /^\s*(javascript|data|vbscript):/i.test(at.value)) el.removeAttribute(at.name);
            });
          });
          const host = HX.h('div.hx-ov-prose.wa');
          Array.from(parsed.body.childNodes).forEach((node) => {
            host.append(document.importNode(node, true));
          });
          breakLongParagraphs(host);

          /* Ensure every video plays cleanly in wide format with full controls & offline fallback link */
          host.querySelectorAll('video').forEach((v) => {
            v.setAttribute('controls', '');
            v.setAttribute('playsinline', '');
            if (!v.getAttribute('preload')) v.setAttribute('preload', 'metadata');
            const src = v.getAttribute('src') || v.getAttribute('data-src') || '';
            if (!v.getAttribute('src') && src) v.setAttribute('src', src);
            if (/^https?:/.test(src)) {
              const note = HX.h('div.wnet', null, 'Video stream · ', HX.h('a', { href: src, target: '_blank', rel: 'noopener' }, 'Open direct video ↗'));
              (v.closest('.frame-paper') || v).after(note);
            }
          });

          /* Add Copy button to terminal code blocks (.term pre) */
          host.querySelectorAll('.term pre').forEach((pre) => {
            const copyBtn = HX.h('button.wcopy', {
              type: 'button',
              onclick: () => {
                const raw = (pre.textContent || '').replace(/^\s*\$\s?/gm, '').trim();
                if (navigator.clipboard && navigator.clipboard.writeText) {
                  navigator.clipboard.writeText(raw).then(() => {
                    copyBtn.textContent = 'Copied ✓';
                    setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1300);
                  }).catch(() => {});
                }
              },
            }, 'Copy');
            pre.parentNode.insertBefore(copyBtn, pre);
          });

          /* Build quick in-article Table of Contents pills from h2/h3 headings */
          const headings = Array.from(host.querySelectorAll('h2, h3')).filter((hd) => (hd.textContent || '').trim().length > 1);
          if (headings.length >= 2) {
            const toc = HX.h('nav.hx-wiki-toc', { 'aria-label': 'On this page' },
              HX.h('span.hx-wiki-toc-lbl', null, 'On this page'));
            headings.forEach((hd, idx) => {
              if (!hd.id) hd.id = 'hx-wsec-' + idx;
              toc.append(HX.h('button.hx-wiki-toc-btn', {
                type: 'button',
                onclick: () => hd.scrollIntoView({ behavior: 'smooth', block: 'start' }),
              }, hd.textContent.trim()));
            });
            target.append(toc);
          }

          /* Wire internal wiki cross-links (a[data-wiki] & a[data-jump]) */
          host.addEventListener('click', (ev) => {
            const a = ev.target && ev.target.closest ? ev.target.closest('a[data-wiki], a[data-jump]') : null;
            if (!a) return;
            ev.preventDefault();
            const jumpId = a.getAttribute('data-jump');
            if (jumpId) {
              const sec = (typeof CSS !== 'undefined' && CSS.escape)
                ? host.querySelector('#' + CSS.escape(jumpId))
                : Array.from(host.querySelectorAll('[id]')).find((n) => n.id === jumpId);
              if (sec) sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
              return;
            }
            const targetId = a.getAttribute('data-wiki');
            const hit = arts.find((x) => x.id === targetId);
            if (hit) { selected = hit; draw(); readEl.scrollTop = 0; }
          });
          target.append(host);
        }

        async function drawReader() {
          if (!selected) { readEl.replaceChildren(HX.h('p.hx-ov-meta', null, 'Select an article on the left.')); return; }
          const mySeq = ++loadSeq;
          const artId = selected.id;
          const idx = arts.indexOf(selected);
          const prevArt = idx > 0 ? arts[idx - 1] : null;
          const nextArt = idx >= 0 && idx < arts.length - 1 ? arts[idx + 1] : null;

          const crumb = HX.h('div.hx-wiki-crumb', null,
            HX.h('span', null, 'Wiki'),
            HX.h('span.sep-ch', null, '/'),
            HX.h('span', null, selected.group || 'Guide'),
            selected.no ? HX.h('span.hx-wiki-no', null, selected.no) : null);

          readEl.replaceChildren(
            crumb,
            HX.h('h1.hx-wiki-h1', null, selected.title || ''),
            selected.sub ? HX.h('p.hx-wiki-sub', null, selected.sub) : null,
            HX.h('div.hx-ov-loading', null, 'Loading article…'));

          try {
            const full = artCache[artId] || await fetchJson('/api/wiki/article?id=' + encodeURIComponent(artId));
            artCache[artId] = full;
            if (mySeq !== loadSeq) return;
            readEl.replaceChildren(
              crumb,
              HX.h('h1.hx-wiki-h1', null, full.title || selected.title || ''),
              (full.sub || selected.sub) ? HX.h('p.hx-wiki-sub', null, full.sub || selected.sub) : null);
            if (full && full.html) appendSafeHtml(readEl, full.html);
            else readEl.append(HX.h('div.hx-ov-prose.wa', null, (full && full.text) || selected.text || ''));

            /* Prev / Next standard Wiki footer */
            const navFoot = HX.h('div.hx-wiki-next', null,
              prevArt ? HX.h('button.btn.sm', { type: 'button', onclick: () => { selected = prevArt; draw(); readEl.scrollTop = 0; } }, '← ' + prevArt.title) : HX.h('span'),
              nextArt ? HX.h('button.btn.sm', { type: 'button', onclick: () => { selected = nextArt; draw(); readEl.scrollTop = 0; } }, nextArt.title + ' →') : HX.h('span'));
            readEl.append(navFoot);
          } catch (err) {
            if (mySeq !== loadSeq) return;
            readEl.replaceChildren(crumb, HX.h('h1.hx-wiki-h1', null, selected.title || ''), HX.h('div.hx-ov-prose.wa', null, selected.text || ''));
          }
        }

        function draw() {
          listEl.replaceChildren(HX.h('div.hx-wiki-search-wrap', null, searchIn));
          const filtered = arts.filter((a) => !query || (String(a.title || '') + ' ' + String(a.sub || '') + ' ' + String(a.group || '') + ' ' + String(a.text || '')).toLowerCase().includes(query));
          if (!filtered.includes(selected)) selected = filtered[0] || null;
          let curGroup = null;
          const navList = HX.h('div.hx-wiki-nav-list');
          filtered.forEach((a) => {
            const grp = a.group || 'General';
            if (grp !== curGroup) {
              curGroup = grp;
              navList.append(HX.h('div.hx-wiki-grp-h', null, grp));
            }
            const btn = HX.h('button.hx-wiki-link' + (a === selected ? '.on' : ''), {
              type: 'button',
              onclick: () => { selected = a; draw(); readEl.scrollTop = 0; },
            },
              a.no ? HX.h('small.hx-wiki-num', null, a.no) : null,
              HX.h('span', null, a.title || a.id));
            navList.append(btn);
          });
          if (!filtered.length) navList.append(HX.h('p.hx-ov-meta', null, 'No matching articles.'));
          listEl.append(navList);
          drawReader();
        }
        draw();
        pane.replaceChildren(HX.h('div.hx-wiki-shell', null, listEl, readEl));
      }

      function renderTeacherTab(pane, data) {
        const chapters = (data && data.chapters) || [];
        const rawLevels = (data && data.levels) || {};
        const levels = Array.isArray(rawLevels)
          ? rawLevels.map((lv) => (typeof lv === 'string' ? [lv, lv] : [lv.id || '', lv.title || lv.name || '']))
          : Object.keys(rawLevels).map((k) => [k, rawLevels[k]]);
        const doneSet = new Set((data && data.done) || []);
        let activeCh = chapters[0] || null;
        let activeStep = (activeCh && activeCh.steps && activeCh.steps[0]) || null;

        const levelPills = HX.h('div.hx-ov-pills');
        levels.forEach(([lvId, lvTitle]) => {
          levelPills.append(HX.h('button.hx-ov-pill' + (lvId === (data && data.level) ? '.on' : ''), {
            type: 'button',
            onclick: async () => {
              try {
                const fresh = await fetchJson('/api/teach/state?daw=' + encodeURIComponent((data && data.daw) || 'hypnomix') + '&level=' + encodeURIComponent(lvId));
                cache.teach = fresh;
                renderTeacherTab(pane, fresh);
              } catch (_) {}
            },
          }, String(lvTitle || lvId)));
        });

        const listEl = HX.h('div.hx-ov-split-list');
        const readEl = HX.h('div.hx-ov-split-read');

        function drawStep() {
          if (!activeStep) { readEl.replaceChildren(HX.h('p.hx-ov-meta', null, 'Choose a lesson on the left.')); return; }
          const isDone = doneSet.has(activeStep.id);
          const doneBtn = HX.h('button.btn.sm' + (isDone ? '.primary' : ''), {
            type: 'button',
            onclick: async () => {
              const next = !doneSet.has(activeStep.id);
              try {
                const res = await postJson('/api/teach/mark', { daw: (data && data.daw) || 'hypnomix', step: activeStep.id, done: next, level: (data && data.level) || '' });
                if (res && Array.isArray(res.done)) { doneSet.clear(); res.done.forEach((id) => doneSet.add(id)); }
                else if (next) doneSet.add(activeStep.id); else doneSet.delete(activeStep.id);
                drawList();
                drawStep();
              } catch (err) {
                if (HX.toast) HX.toast('Could not save progress: ' + err.message, 2000);
              }
            },
          }, isDone ? '✓ Completed' : 'Mark Lesson Complete');

          const parts = [
            HX.h('div.hx-ov-card-h', null,
              HX.h('span.hx-ov-tag', null, (activeCh && activeCh.title) || 'Lesson'),
              doneBtn),
            HX.h('h2.hx-ov-h2', null, activeStep.title || activeStep.id),
          ];
          const sayList = Array.isArray(activeStep.say) ? activeStep.say : (activeStep.say ? [activeStep.say] : []);
          if (sayList.length) {
            parts.push(HX.h('div.hx-ov-prose', null, ...sayList.map((para) => HX.h('p', null, String(para).replace(/\*\*/g, '')))));
          }
          if (activeStep.how) {
            const howText = typeof activeStep.how === 'string' ? activeStep.how : (Array.isArray(activeStep.how) ? activeStep.how.join('\n') : JSON.stringify(activeStep.how));
            parts.push(HX.h('div.hx-ov-card', null,
              HX.h('span.hx-ov-tag', null, 'In HypnoDAW'),
              HX.h('p', null, howText)));
          }
          if (Array.isArray(activeStep.mistakes) && activeStep.mistakes.length) {
            parts.push(HX.h('div.hx-ov-card', null,
              HX.h('span.hx-ov-tag', null, 'Common Mistakes'),
              HX.h('ul.hx-ov-ul', null, ...activeStep.mistakes.map((m) => HX.h('li', null, Array.isArray(m) ? m.join(' — ') : (typeof m === 'string' ? m : (m.title || m.text || '')))))));
          }
          if (Array.isArray(activeStep.terms) && activeStep.terms.length) {
            parts.push(HX.h('div.hx-ov-card', null,
              HX.h('span.hx-ov-tag', null, 'Key Terms'),
              HX.h('ul.hx-ov-ul', null, ...activeStep.terms.map((tm) => HX.h('li', null, Array.isArray(tm) ? (tm[0] + ': ' + tm[1]) : (typeof tm === 'string' ? tm : ((tm.term || tm.name || '') + ': ' + (tm.mean || tm.def || tm.text || ''))))))));
          }
          readEl.replaceChildren(...parts);
        }

        function drawList() {
          listEl.replaceChildren();
          chapters.forEach((ch, ci) => {
            listEl.append(HX.h('div.hx-wiki-grp-h', null, (ci + 1) + '. ' + (ch.title || ch.id)));
            (ch.steps || []).forEach((st) => {
              const isDone = doneSet.has(st.id);
              listEl.append(HX.h('button.hx-wiki-link' + (st === activeStep ? '.on' : ''), {
                type: 'button',
                onclick: () => { activeCh = ch; activeStep = st; drawList(); drawStep(); readEl.scrollTop = 0; },
              }, HX.h('span', null, (isDone ? '✓ ' : '') + (st.title || st.id))));
            });
          });
        }
        drawList();
        drawStep();
        pane.replaceChildren(
          HX.h('div.hx-ov-toolbar', null, levelPills, HX.h('span.hx-ov-meta', null, doneSet.size + ' completed · ' + chapters.length + ' chapters')),
          HX.h('div.hx-ov-split', null, listEl, readEl));
      }

      function renderLiveTab(pane) {
        const tracks = (HX.allTracks ? HX.allTracks() : (S.session ? S.session.tracks : [])) || [];
        const head = HX.h('div.hx-ov-toolbar', null,
          HX.h('button.btn.sm.primary', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.setView) HX.setView('mixer'); } }, 'Open Full Mixer'),
          HX.h('button.btn.sm', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.setView) HX.setView('record'); } }, 'Open Record Bridge'),
          HX.h('span.hx-ov-meta', null, tracks.length + ' active studio tracks'));
        const list = HX.h('div.hx-ov-list');
        tracks.forEach((t) => {
          const pk = t.meter ? Math.max(t.meter.l, t.meter.r) : -100;
          const pct = HX.meterPos ? Math.round(HX.meterPos(pk) * 100) : 0;
          list.append(HX.h('div.hx-ov-row', null,
            HX.h('div.hx-ov-row-info', null,
              HX.h('b', null, t.name || t.id),
              HX.h('small', null, (t.kind || 'audio') + ' · ' + (t.devices ? t.devices.length : 0) + ' devices · Fader ' + (t.faderDb != null ? t.faderDb.toFixed(1) : '0.0') + ' dB')),
            HX.h('div.hx-ov-meter-wrap', null,
              HX.h('div.hx-ov-mbar', null, HX.h('i', { style: { width: pct + '%' } })),
              HX.h('span.mono', null, pk <= -70 ? '–∞' : pk.toFixed(1) + ' dB'))));
        });
        pane.replaceChildren(head, list);
      }

      function renderToolsTab(pane, data) {
        const cmds = (data && data.commands) || [];
        let query = '';
        const searchIn = HX.h('input.hx-ov-search', {
          type: 'search', placeholder: 'Filter ' + cmds.length + ' HypnoMix tools & commands…', 'aria-label': 'Filter tools',
          oninput: (e) => { query = e.target.value.trim().toLowerCase(); draw(); },
        });
        const grid = HX.h('div.hx-ov-grid');
        function draw() {
          grid.replaceChildren();
          const filtered = cmds.filter((c) => !query || (String(c.name || '') + ' ' + String(c.about || '') + ' ' + String(c.group || '')).toLowerCase().includes(query));
          filtered.slice(0, 60).forEach((c) => {
            grid.append(HX.h('div.hx-ov-card', null,
              HX.h('span.hx-ov-badge', null, c.group || 'Tool'),
              HX.h('b.mono', null, c.name || ''),
              HX.h('p', null, c.about || '')));
          });
        }
        draw();
        pane.replaceChildren(HX.h('div.hx-ov-toolbar', null, searchIn, HX.h('span.hx-ov-meta', null, cmds.length + ' tools')), grid);
      }

      function ensureStoreEnhancementStyles() {
        if (typeof document === 'undefined' || !document.createElement) return;
        if (document.getElementById && document.getElementById('hxStoreEnhancements')) return;
        const target = document.head || document.body;
        if (!target || !target.appendChild) return;
        const st = document.createElement('style');
        st.id = 'hxStoreEnhancements';
        st.textContent = [
          '.hx-store-sel{height:calc(26px * var(--ui-scale, 1.45));padding:0 10px;border-radius:7px;border:1px solid var(--line2);background:var(--bg0);color:var(--tx0);font-size:max(11px, calc(10.5px * var(--ui-scale, 1.45)));cursor:pointer}',
          '.hx-store-sel:focus{outline:none;border-color:var(--acc)}',
          '.hx-ov-pill.hx-store-pill{text-transform:none;font-size:max(11px, calc(10.5px * var(--ui-scale, 1.45)))}',
          '.hx-store-type-hdr{grid-column:1 / -1;display:flex;align-items:center;justify-content:space-between;padding:8px 2px 4px;margin-top:4px;border-bottom:1px solid var(--line2);font-size:max(11.5px, calc(11px * var(--ui-scale, 1.45)));font-weight:700;color:var(--tx0)}',
          '.hx-store-type-hdr small{font-weight:500;color:var(--tx2);font-size:max(11px, calc(10.5px * var(--ui-scale, 1.45)))}',
          '.hx-store-rating-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}',
          '.hx-store-stars{display:inline-flex;align-items:center;gap:1px}',
          '.hx-store-star{appearance:none;border:0;background:transparent;padding:1px 2px;font-size:max(13px, calc(11.5px * var(--ui-scale, 1.45)));line-height:1;cursor:pointer;color:rgba(150,140,127,.38);border-radius:4px;transition:transform .1s,color .12s}',
          '.hx-store-star.on{color:#f2b84b}',
          '.hx-store-star:hover{transform:scale(1.18);color:#f2b84b;background:transparent}',
          '.hx-store-yours{font-size:max(11px, calc(10px * var(--ui-scale, 1.45)));color:var(--tx2)}',
          '.hx-store-pick{font-size:11px;font-weight:600;padding:2px 7px;border-radius:999px;border:1px solid rgba(242,184,75,.55);color:#f2b84b;background:rgba(242,184,75,.11)}',
          '.hx-store-urate{appearance:none;font-size:11px;font-weight:650;padding:2px 7px;border-radius:999px;border:1px solid var(--acc);background:var(--acc-bg,rgba(224,137,93,.15));color:var(--acc);cursor:pointer}',
          '.hx-store-more{font-size:max(11px, calc(10.5px * var(--ui-scale, 1.45)));color:var(--tx1)}',
          '.hx-store-more summary{cursor:pointer;color:var(--tx2);font-weight:600}',
          '.hx-store-more p{margin:4px 0 0}',
          '.hx-store-more a{color:var(--hx-acc-tx, var(--acc))}',
          '.hx-store-job{display:grid;gap:6px;padding:8px 10px;border-radius:8px;border:1px solid var(--line2);background:var(--bg0);color:var(--tx0);font-size:max(11.5px, calc(10.5px * var(--ui-scale, 1.45)));line-height:1.45;overflow-wrap:anywhere}',
          '.hx-store-job.err,.hx-store-job.ask{border-color:var(--acc)}',
          '.hx-store-job-acts{display:flex;gap:6px;flex-wrap:wrap}',
          '.hx-store-prog{height:5px;border-radius:3px;background:var(--line2);overflow:hidden}',
          '.hx-store-prog i{display:block;height:100%;background:var(--acc)}',
          '.hx-store-ptype{font-size:11px;font-weight:650;padding:2px 8px;border-radius:999px;border:1px solid var(--acc);border:1px solid color-mix(in srgb,var(--acc) 50%,var(--line2));background:var(--bg1);color:var(--tx0)}',
        ].join('\n');
        target.appendChild(st);
      }

      function renderStoreTab(pane, data) {
        ensureStoreEnhancementStyles();
        const items = (data && data.items) || [];
        const status = (data && data.status) || {};
        const TYPE_ORDER = [
          'Reverb & Space', 'Delay & Echo', 'Distortion & Saturation', 'Compressor & Dynamics',
          'EQ & Filter', 'Modulation & Stereo', 'Limiter & Mastering', 'Multi-FX & Modular',
          'Synth', 'Instrument & Sampler', 'Drum Machine & Kits', 'Vocal & Pitch',
          'Analyzer & Utility', 'Sample Pack & Loops',
        ];
        const SORT_MODES = [
          ['best', 'Our picks first'],
          ['stars', 'Your stars'],
          ['name', 'Name (A → Z)'],
          ['type', 'Type (A → Z)'],
          ['format', 'Format (LV2 / VST3 / AU / CLAP)'],
          ['installed', 'Installed first'],
        ];
        const FMT_ORDER = ['LV2', 'VST3', 'AU', 'CLAP', 'VST', 'AAX', 'SFZ', 'SF2', 'WAV', 'FLAC'];

        const getPType = (it) => it.plugin_type || 'Analyzer & Utility';
        const getOrder = (it) => (typeof it.order === 'number' ? it.order : 50);
        const getMine = (it) => (typeof it.user_rating === 'number' ? it.user_rating : 0);
        const byPick = (a, b, nmA, nmB) => ((b.pick ? 1 : 0) - (a.pick ? 1 : 0)) || (getOrder(b) - getOrder(a)) || nmA.localeCompare(nmB);
        const getFmtRank = (it) => {
          const fmts = Array.isArray(it.formats) ? it.formats : [];
          let best = 999;
          fmts.forEach((f) => {
            const idx = FMT_ORDER.indexOf(f);
            if (idx >= 0 && idx < best) best = idx;
          });
          return best;
        };
        const SI = HX.storeInstall;
        if (SI) SI.adopt(data);
        const statusOf = (it) => (SI && SI.status(it.id)) || status[it.id] || {};
        const isInstalled = (it) => !!(statusOf(it).installed || it.installed);

        const typeCounts = Object.create(null);
        items.forEach((it) => {
          const pt = getPType(it);
          typeCounts[pt] = (typeCounts[pt] || 0) + 1;
        });
        const extraTypes = ((data && data.plugin_types) || []).filter((t) => TYPE_ORDER.indexOf(t) < 0);
        const availableTypes = TYPE_ORDER.concat(extraTypes).filter((t) => typeCounts[t]);

        let query = '', typeFilter = 'all', sortBy = 'best';

        const searchIn = HX.h('input.hx-ov-search', {
          type: 'search', placeholder: 'Search ' + items.length + ' free & open-source plug-ins, instruments & packs…', 'aria-label': 'Search Store',
          oninput: (e) => { query = e.target.value.trim().toLowerCase(); draw(); },
        });
        const typeSel = HX.h('select.hx-ov-sel.hx-store-sel', {
          'aria-label': 'Filter by plugin type',
          onchange: (e) => { typeFilter = e.target.value; draw(); },
        },
          HX.h('option', { value: 'all' }, 'All Types (' + items.length + ')'),
          ...availableTypes.map((pt) => HX.h('option', { value: pt }, pt + ' (' + (typeCounts[pt] || 0) + ')')));

        const sortSel = HX.h('select.hx-ov-sel.hx-store-sel', {
          'aria-label': 'Sort store plugins',
          onchange: (e) => { sortBy = e.target.value; draw(); },
        }, ...SORT_MODES.map(([val, lbl]) => HX.h('option', { value: val }, lbl)));

        const countMeta = HX.h('span.hx-ov-meta', null, items.length + ' of ' + items.length);
        const pills = HX.h('div.hx-ov-pills');
        const grid = HX.h('div.hx-ov-grid');
        const fpSec = HX.storeFirstParty ? HX.storeFirstParty.build(data) : null;   // "Made by HypnoMix" (js/store_first_party.js)

        const hayOf = new Map();
        function found(it, words) {               // does it pass the search? (the type is left out: the type buttons count with it)
          if (!words.length) return true;
          let hay = hayOf.get(it);
          if (hay == null) hayOf.set(it, hay = (String(it.name || '') + ' ' + getPType(it) + ' ' + String(it.kind || '') + ' ' + String(it.about || it.what || it.summary || '') + ' ' + String(it.vendor || it.creator || '') + ' ' + (Array.isArray(it.formats) ? it.formats.join(' ') : '') + ' ' + (Array.isArray(it.tags) ? it.tags.join(' ') : '')).toLowerCase());
          return words.every((w) => hay.includes(w));
        }
        /* each count says how many that type would show with the search as it is, as in the Store tab */
        function drawPills(words) {
          const counts = Object.create(null);
          let all = 0;
          items.forEach((it) => { if (found(it, words)) { const pt = getPType(it); counts[pt] = (counts[pt] || 0) + 1; all++; } });
          Array.from(typeSel.options).forEach((o) => { o.textContent = (o.value === 'all' ? 'All Types (' + all : o.value + ' (' + (counts[o.value] || 0)) + ')'; });
          pills.replaceChildren();
          pills.append(HX.h('button.hx-ov-pill.hx-store-pill' + (typeFilter === 'all' ? '.on' : ''), {
            type: 'button',
            onclick: () => { typeFilter = 'all'; typeSel.value = 'all'; draw(); },
          }, 'All Types (' + all + ')'));
          availableTypes.filter((pt) => counts[pt] || pt === typeFilter).forEach((pt) => {
            pills.append(HX.h('button.hx-ov-pill.hx-store-pill' + (pt === typeFilter ? '.on' : ''), {
              type: 'button',
              onclick: () => { typeFilter = pt; typeSel.value = pt; draw(); },
            }, pt + ' (' + (counts[pt] || 0) + ')'));
          });
        }

        async function submitRating(it, stars) {
          try {
            const res = await postJson('/api/store/rate', { id: it.id, stars });
            if (res && typeof res === 'object') Object.assign(it, res);
            if (HX.toast) HX.toast(stars ? ('Your stars for ' + it.name + ': ' + stars) : ('Cleared your stars for ' + it.name), 1800);
            draw();
          } catch (err) {
            if (HX.toast) HX.toast('Your stars were not saved: ' + err.message, 2400);
          }
        }

        function sortList(list) {
          const arr = list.slice();
          arr.sort((a, b) => {
            const nmA = String(a.name || a.id || ''), nmB = String(b.name || b.id || '');
            if (sortBy === 'stars') return (getMine(b) - getMine(a)) || byPick(a, b, nmA, nmB);
            if (sortBy === 'type') return getPType(a).localeCompare(getPType(b)) || byPick(a, b, nmA, nmB);
            if (sortBy === 'format') return (getFmtRank(a) - getFmtRank(b)) || ((b.formats || []).length - (a.formats || []).length) || byPick(a, b, nmA, nmB);
            if (sortBy === 'name') return nmA.localeCompare(nmB, undefined, { sensitivity: 'base' });
            if (sortBy === 'installed') return ((isInstalled(b) ? 1 : 0) - (isInstalled(a) ? 1 : 0)) || byPick(a, b, nmA, nmB);
            return (inName(nmB) - inName(nmA)) || byPick(a, b, nmA, nmB);
          });
          return arr;
        }

        /* 1 when every searched word begins a word of the name: "nam" is in "dynamics" too, but NAM is what was meant */
        function inName(name) {
          const parts = name.toLowerCase().split(/[^\p{L}\p{N}]+/u);
          const words = query.split(/\s+/).filter(Boolean);
          return words.length && words.every((w) => parts.some((x) => x.startsWith(w))) ? 1 : 0;
        }

        function buildRatingRow(it) {
          const mine = getMine(it);
          const nm = it.name || it.id;
          const starBtns = [];
          for (let n = 1; n <= 5; n++) {
            const again = mine === n;
            starBtns.push(HX.h('button.hx-store-star' + (n <= mine ? '.on' : ''), {
              type: 'button',
              'aria-pressed': n <= mine ? 'true' : 'false',
              title: again ? 'Clear your stars' : 'Give ' + nm + ' ' + n + (n === 1 ? ' star' : ' stars'),
              'aria-label': again ? 'Clear your stars for ' + nm : 'Give ' + n + (n === 1 ? ' star' : ' stars') + ' to ' + nm,
              onclick: () => submitRating(it, again ? 0 : n),
            }, n <= mine ? '★' : '☆'));
          }
          const clearBtn = mine
            ? HX.h('button.hx-store-urate', {
              type: 'button',
              title: 'Clear your stars',
              'aria-label': 'Clear your stars for ' + nm,
              onclick: () => submitRating(it, 0),
            }, '×')
            : null;
          return HX.h('div.hx-store-rating-row', null,
            HX.h('span.hx-store-stars', { role: 'group', 'aria-label': 'Your stars for ' + nm }, ...starBtns),
            clearBtn,
            HX.h('span.hx-store-yours', null, 'Your stars'),
            it.pick ? HX.h('span.hx-store-pick', { title: 'Recommended by the makers of HypnoMix' }, 'Our pick') : null);
        }

        function buildCard(it) {
          const installed = isInstalled(it);
          let actBtn;
          if (!installed && (it.method === 'page' || it.here === false) && it.homepage) {
            actBtn = HX.h('a.btn.sm.primary', {
              href: it.homepage, target: '_blank', rel: 'noopener',
            }, 'Get Free ↗');
          } else {
            // an installer package is only kept for the person to run: the plug-in is there once they did
            const kept = installed && statusOf(it).method === 'pkg' && !statusOf(it).installer_missing;
            const again = installed && statusOf(it).method === 'pkg' && !kept;
            actBtn = HX.h('button.btn.sm' + (installed && !again ? '' : '.primary'), {
              type: 'button',
              disabled: !!(SI && (SI.read(it.id) || {}).kind === 'busy'),
              onclick: async () => {
                if (kept) {
                  try {
                    const r = await postJson('/api/store/open-installer', { id: it.id });
                    if (!(r && r.opened) && HX.toast) HX.toast('The installer could not be opened here. It is kept in ' + statusOf(it).installer, 5200);
                  } catch (err) {
                    if (HX.toast) HX.toast('Store: ' + err.message, 4200);
                  }
                  return;
                }
                if (installed && !again) {
                  HX.closeAppOverlay();
                  if (HX.toast) HX.toast(it.name + ' is installed — find it in the Studio Browser', 2200);
                  return;
                }
                actBtn.disabled = true;
                actBtn.textContent = 'Installing…';
                try {
                  await SI.start(it);
                } catch (err) {
                  actBtn.disabled = false;
                  actBtn.textContent = 'Install Free';
                  if (HX.toast) HX.toast('Store install: ' + err.message, 4200);
                }
              },
            }, kept ? 'Show installer' : again ? 'Get the installer again' : installed ? 'Installed ✓' : 'Install Free');
          }
          const fmts = Array.isArray(it.formats) && it.formats.length ? it.formats.join('/') : '';
          const metaLine = [it.vendor || it.creator, fmts, it.size, it.licence || it.license].filter(Boolean).join(' · ');
          const mpeBadge = it.mpe_level === 'partial'
            ? HX.h('span.hx-ov-active-dot.hx-ov-mpe-partial', { title: it.mpe_note || 'Partial MPE support' }, 'MPE (partial)')
            : it.mpe_level === 'tool'
              ? HX.h('span.hx-ov-active-dot', { title: it.mpe_note || 'MPE tool' }, 'MPE tool')
              : (it.mpe ? HX.h('span.hx-ov-active-dot', { title: it.mpe_note || 'MPE supported' }, 'MPE') : null);
          const card = HX.h('div.hx-ov-card', { 'data-store-id': it.id },
            HX.h('div.hx-ov-card-h', null,
              HX.h('b', null, it.name || it.id),
              HX.h('div.hx-ov-badges', null,
                mpeBadge,
                HX.h('span.hx-store-ptype', null, getPType(it)))),
            buildRatingRow(it),
            HX.h('p', null, it.about || it.what || it.summary || it.description || 'Free & open-source studio tool.'),
            buildDetails(it),
            SI ? SI.view(it) : null,
            HX.h('div.hx-ov-card-acts', null,
              HX.h('small', null, metaLine),
              actBtn));
          cards.set(it.id, { it, card });
          return card;
        }

        /* what to know before installing: the maker's note, where the file comes from and how it is checked */
        const opened = new Set();
        function buildDetails(it) {
          const src = it.source || {};
          const from = src.type === 'github' ? 'https://github.com/' + src.repo + '/releases' : it.homepage;
          const host = src.type === 'url' ? (/^https:\/\/([^/]+)/i.exec(String(src.url || '')) || [])[1] : '';
          const check = {
            pinned: 'The download is checked against a fingerprint kept in the Store.',
            github: 'The download is checked against the fingerprint GitHub publishes for it. If there is none, you are asked first.',
            none: 'The maker publishes no fingerprint, so the download cannot be checked. You are asked first.',
          }[it.verification];
          const lines = [
            it.note ? HX.h('p', null, it.note) : null,
            it.here === false ? HX.h('p', null, 'The Store’s own download is for Macs. The maker’s page shows whether there is one for this computer.') : it.method === 'pkg' ? HX.h('p', null, 'It comes as an installer from its maker: the Store downloads it, and you read it and run it yourself.') : null,
            check && it.method !== 'page' && it.here !== false ? HX.h('p', null, check) : null,
            /^https:\/\//i.test(String(from || '')) ? HX.h('p', null, src.type === 'github' ? 'Source: ' : 'Maker: ', HX.h('a', { href: from, target: '_blank', rel: 'noopener' }, String(from).replace(/^https:\/\//i, '').replace(/\/$/, '')), host ? '. The file comes from ' + host + '.' : null) : null,
          ].filter(Boolean);
          if (!lines.length) return null;
          return HX.h('details.hx-store-more', {
            open: opened.has(it.id),
            ontoggle: (e) => { if (e.target.open) opened.add(it.id); else opened.delete(it.id); },
          }, HX.h('summary', null, it.note ? 'Good to know before you install' : 'Where it comes from'), ...lines);
        }

        const cards = new Map();
        if (SI) {
          SI.watch((id) => {
            if (!grid.isConnected) return false;
            const c = cards.get(id);
            if (c && c.card.isConnected) c.card.replaceWith(buildCard(c.it));
            return true;
          });
        }

        function draw() {
          grid.replaceChildren();
          cards.clear();
          const words = query ? query.split(/\s+/).filter(Boolean) : [];
          drawPills(words);
          const filtered = items.filter((it) => {
            const ptype = getPType(it);
            if (typeFilter !== 'all' && ptype !== typeFilter) return false;
            return found(it, words);
          });
          const sorted = sortList(filtered);
          const fpShown = fpSec ? fpSec.filter(words, typeFilter) : 0;
          countMeta.textContent = sorted.length + ' of ' + items.length;
          if (!sorted.length) {
            if (!fpShown) grid.append(HX.h('div.hx-ov-card', null, HX.h('p', null, 'No matching plug-ins or packs found.')));
            return;
          }
          if (sortBy === 'type' && typeFilter === 'all') {
            const grpCounts = Object.create(null);
            sorted.forEach((it) => { const pt = getPType(it); grpCounts[pt] = (grpCounts[pt] || 0) + 1; });
            let lastPt = null;
            sorted.forEach((it) => {
              const pt = getPType(it);
              if (pt !== lastPt) {
                lastPt = pt;
                grid.append(HX.h('div.hx-store-type-hdr', null,
                  HX.h('span', null, pt),
                  HX.h('small', null, grpCounts[pt] + (grpCounts[pt] === 1 ? ' item' : ' items'))));
              }
              grid.append(buildCard(it));
            });
          } else {
            sorted.forEach((it) => grid.append(buildCard(it)));
          }
        }
        draw();
        pane.replaceChildren(HX.h('div.hx-ov-toolbar', null, searchIn, typeSel, sortSel, countMeta), ...(fpSec ? [fpSec.el] : []), pills, grid);
      }

      function renderSetupTab(pane, data) {
        const st = Object.assign({ daw: 'hypnomix', mode: 'app', teach_level: '' }, data || {});
        const eng = st.engine || {};
        const cli = st.cli || {};
        const daws = Array.isArray(st.daws) ? st.daws : [];
        const modes = Array.isArray(st.modes) ? st.modes : [];
        const providers = st.providers || {};
        const providerKeys = Object.keys(providers);
        let selProv = (st.settings && st.settings.provider) || providerKeys[0] || 'gemini';
        const statusMsg = HX.h('div.hx-ov-meta');

        /* 1. DAW Selector Cards (4 across) */
        const dawGrid = HX.h('div.hx-ov-grid.hx-ov-grid-4');
        function drawDaws() {
          dawGrid.replaceChildren();
          daws.forEach((dItem) => {
            const active = st.daw === dItem.id;
            dawGrid.append(HX.h('button.hx-ov-pick' + (active ? '.on' : ''), {
              type: 'button',
              onclick: async () => {
                st.daw = dItem.id;
                drawDaws();
                try {
                  await postJson('/api/setup/daw', { daw: st.daw, teach_level: st.teach_level || '' });
                  cache.setup = st;
                  if (HX.toast) HX.toast('Saved DAW: ' + dItem.title, 1800);
                } catch (err) {
                  if (HX.toast) HX.toast('Setup save failed: ' + err.message, 2400);
                }
              },
            },
              HX.h('div.hx-ov-pick-head', null,
                HX.h('b', null, dItem.title || dItem.id),
                active ? HX.h('span.hx-ov-active-dot', null, '✓ Active') : null),
              HX.h('p', null, dItem.note || '')));
          });
        }
        drawDaws();

        /* 2. AI Workflow Mode Cards (5 in a row on wide screens) */
        const modeGrid = HX.h('div.hx-ov-grid.hx-ov-grid-5');
        function drawModes() {
          modeGrid.replaceChildren();
          modes.forEach((mItem) => {
            const active = st.mode === mItem.id;
            modeGrid.append(HX.h('button.hx-ov-pick' + (active ? '.on' : ''), {
              type: 'button',
              onclick: async () => {
                st.mode = mItem.id;
                drawModes();
                try {
                  await postJson('/api/setup/finish', { done: true, mode: st.mode, daw: st.daw, teach_level: st.teach_level || '' });
                  cache.setup = st;
                  if (HX.toast) HX.toast('Workflow mode saved: ' + mItem.title, 1800);
                } catch (err) {
                  if (HX.toast) HX.toast('Mode save failed: ' + err.message, 2400);
                }
              },
            },
              HX.h('div.hx-ov-pick-head', null,
                HX.h('b', null, mItem.title || mItem.id),
                active ? HX.h('span.hx-ov-active-dot', null, '✓ Active') : null),
              mItem.tag ? HX.h('span.hx-ov-tag', null, mItem.tag) : null,
              HX.h('p', null, mItem.what || '')));
          });
        }
        drawModes();

        /* 3. Multi-Provider API Keys (2x2 grid for all providers used for Scanning, Audio Listening & AI Chat) */
        const provList = (st.settings && Array.isArray(st.settings.providers)) ? st.settings.providers : [];
        const listenOpts = (st.settings && st.settings.listen && Array.isArray(st.settings.listen.options)) ? st.settings.listen.options : [];
        const keyRows = HX.h('div.hx-ov-grid.hx-ov-grid-2');
        (providerKeys.length ? providerKeys : ['gemini', 'anthropic', 'openrouter', 'openai']).forEach((pk) => {
          const info = providers[pk] || {};
          const label = info.label || pk;
          const capText = info.listen ? 'Audio Listening + Mix Scanning + AI Chat' : 'Mix Scanning + AI Chat';
          const pEntry = provList.find((x) => x && x.id === pk);
          const lEntry = listenOpts.find((x) => x && x.id === pk);
          const hint = (pEntry && pEntry.key_hint) || (lEntry && lEntry.key_hint) || '';
          const isSaved = !!(hint || (lEntry && lEntry.has_key));
          const rowStatus = HX.h('span.hx-ov-meta', { style: { marginLeft: '0' } }, isSaved ? ('✓ Key saved' + (hint ? ' (' + hint + ')' : '')) : '');
          const kIn = HX.h('input.hx-ov-in', {
            type: 'password',
            placeholder: isSaved ? 'Key saved · paste new key to replace…' : ('Paste ' + label + ' API key…'),
            'aria-label': label + ' API key',
            style: { flex: '1 1 240px', minWidth: '180px' },
          });
          const badgesWrap = HX.h('div.hx-ov-badges', null,
            isSaved ? HX.h('span.hx-ov-active-dot', null, '✓ Connected') : null,
            info.url ? HX.h('a.btn.sm.ghost', { href: info.url, target: '_blank', rel: 'noopener' }, 'Get key ↗') : null);
          const kBtn = HX.h('button.btn.sm.primary', {
            type: 'button',
            onclick: async () => {
              const key = (kIn.value || '').trim();
              if (!key) { rowStatus.textContent = 'Paste a key first.'; return; }
              kBtn.disabled = true; kBtn.textContent = 'Testing…';
              try {
                const r = await postJson('/api/setup/connect', { provider: pk, key });
                const ok = !!(r && r.ok);
                if (r && r.settings && cache.setup) cache.setup.settings = r.settings;
                const detail = (r && r.model) ? ('✓ Connected · ' + r.model + (r.count ? ' (' + r.count + ' models)' : '')) : (ok ? '✓ Saved & verified' : 'Could not verify key');
                rowStatus.textContent = (r && (r.message || r.note)) || detail;
                if (ok) {
                  kIn.value = '';
                  kIn.placeholder = 'Key saved · paste new key to replace…';
                  if (!badgesWrap.querySelector('.hx-ov-active-dot')) {
                    badgesWrap.prepend(HX.h('span.hx-ov-active-dot', null, '✓ Connected'));
                  }
                }
              } catch (err) {
                rowStatus.textContent = 'Error: ' + err.message;
              } finally {
                kBtn.disabled = false; kBtn.textContent = 'Save & Test';
              }
            },
          }, 'Save & Test');
          keyRows.append(HX.h('div.hx-ov-key-row', null,
            HX.h('div.hx-ov-key-head', null,
              HX.h('div.hx-ov-key-id', null,
                HX.h('b', null, label),
                HX.h('span.hx-ov-tag', null, capText)),
              badgesWrap),
            HX.h('div.hx-ov-toolbar', null, kIn, kBtn),
            rowStatus));
        });

        const aiCard = HX.h('div.hx-ov-card', null,
          HX.h('div.hx-ov-card-h', null,
            HX.h('b', null, 'API Keys (Mix Listening, Scanning & AI Chat)'),
            HX.h('span.hx-ov-badge', null, 'Add all providers you use')),
          HX.h('p', null, 'Add keys for every AI provider you use — Gemini & OpenRouter power audio Mix Listening in Review mode, and any saved provider powers Studio AI Chat.'),
          keyRows);

        /* 4. Studio Engine, Audio/MIDI & CLI Tools */
        const cliBtn = HX.h('button.btn.sm', {
          type: 'button',
          onclick: async () => {
            cliBtn.disabled = true;
            try {
              const r = await postJson('/api/setup/cli', {});
              if (HX.toast) HX.toast((r && r.note) || 'CLI command verified ✓', 2200);
            } catch (err) {
              if (HX.toast) HX.toast('CLI setup: ' + err.message, 2400);
            } finally { cliBtn.disabled = false; }
          },
        }, cli.shim_exists ? 'CLI Ready ✓' : 'Install CLI Command');

        const sysGrid = HX.h('div.hx-ov-grid', null,
          HX.h('div.hx-ov-card', null,
            HX.h('div.hx-ov-card-h', null,
              HX.h('b', null, 'HypnoDAW Engine'),
              HX.h('span.hx-ov-badge', null, eng.installed ? ('v' + eng.installed) : eng.bundled ? 'Ready' : HX.mcp && HX.mcp.connected ? 'Running' : 'Not added')),
            HX.h('p', null, (eng.message || 'Built-in multi-track audio engine.') + ' App v' + (window.HX_VERSION || '1.0.0') + ' · ' + (st.platform || 'macOS') + '.'),
            HX.h('div.hx-ov-card-acts', null,
              HX.h('button.btn.sm.primary', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.settings) HX.settings.open('audio'); } }, '⚙ Audio & Buffer Settings'),
              HX.h('button.btn.sm', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.settings) HX.settings.open('plugins'); } }, 'Plug-In Scanner'),
              HX.h('button.btn.sm', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (typeof window.openSetup === 'function') window.openSetup(); } }, 'Guided Setup Wizard…'))),
          HX.h('div.hx-ov-card', null,
            HX.h('div.hx-ov-card-h', null,
              HX.h('b', null, 'Command-Line & Agent Skills'),
              HX.h('span.hx-ov-badge', null, cli.on_path ? 'On PATH' : 'Local')),
            HX.h('p', null, (cli.command || 'hypnomix') + (Array.isArray(cli.skills) ? (' · ' + cli.skills.length + ' agent skills installed') : '')),
            HX.h('div.hx-ov-card-acts', null,
              cliBtn,
              HX.h('button.btn.sm', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.settings) HX.settings.open('midi'); } }, 'MIDI & Control Surfaces'))));

        pane.replaceChildren(
          HX.h('div.hx-ov-sec-h', null, '1 · Choose Your DAW'),
          dawGrid,
          HX.h('div.hx-ov-sec-h', null, '2 · Choose How You Work With AI'),
          modeGrid,
          aiCard,
          HX.h('div.hx-ov-sec-h', null, '3 · Studio Engine, Audio & CLI'),
          sysGrid);
      }

      async function loadTabContent(hash) {
        if (!appPane) return;
        appPane.replaceChildren(HX.h('div.hx-ov-loading', null, 'Loading ' + hash + '…'));
        try {
          if (hash === 'live') { renderLiveTab(appPane); return; }
          const epMap = {
            home: '/api/state',
            prefs: '/api/prefs',
            chat: '/api/chat/state',
            wiki: '/api/wiki',
            teach: '/api/teach/state',
            tools: '/api/commands',
            store: '/api/store/state',
            setup: '/api/setup/state',
          };
          const ep = epMap[hash];
          const data = cache[hash] || (ep ? await fetchJson(ep) : null);
          if (data && hash !== 'chat' && hash !== 'home') cache[hash] = data;
          if (activeHash !== hash) return;
          switch (hash) {
            case 'home': renderSongsTab(appPane, data); break;
            case 'prefs': renderPrefsTab(appPane, data); break;
            case 'chat': renderAssistantTab(appPane, data); break;
            case 'wiki': renderWikiTab(appPane, data); break;
            case 'teach': renderTeacherTab(appPane, data); break;
            case 'tools': renderToolsTab(appPane, data); break;
            case 'store': renderStoreTab(appPane, data); break;
            case 'setup': renderSetupTab(appPane, data); break;
            default: renderSongsTab(appPane, data);
          }
        } catch (err) {
          if (activeHash !== hash) return;
          appPane.replaceChildren(HX.h('div.hx-ov-card', null,
            HX.h('b', null, 'Could not load ' + hash),
            HX.h('p', null, String((err && err.message) || err)),
            HX.h('a.btn.sm.primary', { href: '/#' + hash, target: '_blank', rel: 'noopener' }, 'Open Full Page ↗')));
        }
      }

      function setActiveTab(hash) {
        const tab = APP_TABS.find((t) => t.hash === hash) || APP_TABS[0];
        activeHash = tab.hash;
        if (appTitleEl) appTitleEl.textContent = tab.label;
        if (appSubEl) appSubEl.textContent = tab.sub;
        if (appFullLink) appFullLink.href = '/#' + tab.hash;
        navBtns.forEach((btn, hKey) => {
          const on = hKey === tab.hash;
          btn.classList.toggle('on', on);
          btn.setAttribute('aria-current', on ? 'page' : 'false');
        });
        HX.$$('#appNav a[href^="/#"]').forEach((a) => {
          const hKey = (a.getAttribute('href') || '').replace(/^\/#/, '');
          a.classList.toggle('ov-on', hKey === tab.hash);
        });
        loadTabContent(tab.hash);
      }

      function ensureAppOverlay() {
        if (appOv) return appOv;
        appTitleEl = HX.h('b', null, 'HypnoDAW');
        appSubEl = HX.h('small', null, 'Studio');
        appFullLink = HX.h('a.btn.sm.ghost', {
          href: '/#home', target: '_blank', rel: 'noopener',
          title: 'Open this screen in a separate browser tab',
        }, '↗ Full tab');
        const closeBtn = HX.h('button.btn.sm', {
          type: 'button', 'aria-label': 'Close overlay',
          onclick: () => HX.closeAppOverlay(),
        }, 'Close ×');

        const sidebar = HX.h('nav.hx-app-nav', { 'aria-label': 'Sections of the app' });
        APP_TABS.forEach((tab) => {
          const btn = HX.h('button.hx-app-tab', {
            type: 'button',
            onclick: () => setActiveTab(tab.hash),
          }, tab.label);
          navBtns.set(tab.hash, btn);
          sidebar.append(btn);
        });

        appPane = HX.h('div.hx-app-pane.hx-ov-scroll');
        const modal = HX.h('div.hx-app-modal', null,
          HX.h('div.hx-app-head', null,
            HX.h('div.hx-app-title', null, appTitleEl, appSubEl),
            HX.h('div.hx-app-acts', null, appFullLink, closeBtn)),
          HX.h('div.hx-app-body', null, sidebar, appPane));

        appOv = HX.h('div.hx-app-ov#appOverlay', {
          role: 'dialog', 'aria-modal': 'true', 'aria-label': 'HypnoDAW overlay',
          hidden: true,
          onclick: (e) => { if (e.target === appOv) HX.closeAppOverlay(); },
        }, modal);
        document.body.append(appOv);
        return appOv;
      }

      HX.openAppOverlay = (hash) => {
        ensureAppOverlay();
        closeAllTopMenus(null);
        appOv.hidden = false;
        setActiveTab(String(hash || 'home').replace(/^#/, ''));
      };
      HX.closeAppOverlay = () => {
        if (!appOv) return;
        appOv.hidden = true;
        HX.$$('#appNav a.ov-on').forEach((a) => a.classList.remove('ov-on'));
      };

      const appNav = HX.$('#appNav');
      if (appNav) {
        appNav.addEventListener('click', (ev) => {
          const a = ev.target && ev.target.closest ? ev.target.closest('a[href^="/#"]:not([data-full])') : null;   // data-full: a whole page, not an overlay
          if (!a || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
          ev.preventDefault();
          ev.stopImmediatePropagation();
          const hash = (a.getAttribute('href') || '').replace(/^\/#/, '');
          HX.openAppOverlay(hash);
        });
      }

      /* ── Assistant ▾ LLM Picker Dropdown in DAW top app bar ── */
      const asMenuBtn = HX.$('#btnAssistantMenu');
      const asPop = HX.$('#assistantPop');
      if (asMenuBtn && asPop) {
        const pickLlm = async (provider, model, label) => {
          try {
            const res = await postJson('/api/chat/settings', { provider, model });
            cache._chatSettings = res;
            closeAllTopMenus(null);
            if (HX.toast) HX.toast('Studio AI Assistant → ' + label + (model ? ' (' + model + ')' : ''), 2200);
            if (HX.emit) HX.emit('chat-settings', res);
          } catch (err) {
            if (HX.toast) HX.toast('Could not switch LLM: ' + err.message, 2400);
          }
        };

        const renderAsMenu = (st) => {
          const curProv = (st && st.provider) || '';
          const provs = (st && Array.isArray(st.providers)) ? st.providers : [];
          const clis = (st && Array.isArray(st.clis)) ? st.clis : [];
          const curCliModel = (provs.find((p) => p.id === 'cli') || {}).model || '';
          asPop.replaceChildren();

          const availClis = clis.filter((c) => c.available);
          if (availClis.length) {
            asPop.append(HX.h('div.top-pop-h', null, 'Installed AI CLIs (Subscription)'));
            availClis.forEach((cli) => {
              const active = curProv === 'cli' && curCliModel === cli.id;
              asPop.append(HX.h('button.top-pop-item.as-llm-item' + (active ? '.on' : ''), {
                type: 'button', role: 'menuitem',
                onclick: () => pickLlm('cli', cli.id, cli.name || cli.id),
              },
                HX.h('span.as-llm-name', null, (active ? '✓ ' : '') + (cli.name || cli.id)),
                HX.h('span.as-llm-meta', null, 'CLI · Ready')));
            });
            asPop.append(HX.h('div.top-pop-sep', { role: 'separator' }));
          }

          asPop.append(HX.h('div.top-pop-h', null, 'API & Local LLMs'));
          provs.filter((p) => p.id !== 'cli' && p.id !== 'custom').forEach((p) => {
            const active = curProv === p.id;
            const ready = !!(p.no_key || p.key_hint);
            const shortLbl = String(p.label || p.id).replace(/\s*\([^)]*\)\s*/g, '');
            asPop.append(HX.h('button.top-pop-item.as-llm-item' + (active ? '.on' : ''), {
              type: 'button', role: 'menuitem',
              onclick: () => pickLlm(p.id, p.model || p.default_model || '', shortLbl),
            },
              HX.h('span.as-llm-name', null, (active ? '✓ ' : '') + shortLbl),
              HX.h('span.as-llm-meta' + (ready ? '.ready' : ''), null, (p.model || p.default_model || '') + (ready ? ' · ✓' : ' · key needed'))));
          });

          asPop.append(
            HX.h('div.top-pop-sep', { role: 'separator' }),
            HX.h('button.top-pop-item', {
              type: 'button', role: 'menuitem',
              onclick: () => { closeAllTopMenus(null); HX.openAppOverlay('setup'); },
            }, HX.h('span', null, '⚙ Configure API Keys…')));
        };

        /* The menu is placed when it opens, while it only says "Loading…". The list that arrives is wider, and
           the menu used to grow past the right edge of the window: place it again every time its content changes. */
        const asMenuEntry = topMenus.find((m) => m.pop === asPop);
        const refitAsMenu = () => { if (asMenuEntry && !asPop.hidden) positionTopMenu(asMenuEntry); };
        asMenuBtn.addEventListener('click', async () => {
          if (asPop.hidden) return;
          asPop.replaceChildren(HX.h('div.top-pop-h', null, 'Loading LLMs…'));
          refitAsMenu();
          try {
            const d = await fetchJson('/api/chat/state');
            renderAsMenu(d && d.settings ? d.settings : d);
          } catch (err) {
            asPop.replaceChildren(HX.h('div.top-pop-h', null, 'Could not load LLMs'));
          }
          refitAsMenu();
        });
      }
    }

    /* ✦ Scan Mix + Mix A/B Compare buttons in topbar Tools ▾ menu */
    const scanBtn = HX.$('#btnTopScan');
    if (scanBtn) {
      scanBtn.addEventListener('click', () => {
        closeAllTopMenus(null);
        if (HX.setView) HX.setView('review');
        if (typeof HX.runScan === 'function') {
          try { HX.runScan(); } catch (_) {}
        }
        if (HX.toast) HX.toast('Review · Mix Scan', 1400);
      });
    }
    const abBtn = HX.$('#btnTopMixAB');
    let mixBypassSnap = null;
    function restoreMixAB(silent) {
      if (!mixBypassSnap) return;
      mixBypassSnap.forEach(({ tr, dev, di, wasOn }) => {
        const op = Object.assign({ trackId: tr.id, param: 'devOn', key: di }, dev.real ? { pluginIndex: dev.index } : null);
        if (HX.live) HX.live(op, wasOn); else dev.on = wasOn;
      });
      mixBypassSnap = null;
      if (abBtn) {
        abBtn.classList.remove('on');
        abBtn.setAttribute('aria-pressed', 'false');
        abBtn.textContent = 'A/B Compare';
      }
      if (!silent && HX.toast) HX.toast('Mix A/B: A (processed mix restored)', 1600);
      if (HX.emit) HX.emit('param', { param: 'mixAB' });
    }
    if (HX.onEnd) HX.onEnd(() => restoreMixAB(true));
    HX.on('session', () => {
      mixBypassSnap = null;
      if (abBtn) {
        abBtn.classList.remove('on');
        abBtn.setAttribute('aria-pressed', 'false');
        abBtn.textContent = 'A/B Compare';
      }
    });
    if (abBtn) {
      abBtn.addEventListener('click', () => {
        const all = (HX.allTracks ? HX.allTracks() : (S.session ? S.session.tracks : [])) || [];
        if (!mixBypassSnap) {
          mixBypassSnap = [];
          all.forEach((tr) => {
            (tr.devices || []).forEach((dev, di) => {
              if (dev.kind === 'instrument') return;
              mixBypassSnap.push({ tr, dev, di, wasOn: !!dev.on });
              if (dev.on) {
                const op = Object.assign({ trackId: tr.id, param: 'devOn', key: di }, dev.real ? { pluginIndex: dev.index } : null);
                if (HX.live) HX.live(op, false); else dev.on = false;
              }
            });
          });
          abBtn.classList.add('on');
          abBtn.setAttribute('aria-pressed', 'true');
          abBtn.textContent = 'B · Dry';
          if (HX.toast) HX.toast('Mix A/B: B (insert FX bypassed)', 1600);
          if (HX.emit) HX.emit('param', { param: 'mixAB' });
        } else {
          restoreMixAB(false);
        }
      });
    }

    /* Mini Stereo Master Meter in topbar */
    const meterBtn = HX.$('#topMasterMeter');
    const fillL = HX.$('#topMeterL');
    const fillR = HX.$('#topMeterR');
    const clipDot = HX.$('#topMeterClip');
    const valEl = HX.$('#topMeterVal');
    if (meterBtn) {
      meterBtn.addEventListener('click', () => {
        const ms = S.session && S.session.master;
        if (ms && ms.meter) { ms.meter.clip = false; ms.meter.pk = -100; }
        if (clipDot) clipDot.classList.remove('on');
        if (HX.toast) HX.toast('Master peak & clip reset', 1400);
      });
    }
    if (fillL) { fillL.style.width = '100%'; fillL.style.transformOrigin = 'left center'; fillL.style.willChange = 'transform'; fillL.style.transform = 'scaleX(0)'; }
    if (fillR) { fillR.style.width = '100%'; fillR.style.transformOrigin = 'left center'; fillR.style.willChange = 'transform'; fillR.style.transform = 'scaleX(0)'; }
    let lastValT = 0, lastWL = -1, lastWR = -1, lastClip = null, lastValTxt = '';
    if (HX.onFrame && fillL && fillR) {
      HX.onFrame((beat, dt, now) => {
        if (typeof document !== 'undefined' && document.hidden) return;
        const ms = S.session && S.session.master;
        if (!ms || !ms.meter) return;
        const pL = HX.meterPos ? HX.meterPos(ms.meter.l) : 0;
        const pR = HX.meterPos ? HX.meterPos(ms.meter.r) : 0;
        const wL = Math.round(pL * 100), wR = Math.round(pR * 100);
        if (wL !== lastWL) { lastWL = wL; fillL.style.transform = 'scaleX(' + (wL / 100) + ')'; }
        if (wR !== lastWR) { lastWR = wR; fillR.style.transform = 'scaleX(' + (wR / 100) + ')'; }
        const clipped = !!(ms.meter.clip || ms.meter.pk > -0.1);
        if (clipDot && clipped !== lastClip) { lastClip = clipped; clipDot.classList.toggle('on', clipped); }
        if (valEl && now - lastValT > 140) {
          lastValT = now;
          const liveM = HX.liveEngine && HX.liveEngine.master;
          let txt;
          if (liveM && typeof liveM.s === 'number' && Number.isFinite(liveM.s)) {
            txt = liveM.s.toFixed(1) + ' LU';
          } else {
            const pk = Math.max(Number.isFinite(ms.meter.l) ? ms.meter.l : -100, Number.isFinite(ms.meter.r) ? ms.meter.r : -100);
            txt = pk <= -68 ? '–' : (pk >= 0 ? '+' + pk.toFixed(1) : pk.toFixed(1)) + ' dB';
          }
          if (txt !== lastValTxt) { lastValTxt = txt; valEl.textContent = txt; }
        }
      });
    }
  }

  /* ── shared Ableton-style right-click context menu (used by Arrange, Session, Mixer & Devices) ── */
  HX.STUDIO_COLORS = HX.RAINBOW_PALETTE;               // the colour menus offer the same wheel the tracks are coloured from
  let activeCtxMenu = null;
  HX.closeContextMenu = function () {
    if (!activeCtxMenu) return;
    const prev = activeCtxMenu._prev;
    activeCtxMenu.remove();
    document.removeEventListener('pointerdown', activeCtxMenu._down, true);
    document.removeEventListener('keydown', activeCtxMenu._key, true);
    window.removeEventListener('scroll', activeCtxMenu._scroll, true);
    activeCtxMenu = null;
    try { prev && prev.focus && prev.focus(); } catch (e) {}
  };
  HX.openContextMenu = function (x, y, items, ariaLabel) {
    HX.closeContextMenu();
    closeAllTopMenus(null);
    const clean = (items || []).filter(Boolean);
    /* Trim leading, trailing, and consecutive separators */
    const trimmed = [];
    clean.forEach((it) => {
      if (it.sep) {
        if (trimmed.length && !trimmed[trimmed.length - 1].sep) trimmed.push(it);
      } else trimmed.push(it);
    });
    if (trimmed.length && trimmed[trimmed.length - 1].sep) trimmed.pop();
    if (!trimmed.length) return null;

    const prev = document.activeElement;
    const btns = [];
    const nodes = trimmed.map((it) => {
      if (it.sep) return HX.h('div.clip-menu-sep', { role: 'separator' });
      if (it.header) return HX.h('div.clip-menu-hdr', null, it.header);
      if (it.swatches) {
        return HX.h('div.clip-menu-swatches', { role: 'group', 'aria-label': it.label || 'Color' },
          it.swatches.map((col) => {
            const b = HX.h('button.clip-menu-swatch' + (it.active === col ? '.on' : ''), {
              type: 'button', title: col, 'aria-label': 'Set color ' + col,
              style: { background: col },
              onclick: () => { HX.closeContextMenu(); it.onPick && it.onPick(col); },
            });
            return b;
          }));
      }
      const b = HX.h('button.clip-menu-item' + (it.danger ? '.danger' : ''), {
        type: 'button', role: 'menuitem', disabled: !!it.disabled,
        onclick: () => { HX.closeContextMenu(); it.run && it.run(); },
      },
        HX.h('span.cm-lbl', null, (it.checked ? '✓ ' : '') + it.label),
        it.kbd ? HX.h('span.cm-kbd', null, it.kbd) : null);
      if (!it.disabled) btns.push(b);
      return b;
    });

    const menu = HX.h('div.clip-menu.hx-ctx-menu', {
      role: 'menu', 'aria-label': ariaLabel || 'Context menu',
      style: { left: Math.max(8, x) + 'px', top: Math.max(8, y) + 'px' },
    }, nodes);
    menu._prev = prev;
    menu._down = (ev) => { if (!menu.contains(ev.target)) HX.closeContextMenu(); };
    menu._scroll = (ev) => { if (!menu.contains(ev.target)) HX.closeContextMenu(); };   // the menu's own scroll (taller than the window) keeps it open
    menu._key = (ev) => {
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); HX.closeContextMenu(); return; }
      if (ev.key === 'Tab') { HX.closeContextMenu(); return; }
      if ((ev.key === 'ArrowDown' || ev.key === 'ArrowUp') && btns.length) {
        ev.preventDefault(); ev.stopPropagation();
        const i = btns.indexOf(document.activeElement);
        btns[(i + (ev.key === 'ArrowDown' ? 1 : -1) + btns.length) % btns.length].focus();
      }
    };
    activeCtxMenu = menu;
    document.body.append(menu);
    if (menu.getBoundingClientRect) {
      const r = menu.getBoundingClientRect();
      const vw = window.innerWidth || 1280, vh = window.innerHeight || 800;
      const left = Math.max(8, Math.min(x, vw - r.width - 8));
      const top = Math.max(8, Math.min(y, vh - r.height - 8));
      menu.style.left = left + 'px';
      menu.style.top = top + 'px';
    }
    document.addEventListener('pointerdown', menu._down, true);
    document.addEventListener('keydown', menu._key, true);
    window.addEventListener('scroll', menu._scroll, true);
    if (btns[0] && btns[0].focus) btns[0].focus();
    return menu;
  };

  /* ── Single-row App Bar & Top Bar Row 1 overflow folders (keeps #viewTabs dead-center in the 3-column grid) ── */
  {
    const appNav = HX.$('#appNav');
    const topLeft = HX.$('#topbarLeft');
    const topRight = HX.$('#topbarRight');
    const ovs = [];
    if (appNav && HX.bindToolbarOverflow) ovs.push(HX.bindToolbarOverflow(appNav, { keepFirst: 3, label: 'More', info: 'More HypnoMix tabs' }));
    if (topLeft && HX.bindToolbarOverflow) ovs.push(HX.bindToolbarOverflow(topLeft, { keepFirst: 2, label: 'More', info: 'More session status controls', dropWhenTight: ':scope > .brand' }));
    if (topRight && HX.bindToolbarOverflow) ovs.push(HX.bindToolbarOverflow(topRight, { keepFirst: 1, label: 'More' }));
    const reflowRow1 = () => ovs.forEach((ov) => ov && ov.reflow && ov.reflow(true));
    if (HX.on && ovs.length) {
      HX.on('low-latency', reflowRow1);
      HX.on('scale', reflowRow1);
      HX.on('session', reflowRow1);
      HX.on('live', reflowRow1);
    }
  }

  /* ── adaptive topbar overflow: promote as many Studio ▾ controls onto the centered transport row as fit,
     and demote secondary core transport controls into More ▾ if needed at tight widths / high zoom ── */
  {
    const transportEl = HX.$('#transport');
    const menuWrap = HX.$('#transportMenuWrap');
    const popEl = HX.$('#transportPop');
    const moreBtn = HX.$('#btnTransportMore');
    const PROMOTE_IDS = [
      'btnFollow', 'btnDraw', 'btnClearSolo',
      'btnPunchIn', 'btnPunchOut',
      'btnKeyMap', 'btnMidiKbd', 'btnLink', 'btnLinkStartStop', 'btnSyncOpts',
    ];
    const DEMOTE_CORE_IDS = [
      'btnMidiMap', 'globalQuant', 'btnBackToArr', 'btnReenableAuto',
      'btnAutoArm', 'btnOverdub', 'btnSessionRec', 'topCountIn', 'btnClickOpts',
    ];
    if (transportEl && menuWrap && popEl && moreBtn && transportEl.insertBefore) {
      const origChildren = Array.from(transportEl.children || []);
      const extras = HX.h('div.transport-extras#transportExtras');
      extras.hidden = true;
      transportEl.insertBefore(extras, menuWrap);

      const demoteHead = HX.h('div.top-pop-h', { hidden: true }, 'Transport');
      const demoteRow = HX.h('div.top-pop-row.tr-demoted-row', { hidden: true });
      popEl.insertBefore(demoteRow, popEl.firstChild);
      popEl.insertBefore(demoteHead, demoteRow);

      const slots = PROMOTE_IDS.map((id) => {
        const el = document.getElementById(id);
        if (!el || !el.parentElement) return null;
        return { id, el, homeRow: el.parentElement, nextSib: el.nextSibling };
      }).filter(Boolean);

      const demoteSlots = DEMOTE_CORE_IDS.map((id) => {
        const el = document.getElementById(id);
        if (!el || el.parentElement !== transportEl) return null;
        return { id, el, origIdx: origChildren.indexOf(el) };
      }).filter(Boolean);

      const trailingSep = (() => {
        const autoEl = document.getElementById('btnAutoArm');
        const prev = autoEl && autoEl.previousElementSibling;
        return prev && prev.classList && prev.classList.contains('sep') ? prev : null;
      })();

      const restoreToPop = (slot) => {
        if (slot.el.parentElement === slot.homeRow) return;
        if (slot.nextSib && slot.nextSib.parentElement === slot.homeRow) {
          slot.homeRow.insertBefore(slot.el, slot.nextSib);
        } else {
          slot.homeRow.appendChild(slot.el);
        }
      };

      const restoreCoreEl = (dSlot) => {
        if (dSlot.el.parentElement === transportEl) return;
        let anchor = extras;
        for (let i = dSlot.origIdx + 1; i < origChildren.length; i++) {
          const sib = origChildren[i];
          if (sib && sib.parentElement === transportEl) {
            anchor = sib;
            break;
          }
        }
        transportEl.insertBefore(dSlot.el, anchor);
      };

      const restoreAllCore = () => {
        /* Restore in reverse original order so every anchor sibling is already in place */
        for (let i = demoteSlots.length - 1; i >= 0; i--) {
          restoreCoreEl(demoteSlots[i]);
        }
        if (trailingSep) trailingSep.hidden = false;
      };

      const hasVisiblePopControl = () => {
        const rows = Array.from(popEl.querySelectorAll ? popEl.querySelectorAll('.top-pop-row') : []);
        return rows.some((row) => Array.from(row.children || []).some((c) => !c.hidden && c.tagName !== 'LABEL' && c.id !== 'countInSel'));
      };

      const setHidden = (el, val) => { if (el && el.hidden !== !!val) el.hidden = !!val; };

      const syncPopSections = () => {
        const children = Array.from(popEl.children || []);
        let curHead = null, headHasVisible = false;
        const flushHead = () => { if (curHead) setHidden(curHead, !headHasVisible); };
        children.forEach((ch) => {
          if (ch.classList && ch.classList.contains('top-pop-h')) {
            flushHead();
            curHead = ch;
            headHasVisible = false;
          } else if (ch.classList && ch.classList.contains('top-pop-row')) {
            const hasActiveBtn = Array.from(ch.children || []).some((c) => !c.hidden && c.tagName !== 'LABEL' && c.id !== 'countInSel');
            const hasCountIn = !!ch.querySelector && !!ch.querySelector('#countInSel') && !document.getElementById('topCountIn');
            const showRow = hasActiveBtn || hasCountIn;
            setHidden(ch, !showRow);
            if (showRow) headHasVisible = true;
          }
        });
        flushHead();
      };

      const isTransportOverflowing = () => {
        if (transportEl.scrollWidth > transportEl.clientWidth + 0.5) return true;
        const trR = transportEl.getBoundingClientRect();
        if (!trR || trR.width <= 0) return false;
        if (!menuWrap.hidden && menuWrap.getBoundingClientRect().right > trR.right + 0.5) return true;
        const kids = Array.from(transportEl.children || []);
        for (let i = 0; i < kids.length; i++) {
          const ch = kids[i];
          if (!ch || ch.hidden) continue;
          if (typeof getComputedStyle === 'function' && getComputedStyle(ch).display === 'none') continue;
          const cr = ch.getBoundingClientRect();
          if (cr.width > 0 && (cr.left < trR.left - 0.5 || cr.right > trR.right + 0.5)) return true;
        }
        return false;
      };

      const isPhoneCompact = () => {
        const vw = (typeof window !== 'undefined' && window.innerWidth) || 0;
        return vw > 0 && vw <= 480;
      };

      const loudEl = HX.$('#loudField');
      let syncing = false;
      let lastSyncedW = -1;
      let lastSyncedPhone = null;
      let lastSyncedLoudHidden = null;

      const syncTransportOverflow = (force) => {
        if (syncing || !transportEl.getBoundingClientRect || transportEl.clientWidth <= 0) return;
        const curW = Math.round(transportEl.clientWidth);
        const phone = isPhoneCompact();
        const loudHidden = loudEl ? !!loudEl.hidden : true;
        if (!force && lastSyncedPhone === phone && lastSyncedLoudHidden === loudHidden && Math.abs(curW - lastSyncedW) < 1 && (phone || !isTransportOverflowing())) {
          return;
        }
        syncing = true;
        const activeEl = (typeof document !== 'undefined' && document.activeElement) || null;
        const prevFocus = activeEl && (transportEl.contains(activeEl) || popEl.contains(activeEl)) ? activeEl : null;
        try {
          lastSyncedW = curW;
          lastSyncedPhone = phone;
          lastSyncedLoudHidden = loudHidden;

          /* Single-owner phone mode (<=480 px): idempotently collapse secondary transport controls into More ▾
             without restoring/re-demoting existing nodes so idle frames & focus inside #transportPop never thrash. */
          if (phone) {
            if (transportEl.classList.contains('adaptive-row')) transportEl.classList.remove('adaptive-row');
            slots.forEach(restoreToPop);
            setHidden(extras, true);
            for (let i = demoteSlots.length - 1; i >= 0; i--) {
              const d = demoteSlots[i];
              if (!d || !d.el) continue;
              if (d.el.parentElement !== demoteRow) demoteRow.appendChild(d.el);
            }
            setHidden(trailingSep, true);
            setHidden(menuWrap, !hasVisiblePopControl());
            syncPopSections();
            if (!popEl.hidden) repositionOpenTopMenus();
            return;
          }

          restoreAllCore();

          const avail = Math.floor(transportEl.clientWidth) - 16;
          const cs = typeof getComputedStyle === 'function' ? getComputedStyle(transportEl) : null;
          const gap = Math.max(2, parseFloat((cs && (cs.columnGap || cs.gap)) || '4') || 4);

          /* Measure core visible transport controls (everything except extras + More ▾) */
          const coreEls = Array.from(transportEl.children || []).filter((c) => {
            if (c === extras || c === menuWrap || c.hidden) return false;
            if (typeof getComputedStyle === 'function' && getComputedStyle(c).display === 'none') return false;
            return true;
          });
          let coreW = 0;
          coreEls.forEach((c, i) => {
            const w = c.getBoundingClientRect().width;
            if (w > 0) coreW += w + (i > 0 ? gap : 0);
          });

          const wasMenuHidden = menuWrap.hidden;
          setHidden(menuWrap, false);
          const menuW = Math.ceil(menuWrap.getBoundingClientRect().width) || 68;
          setHidden(menuWrap, wasMenuHidden);

          /* Avoid moving promotable slots out of #transportPop into #transportExtras when there is no room to promote any */
          const roomForExtras = avail - coreW - gap * 2 - menuW;
          let overflowCount = 0;
          if (roomForExtras <= 0 && coreW + gap >= avail) {
            transportEl.classList.remove('adaptive-row');
            slots.forEach(restoreToPop);
            overflowCount = slots.length;
            setHidden(extras, true);
            setHidden(menuWrap, false);
          } else {
            /* Temporarily place all promotable controls into extras so we can measure exact widths at current zoom */
            setHidden(extras, false);
            slots.forEach((s) => { if (s.el.parentElement !== extras) extras.appendChild(s.el); });
            const itemWidths = slots.map((s) => Math.ceil(s.el.getBoundingClientRect().width));

            const allExtrasW = itemWidths.reduce((a, b) => a + b, 0) + Math.max(0, slots.length - 1) * gap;
            const popStillHasItems = hasVisiblePopControl();
            const fitsAll = !popStillHasItems && (coreW + (slots.length ? gap + allExtrasW : 0) <= avail);

            if (fitsAll) {
              /* Every More control fits neatly on the centered transport bar — no dropdown needed */
              transportEl.classList.add('adaptive-row');
              setHidden(extras, slots.length === 0);
              setHidden(menuWrap, false);
              if (!isTransportOverflowing()) {
                setHidden(menuWrap, true);
                setHidden(popEl, true);
                moreBtn.setAttribute('aria-expanded', 'false');
              }
            }
            if (!fitsAll || !menuWrap.hidden) {
              /* Core controls + More ▾ check: reserve space for core + gap + extras + gap + menu */
              if (roomForExtras <= 0) {
                transportEl.classList.remove('adaptive-row');
                slots.forEach(restoreToPop);
                overflowCount = slots.length;
                setHidden(extras, true);
                setHidden(menuWrap, false);
              } else {
                transportEl.classList.add('adaptive-row');
                let used = 0;
                let kept = 0;
                let overflowing = false;
                slots.forEach((s, i) => {
                  const need = itemWidths[i] + (kept > 0 ? gap : 0);
                  if (!overflowing && used + need <= roomForExtras) {
                    used += need;
                    kept++;
                  } else {
                    overflowing = true;
                    restoreToPop(s);
                    overflowCount++;
                  }
                });
                setHidden(extras, kept === 0);
                setHidden(menuWrap, overflowCount === 0 && !hasVisiblePopControl());
                /* Post-layout guard: never let More ▾ or any promoted button exceed the transport bar */
                while (extras.lastElementChild && isTransportOverflowing()) {
                  const last = slots.find((s) => s.el === extras.lastElementChild);
                  if (!last) break;
                  restoreToPop(last);
                  overflowCount++;
                  setHidden(menuWrap, false);
                }
                setHidden(extras, extras.childElementCount === 0);
                if (isTransportOverflowing()) {
                  transportEl.classList.remove('adaptive-row');
                }
              }
            }
          }

          /* Secondary overflow tier: if core controls + More ▾ STILL exceed #transport width (e.g. 1280px at 1.65–1.95x zoom),
             demote secondary core controls cleanly into #transportPop until #transport fits with zero clipping */
          if (isTransportOverflowing()) {
            transportEl.classList.remove('adaptive-row');
            slots.forEach(restoreToPop);
            setHidden(extras, true);
            setHidden(menuWrap, false);
            for (let i = 0; i < demoteSlots.length; i++) {
              if (!isTransportOverflowing()) break;
              const d = demoteSlots[i];
              if (!d || d.el.hidden) continue;
              if (typeof getComputedStyle === 'function' && getComputedStyle(d.el).display === 'none') continue;
              if (d.el.parentElement !== demoteRow) demoteRow.insertBefore(d.el, demoteRow.firstChild);
              overflowCount++;
              if (trailingSep && i === 4) setHidden(trailingSep, true);
            }
          }

          const hasAnyInPop = hasVisiblePopControl();
          setHidden(menuWrap, !hasAnyInPop);
          if (!hasAnyInPop) {
            setHidden(popEl, true);
            moreBtn.setAttribute('aria-expanded', 'false');
          }
          syncPopSections();
          if (!popEl.hidden) repositionOpenTopMenus();
        } finally {
          syncing = false;
          const curActive = typeof document !== 'undefined' ? document.activeElement : null;
          const focusLost = !curActive || curActive === document.body || curActive === document.documentElement || !curActive.isConnected;
          if (prevFocus && prevFocus.isConnected && focusLost && typeof prevFocus.focus === 'function') {
            const inHidden = !!(prevFocus.hidden || (prevFocus.closest && prevFocus.closest('[hidden]')));
            const csFocus = typeof getComputedStyle === 'function' ? getComputedStyle(prevFocus) : null;
            if (!inHidden && (!csFocus || (csFocus.display !== 'none' && csFocus.visibility !== 'hidden'))) {
              try { prevFocus.focus({ preventScroll: true }); } catch (_) { prevFocus.focus(); }
            } else if (popEl.hidden && !menuWrap.hidden && popEl.contains(prevFocus)) {
              moreBtn.focus({ preventScroll: true });   /* it is in the closed More folder now: the focus waits at its button */
            }
          }
        }
      };

      HX.syncTransportOverflow = () => syncTransportOverflow(true);
      let overflowRaf = 0;
      let pendingForce = false;
      const scheduleOverflow = (force) => {
        if (force) { pendingForce = true; lastSyncedW = -1; }
        if (overflowRaf) return;
        if (typeof requestAnimationFrame === 'function') {
          overflowRaf = requestAnimationFrame(() => {
            const f = pendingForce;
            overflowRaf = 0;
            pendingForce = false;
            syncTransportOverflow(f);
          });
        } else {
          const f = pendingForce;
          pendingForce = false;
          syncTransportOverflow(f);
        }
      };
      if (typeof ResizeObserver === 'function') {
        const ro = new ResizeObserver(() => {
          const curW = Math.round(transportEl.clientWidth);
          if (curW > 0 && (Math.abs(curW - lastSyncedW) >= 1 || isPhoneCompact() !== lastSyncedPhone || (!isPhoneCompact() && isTransportOverflowing()))) {
            scheduleOverflow(false);
          }
        });
        ro.observe(transportEl);
      }
      if (typeof MutationObserver === 'function' && loudEl) {
        /* Observe ONLY hidden attribute changes (real control-set change), never meter text ticks;
           sync synchronously so off-screen/virtual-time frames update without waiting on throttled rAF. */
        new MutationObserver(() => {
          const lh = !!loudEl.hidden;
          if (lh !== lastSyncedLoudHidden) syncTransportOverflow(false);
        }).observe(loudEl, { attributes: true, attributeFilter: ['hidden'] });
      }
      window.addEventListener('resize', () => scheduleOverflow(false));
      window.addEventListener('orientationchange', () => scheduleOverflow(true));
      if (HX.on) {
        /* Sync synchronously on zoom/theme/emulator/layout switches (just like reflowRow1 & HX.reflowToolbars)
           so #transport never overhangs the viewport waiting on a throttled rAF in headless WebKit. */
        HX.on('scale', () => syncTransportOverflow(true));
        HX.on('theme', () => syncTransportOverflow(true));
        HX.on('live', () => scheduleOverflow(true));
        HX.on('layoutMode', () => syncTransportOverflow(true));
        HX.on('emulator', () => syncTransportOverflow(true));
      }
      if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
        document.fonts.ready.then(() => syncTransportOverflow(true));
      }
      syncTransportOverflow(true);
    }
  }

  /* ── transport bar ── */
  HX.$('#btnPlay').addEventListener('click', () => HX.toggle());
  HX.$('#btnStop').addEventListener('click', () => HX.stop());
  HX.$('#btnStart').addEventListener('click', () => (HX.goToStart ? HX.goToStart() : HX.locate(0)));
  HX.$('#btnRec').addEventListener('click', () => HX.toggleRec());
  HX.$('#btnLoop').addEventListener('click', () => HX.toggleLoop());
  const btnPunchIn = HX.$('#btnPunchIn'), btnPunchOut = HX.$('#btnPunchOut');
  if (btnPunchIn) btnPunchIn.addEventListener('click', () => HX.togglePunchIn());
  if (btnPunchOut) btnPunchOut.addEventListener('click', () => HX.togglePunchOut());
  HX.$('#btnFollow').addEventListener('click', () => { if (HX.arrange) HX.arrange.toggleFollow(); });
  HX.drawMode = () => !!(S && S.ui && S.ui.drawMode);
  HX.setDrawMode = (on, opts) => {
    const next = !!on;
    if (S && S.ui) S.ui.drawMode = next;
    app.classList.toggle('draw-mode', next);
    const btn = HX.$('#btnDraw');
    if (btn) { btn.classList.toggle('on', next); btn.setAttribute('aria-pressed', String(next)); }
    HX.emit('drawMode', next);
    if (!opts || !opts.quiet) HX.toast('Draw mode ' + (next ? 'on' : 'off'));
    return next;
  };
  HX.toggleDrawMode = (opts) => HX.setDrawMode(!HX.drawMode(), opts);
  const btnDraw = HX.$('#btnDraw');
  if (btnDraw) btnDraw.addEventListener('click', () => HX.toggleDrawMode());
  HX.toggleMetro = () => {
    if (HX.batchd && HX.mcp.connected && HX.batchd.canClick()) {   /* K and the command list too: the engine's own click */
      HX.batchd.setClick({ enabled: !T.metro }).catch((e) => HX.toast(e.message));
      return;
    }                                      /* an engine without transport_set_click (and the demo): the app's own click */
    T.metro = !T.metro; HX.emit('transport'); HX.toast('Metronome ' + (T.metro ? 'on' : 'off'));
  };
  HX.$('#btnMetro').addEventListener('click', HX.toggleMetro);
  if (HX.batchd) HX.batchd.mountTransport();
  if (HX.sync) HX.sync.mountTransport();
  const syncTransport = () => {
    HX.$('#btnPlay').classList.toggle('on', T.playing);
    HX.$('#btnRec').classList.toggle('on', T.rec);
    HX.$('#btnLoop').classList.toggle('on', S.session.loop.on);
    HX.$('#btnMetro').classList.toggle('on', T.metro);
    if (btnPunchIn) { btnPunchIn.classList.toggle('on', !!T.punchIn); btnPunchIn.setAttribute('aria-pressed', String(!!T.punchIn)); }
    if (btnPunchOut) { btnPunchOut.classList.toggle('on', !!T.punchOut); btnPunchOut.setAttribute('aria-pressed', String(!!T.punchOut)); }
    if (HX.cues && HX.cues.syncBackToArr) HX.cues.syncBackToArr();
  };
  HX.on('transport', syncTransport);
  /* an export holds the engine's transport (live.js): the buttons are disabled and say why */
  const TBTN = ['#btnPlay', '#btnStop', '#btnStart', '#btnRec', '#btnLoop', '#btnPunchIn', '#btnPunchOut'];
  HX.on('exporting', (x) => {
    const tr = HX.$('#transport');
    tr.classList.toggle('exporting', !!x);
    TBTN.forEach((id) => { const b = HX.$(id); if (b) b.disabled = !!x; });
    let note = HX.$('#exportNote');
    if (x) {
      if (!note) { note = HX.h('span.export-note#exportNote'); HX.$('#btnLoop').after(note); }
      const pc = Math.round((x.progress || 0) * 100);
      note.textContent = 'Exporting ' + pc + ' %';
      note.dataset.info = 'An export is running in the engine (' + x.jobId + '): it refuses play, stop, locate, loop and record until the bounce is done, so the bounce cannot be cut short';
    } else if (note) note.remove();
  });
  const tempoEl = HX.$('#tempo'), tempoField = tempoEl.parentElement;
  const timeSigEl = HX.$('#timeSig'), meterField = timeSigEl.parentElement;
  const btnTap = HX.$('#btnTap');
  let tempoBefore = 0, tempoMoved = 0;

  function startInlineEdit(field, numEl, initialVal, onCommit) {
    if (field.classList.contains('editing')) return;
    field.classList.add('editing');
    const inp = h('input', { type: 'text', value: initialVal, spellcheck: 'false', autocomplete: 'off', 'aria-label': field.getAttribute('aria-label') || '' });
    numEl.hidden = true;
    field.insertBefore(inp, numEl);
    inp.focus(); inp.select();
    let done = false;
    const finish = (commit) => {
      if (done) return;
      done = true;
      const val = inp.value;
      inp.remove();
      numEl.hidden = false;
      field.classList.remove('editing');
      if (commit && val.trim() !== initialVal.trim()) onCommit(val);
    };
    inp.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') { e.preventDefault(); finish(true); }
      else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
    });
    inp.addEventListener('blur', () => finish(true));
  }

  function openTempoEdit() {
    if (!HX.tempo.canEditTempo()) { HX.toast('Tempo editing is not yet available in Studio.', 3600); return; }
    startInlineEdit(tempoField, tempoEl, HX.tempo.here().toFixed(2), (v) => HX.tempo.setBpm(v));
  }
  function openMeterEdit() {
    if (!HX.tempo.canEditMeter()) { HX.toast('Time signature editing is not yet available in Studio.', 3600); return; }
    const m = S.session.meter || S.session.sig || [4, 4];
    startInlineEdit(meterField, timeSigEl, m[0] + '/' + m[1], (v) => HX.tempo.setMeter(v));
  }

  HX.dragY(tempoField, () => {
    tempoBefore = HX.tempo.here(); tempoMoved = 0;
    if (!HX.tempo.canEditTempo()) HX.toast('Tempo editing is not yet available in Studio.', 3600);
  }, (dy, fine) => {
    if (!HX.tempo.canEditTempo() || tempoField.classList.contains('editing')) return;
    tempoMoved += Math.abs(dy);
    if (tempoMoved < 2) return;
    const next = HX.clamp(Math.round((HX.tempo.here() + dy * (fine ? 0.01 : 0.25)) * 100) / 100, HX.tempo.MIN_BPM, HX.tempo.MAX_BPM);
    HX.tempo.previewBpm(next);
  }, () => {
    if (tempoField.classList.contains('editing') || !HX.tempo.canEditTempo()) return;   // a locked field said why on the press
    if (tempoMoved < 2) { openTempoEdit(); return; }
    if (HX.tempo.here() !== tempoBefore) HX.tempo.setBpm(HX.tempo.here());
    else HX.tempo.endPreview();                                                        // dragged back to where it was: nothing to send
  });
  tempoField.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openTempoEdit(); } });
  meterField.addEventListener('click', () => openMeterEdit());
  meterField.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openMeterEdit(); } });
  if (btnTap) btnTap.addEventListener('click', () => HX.tempo.tap());

  const bbtEl = HX.$('#posBBT'), timeEl = HX.$('#posTime');
  if (HX.cpuMeter) HX.cpuMeter.init();
  let _lastClockBeat = NaN, _lastClockTempo = NaN, _lastClockMeter = '', _lastClockMap = null;
  HX.onFrame((beat) => {
    if (typeof document !== 'undefined' && document.hidden) return;
    const tempo = S.session ? S.session.tempo : 120;
    const meter = S.session && S.session.meter ? (S.session.meter[0] + '/' + S.session.meter[1]) : '4/4';
    const map = HX.grid ? HX.grid.map : null;
    if (beat === _lastClockBeat && tempo === _lastClockTempo && meter === _lastClockMeter && map === _lastClockMap) return;
    _lastClockBeat = beat; _lastClockTempo = tempo; _lastClockMeter = meter; _lastClockMap = map;
    if (map && map.tempos.length > 1) HX.tempo.showHere();      // more than one tempo: the one at the playhead
    const b = HX.bbtStr(beat); if (bbtEl.textContent !== b) bbtEl.textContent = b;
    const t = HX.timeStr(HX.beatsToSec(beat)); if (timeEl.textContent !== t) timeEl.textContent = t;
  });
  HX.on('select', () => {
    const t = HX.track(S.ui.trackId), c = S.ui.clipId && HX.findClip(S.ui.clipId);
    HX.$('#selStatus').textContent = (t ? t.name : '') + (c ? ' › ' + c.clip.name : '');
  });
  HX.on('history', () => { const l = S.history[S.history.length - 1]; HX.$('#selStatus').textContent = l ? 'Last: ' + l.label : ''; syncUndoRedo(); });

  /* ── topbar Undo / Redo buttons ── */
  const btnUndo = HX.$('#btnUndo'), btnRedo = HX.$('#btnRedo');
  function syncUndoRedo() {
    const u = S.history && S.history[S.history.length - 1];
    const r = S.future && S.future[S.future.length - 1];
    if (btnUndo) {
      btnUndo.disabled = !u;
      const tip = u ? 'Undo: ' + u.label + ' · ⌘Z' : 'Nothing to undo · ⌘Z';
      btnUndo.dataset.info = tip; btnUndo.title = tip;
    }
    if (btnRedo) {
      btnRedo.disabled = !r;
      const tip = r ? 'Redo: ' + r.label + ' · ⇧⌘Z' : 'Nothing to redo · ⇧⌘Z';
      btnRedo.dataset.info = tip; btnRedo.title = tip;
    }
  }
  if (btnUndo) btnUndo.addEventListener('click', () => HX.undo && HX.undo());
  if (btnRedo) btnRedo.addEventListener('click', () => HX.redo && HX.redo());

  /* ── unsaved work: the app keeps the true count (GET /api/daw/state "dirty", set by any change that reached the engine,
     from this page or the Assistant; cleared by a save); this page shows it at once and asks before anything loses it ── */
  HX.dirty = false;
  let dirtyAt = 0, saving = false, markT = 0;
  const btnSave = HX.$('#btnSave');
  const btnSaveAs = HX.$('#btnSaveAs');
  const btnQuickSave = HX.$('#btnQuickSave');
  function syncSave() {
    const on = HX.mcp.connected, dirty = on && HX.dirty;
    btnSave.disabled = !on || saving;
    btnSave.classList.toggle('dirty', dirty);
    btnSave.setAttribute('aria-label', dirty ? 'Save (there are unsaved changes)' : 'Save');
    btnSave.dataset.info = !on ? 'Save needs a session open in the engine' : dirty ? 'Save the session: it has changes that are not saved · ⌘S' : 'Save the session · ⌘S (nothing has changed since the last save)';
    if (btnQuickSave) {
      btnQuickSave.disabled = !on || saving;
      btnQuickSave.classList.toggle('dirty', dirty);
      btnQuickSave.setAttribute('aria-label', dirty ? 'Save (unsaved changes)' : 'Save');
      btnQuickSave.dataset.info = btnSave.dataset.info;
    }
    if (btnSaveAs) {
      btnSaveAs.disabled = !on || saving;
      btnSaveAs.dataset.info = !on ? 'Save As needs a session open in the engine' : 'Save the session under a new snapshot name · ⇧⌘S';
    }
    HX.$('#sessionName').classList.toggle('dirty', dirty);
    syncTitle();
  }
  /* The window's title and the row of menus say which song is open: the top bar has room for its name only at small zooms.
     The name is written in several places, so both follow the element and not each of them. */
  function syncTitle() {
    const el = HX.$('#sessionName'), name = el.textContent.trim(), dot = el.classList.contains('dirty') ? '● ' : '';
    const song = name === '—' || (HX.noEngineScreen && HX.noEngineScreen()) ? '' : name;   /* the start page: no song is open yet */
    document.title = dot + (song ? song + ' – ' : '') + 'HypnoDAW';
    const inMenus = HX.$('#appSong');
    if (inMenus) inMenus.textContent = song && dot + song;
  }
  new MutationObserver(syncTitle).observe(HX.$('#sessionName'), { childList: true, characterData: true, subtree: true });
  /* a change reached the engine (mcp.js calls this): show "unsaved" now, and ask the app for its count soon */
  HX.markDirty = function () {
    if (!HX.mcp.connected) return;
    HX.dirty = true; dirtyAt = performance.now(); syncSave();
    clearTimeout(markT); markT = setTimeout(() => watchEngine(), 500);
  };
  /* the app saved the session for a scan (Save and scan): nothing is unsaved now */
  HX.markSaved = function () { HX.dirty = false; dirtyAt = performance.now(); syncSave(); };
  HX.hasUnsaved = () => !!(HX.mcp.connected && HX.dirty);
  /* Save: through the app (POST /api/daw/save → the engine's session_save). Resolves true when it was saved. */
  HX.saveSession = async function () {
    if (!HX.mcp.connected) { HX.toast('Nothing to save: no session is open in the engine'); return false; }
    if (saving) return false;
    saving = true; syncSave();
    try {
      if (S.ui.monDim) HX.toggleMonitorDim(false);                /* never save a temporary -12 dB monitor dim into the session */
      if (HX.endAuditions) await HX.endAuditions('saving');       /* a tried value (Hear it) is put back first: it is never written into the file */
      if (HX.api.inApp) await HX.api.post('/api/daw/save', {}, { timeoutMs: 120000 }); else await HX.mcp.save();
      HX.dirty = false; dirtyAt = performance.now();
      HX.toast('Saved ' + S.session.name);
      HX.emit('saved');
      return true;
    } catch (e) {
      HX.toast('Not saved: ' + e.message, 5000); HX.log('err', 'save · ' + e.message);
      return false;
    } finally { saving = false; syncSave(); setTimeout(() => watchEngine(), 300); }
  };
  HX.saveAsSession = async function (givenName) {
    if (!HX.mcp.connected) { HX.toast('Nothing to save: no session is open in the engine'); return false; }
    if (saving) return false;
    let name = givenName;
    if (name === undefined) {
      const inp = h('input', { type: 'text', id: 'saveAsName', value: S.session.name + ' — v2', spellcheck: 'false', autocomplete: 'off', 'aria-label': 'Snapshot name' });
      const ok = await HX.dialog({
        title: 'Save As…',
        cancel: null,
        body: ['Save the open session under a new snapshot name. The current session stays open.', inp],
        buttons: [{ label: 'Cancel', value: null }, { label: 'Save As', value: 'save', kind: 'primary', focus: true }],
      });
      if (ok !== 'save') return false;
      name = inp.value;
    }
    name = String(name || '').trim();
    if (!name) { HX.toast('Type a snapshot name first'); return false; }
    if (/[\/\\:]/.test(name)) { HX.toast('A snapshot name cannot have / \\ or : in it'); return false; }
    const snaps = S.session.snapshots || [], open = snaps.find((s) => s.current);
    if (name === (open ? open.name : S.session.name)) { HX.toast('That is the open session’s own name: use Save (⌘S), or type a new name'); return false; }
    if (snaps.some((s) => s.name === name)) {          /* the engine writes over a snapshot of that name without asking */
      const over = await HX.dialog({
        title: 'Replace snapshot?',
        cancel: null,
        body: ['There is already a snapshot called “' + name + '”. Saving writes the open session over it, and what that snapshot had is lost.'],
        buttons: [{ label: 'Replace', value: 'replace', kind: 'danger' }, { label: 'Cancel', value: null, focus: true }],
      });
      if (over !== 'replace') return false;
    }
    saving = true; syncSave();
    try {
      await HX.mcp.save(name);
      HX.toast('Saved snapshot ' + name);
      if (HX.refreshSnapshots) await HX.refreshSnapshots().catch(() => {});
      else HX.emit('snapshots');
      return true;
    } catch (e) {
      HX.toast('Not saved: ' + e.message, 5000); HX.log('err', 'save as · ' + e.message);
      return false;
    } finally { saving = false; syncSave(); }
  };
  HX.on('live', syncSave);
  btnSave.addEventListener('click', () => HX.saveSession());
  if (btnQuickSave) btnQuickSave.addEventListener('click', () => HX.saveSession());
  if (btnSaveAs) btnSaveAs.addEventListener('click', () => HX.saveAsSession());
  /* Save / Don't save / Cancel, before anything that would lose what is not saved. `what` finishes the sentence "It has
     changes that are not saved. …". Resolves {} when there is nothing to lose (or `force` is not needed), { save: true },
     { discard: true }, or null when the person cancelled. Focus starts on Save. */
  HX.askUnsaved = async function (what, force) {
    if (!force && !HX.hasUnsaved()) return {};
    const v = await HX.dialog({
      title: 'Save “' + S.session.name + '” first?', cancel: null,
      body: ['It has changes that are not saved.', what || ''].filter(Boolean),
      buttons: [{ label: 'Don’t save', value: 'discard', kind: 'danger' }, { label: 'Cancel', value: null }, { label: 'Save', value: 'save', kind: 'primary', focus: true }],
    });
    return v === 'save' ? { save: true } : v === 'discard' ? { discard: true } : null;
  };
  /* POST to a route that would close the open session (stop, restart, open, new): asks first when there are unsaved
     changes, sends "save" or "discard" as the person chose, and asks again when the app answers 409 "unsaved" (it knows
     of changes this page did not: the Assistant, another client). Resolves the app's answer, or null when cancelled.
     opts.before() runs just before each send; opts.after(answer) runs after a good answer. */
  HX.guardedPost = async function (url, body, what, opts) {
    opts = opts || {};
    let g = await HX.askUnsaved(what);
    for (let tries = 0; ; tries++) {
      if (g === null) return null;
      try {
        opts.before && opts.before();
        const st = await HX.api.post(url, Object.assign({}, body, g));
        if (g.save || g.discard) { HX.dirty = false; dirtyAt = performance.now(); }
        /* another song is open from here on: what reads the song's folder must not get the folder of the one before */
        if (st && st.connected && st.session) { HX.engineState = st; HX.engineSessionPath = st.session; if (st.pid != null) HX.enginePid = st.pid; }
        opts.after && opts.after(st);
        return st;
      } catch (e) {
        const far = e.status === 409 && e.body && e.body.other_computers;
        if (Array.isArray(far) && !body.known_computers) {   /* the song uses files on a computer nobody chose here: nothing was touched yet */
          HX.hideProjectLoading && HX.hideProjectLoading();
          const yes = await HX.dialog({
            title: 'Open files on another computer?', cancel: null,
            body: ['This song uses files on: ' + far.join(', ') + '.',
              'Windows signs in there with your account to read them. Open the song only if you know that computer.'],
            buttons: [{ label: 'Open the song', value: true, kind: 'danger' }, { label: 'Cancel', value: null, focus: true }],
          });
          if (!yes) return null;
          body = Object.assign({}, body, { known_computers: far }); tries--;
          continue;
        }
        if (e.status !== 409 || !e.body || e.body.error !== 'unsaved' || tries > 0) throw e;
        HX.dirty = true; dirtyAt = performance.now(); syncSave();
        g = await HX.askUnsaved(what, true);
      }
    }
  };
  /* going to another page of the app (Songs, Assistant, Wiki, Store): the engine keeps running, but what is not saved is
     only in the engine until it is saved */
  HX.leavePage = async function (href) {
    if (HX.hasUnsaved()) {
      const g = await HX.askUnsaved('The engine keeps running if you leave this page, but nothing is saved until you save.');
      if (g === null) return;
      if (g.save && !(await HX.saveSession())) return;
    }
    HX.leaving = true;
    location.href = href;
  };
  /* for the Mac app's Quit and the updater: true when it is fine to go on (saved, or the person chose not to save) */
  HX.confirmLeave = async function () {
    const g = await HX.askUnsaved('Quitting stops the engine.');
    if (g === null) return false;
    if (g.save) return HX.saveSession();
    return true;
  };
  window.addEventListener('beforeunload', (e) => { if (!HX.leaving && HX.hasUnsaved()) { e.preventDefault(); e.returnValue = ''; } });
  HX.$('#appNav').addEventListener('click', (e) => {
    if (e.defaultPrevented) return;
    const a = e.target.closest('a[href]'); if (!a) return;
    e.preventDefault(); HX.leavePage(a.getAttribute('href'));
  });

  /* ── Connect ── */
  const btnC = HX.$('#btnConnect');
  let pop = null;
  /* what the page shows: 'noengine' (nothing to drive: it says so and what to do), 'engine' (a session of the engine) or
     'demo' (the made-up practice song, only by choice, labelled) */
  HX.mode = 'noengine';
  HX.noEngineScreen = () => HX.mode === 'noengine';
  /* the engine's name in the status bar: always "HypnoMix engine" and its version, never the name its MCP surface
     gives itself in its initialize reply, so renaming that surface changes nothing on the page */
  HX.engineVersion = '';
  HX.realEngineVersion = (info) => {
    const raw = info && typeof info.version === 'string' ? info.version.trim().slice(0, 32) : '';
    const addonVer = HX.engineVersion || (HX.engineState && HX.engineState.addon && (HX.engineState.addon.installed || HX.engineState.addon.version)) || '';
    if (addonVer && (!raw || raw === '0.1.0')) return String(addonVer).trim().slice(0, 32);
    return raw || String(addonVer).trim().slice(0, 32);
  };
  HX.engineLabel = (info) => {
    const v = typeof HX !== 'undefined' && HX.realEngineVersion ? HX.realEngineVersion(info)
      : (info && typeof info.version === 'string' ? info.version.trim().slice(0, 32) : '');
    return 'HypnoMix engine' + (v ? ' ' + v : '');
  };
  const idleLabel = () => (HX.mode === 'demo' ? 'Demo' : 'No engine');
  function syncNoEngineTop() {
    const tb = HX.$('.topbar');
    if (tb && tb.getBoundingClientRect && document.documentElement.style) {
      const b = Math.ceil(tb.getBoundingClientRect().bottom);
      if (b > 0) document.documentElement.style.setProperty('--noeng-top', (b + 1) + 'px');
    }
  }
  if (typeof ResizeObserver !== 'undefined') {
    const tbEl = HX.$('.topbar');
    if (tbEl) new ResizeObserver(() => {
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(syncNoEngineTop);
      else syncNoEngineTop();
    }).observe(tbEl);
  }
  window.addEventListener('resize', syncNoEngineTop);
  /* the Welcome card (#su-banner, setup.js) takes the bottom of a narrow start screen: --noeng-clear is the room it needs */
  function syncNoEngineClear() {
    const b = document.getElementById('su-banner');
    const r = b && !b.hidden && b.getBoundingClientRect ? b.getBoundingClientRect() : null;
    const room = r && r.width > 0 && r.height > 0 ? Math.max(0, Math.ceil((window.innerHeight || 0) - r.top) + 8) : 0;
    if (document.documentElement.style) document.documentElement.style.setProperty('--noeng-clear', room + 'px');
  }
  if (typeof ResizeObserver !== 'undefined' && typeof MutationObserver !== 'undefined' && document.body) {
    let seen = null;
    const size = new ResizeObserver(syncNoEngineClear);          // also fires when the card is hidden
    const follow = () => {
      const b = document.getElementById('su-banner');
      if (b === seen) return;
      if (seen) size.unobserve(seen);
      seen = b;
      if (b) size.observe(b);
      syncNoEngineClear();
    };
    new MutationObserver(follow).observe(document.body, { childList: true });   // setup.js adds and removes the card
    follow();
  }
  window.addEventListener('resize', syncNoEngineClear);
  HX.on('theme', () => requestAnimationFrame(syncNoEngineTop));
  function setMode(m) {
    HX.mode = m; app.dataset.mode = m;
    HX.$('#demoBadge').hidden = m !== 'demo';
    HX.$('#noEngine').hidden = m !== 'noengine';
    if (m === 'noengine') { syncNoEngineTop(); requestAnimationFrame(syncNoEngineTop); }
    ['#browser', '#main', '#devices', '#assistant', '#transport', '#viewTabs'].forEach((s) => { const el = HX.$(s); if (el) el.toggleAttribute('inert', m === 'noengine'); });
    syncSave();
    HX.emit('mode', m);                            // 'noengine' | 'demo' | 'engine' (the guided tours wait for a session)
  }
  /* the app's version (put in the page by the server) and the engine's, once connected, in the top bar */
  function syncVersion() {
    const el = HX.$('#verLabel'); if (!el) return;
    const app = window.HX_VERSION && !/^__/.test(window.HX_VERSION) ? 'v' + window.HX_VERSION : '';
    const eng = HX.mcp.connected ? HX.realEngineVersion(HX.mcp.serverInfo) : '';
    const txt = app + (app && eng ? ' · ' : '') + (eng ? 'engine ' + eng : '');
    if (el.textContent === txt && el.hidden === !txt) return;   /* unchanged: no toolbar re-fit (setConn calls this often) */
    el.textContent = txt;
    el.hidden = !txt;
    if (HX.reflowToolbars) HX.reflowToolbars();
  }
  function setConn(state, label) {
    syncVersion();
    btnC.classList.remove('on', 'busy', 'err'); if (state) btnC.classList.add(state);
    HX.$('#connectLabel').textContent = label;
    const es = HX.$('#engineStatus');
    if (pop && pop.stEl) pop.stEl.textContent = state === 'on' ? 'Engine running · connected' : state === 'busy' ? label : pop.stEl.textContent;   /* an open Engine panel follows the connection */
    es.classList.toggle('on', state === 'on');
    if (state === 'on') {
      const fullEngineInfo = 'MCP · ' + HX.engineLabel(HX.mcp.serverInfo) + ' · ' + HX.mcp.tools.length + ' tools · ' + S.session.sampleRate / 1000 + ' kHz · ' + (HX.liveEngine.stream && HX.liveEngine.stream.live ? 'meters streaming' : HX.liveEngine.metersLive ? 'meters live' : 'meters simulated (no meters_get)');
      const engVer = HX.realEngineVersion(HX.mcp.serverInfo) || '';
      const liveTag = HX.liveEngine.stream && HX.liveEngine.stream.live ? 'Live' : HX.liveEngine.metersLive ? 'Meters' : 'Sim';
      es.textContent = 'Engine' + (engVer ? ' ' + engVer : '') + ' · ' + (S.session.sampleRate / 1000) + ' kHz · ' + liveTag;
      if (es.dataset) es.dataset.info = fullEngineInfo;
      else es.setAttribute('data-info', fullEngineInfo);
    } else {
      es.textContent = state === 'busy' ? label
        : HX.mode === 'demo' ? 'Demo song · WebAudio'
        : HX.mode === 'noengine' ? (HX.api.inApp ? 'No engine connected' : 'Demo mode')
        : es.textContent;
      if (es.dataset) es.dataset.info = es.textContent || '';
    }
    const tf = HX.$('#tempo').parentElement;
    const mf = HX.$('#timeSig').parentElement;
    const canT = !HX.mcp.connected || HX.mcp.has('tempo_set_points');
    const canM = !HX.mcp.connected || HX.mcp.has('tempo_set_meter');
    tf.classList.toggle('locked', !canT);
    tf.dataset.info = canT ? 'Tempo · drag up/down (shift for fine) or click to type' : 'Tempo, read from the engine · tempo editing is not yet available in this engine';
    mf.classList.toggle('locked', !canM);
    mf.dataset.info = canM ? 'Time signature · click to edit (e.g. 3/4, 6/8)' : 'Time signature · editing is not yet available in this engine';
    syncSave();
  }
  let popReturn = null;
  function isHiddenEl(el) {
    if (!el) return false;
    if (el.hidden) return true;
    if (el.hasAttribute && el.hasAttribute('hidden')) return true;
    if (el.attrs && Object.prototype.hasOwnProperty.call(el.attrs, 'hidden') && el.attrs.hidden !== false) return true;
    return false;
  }
  function focusables(root) {
    return [...root.querySelectorAll('button, input, textarea, select, a[href], [tabindex]:not([tabindex="-1"])')].filter((el) => {
      if (el.disabled || isHiddenEl(el)) return false;
      if ((el.getAttribute && el.getAttribute('tabindex') === '-1') || (el.attrs && el.attrs.tabindex === '-1')) return false;
      let p = el.parentElement || el.parent;
      while (p && p !== root) {
        if (isHiddenEl(p)) return false;
        p = p.parentElement || p.parent;
      }
      return true;
    });
  }
  function trapTab(root, e) {
    e.preventDefault();
    const list = focusables(root);
    if (!list.length) return;
    const i = list.indexOf(document.activeElement);
    list[i < 0 ? (e.shiftKey ? list.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + list.length) % list.length].focus();
  }
  function closePop(restoreFocus) {
    if (!pop) return;
    pop.remove(); pop = null;
    const r = popReturn; popReturn = null;
    if (restoreFocus && r && r.isConnected) r.focus();
  }
  /* `cls`: one or more extra classes, written 'a.b' or 'a b' (spaces become dots, so the element builder always
     gets a selector it can read and the result is always a real <button class="btn …">) */
  const mkBtn = (label, cls, fn) => {
    const extra = String(cls || '').split(/[\s.]+/).filter(Boolean).join('.');
    return h('button.btn' + (extra ? '.' + extra : ''), { type: 'button', onclick: fn }, label);
  };
  /* the notice banner. A notice that only says what already happened goes by itself (an output or input device that
     was missing and swapped for another: 4.5 s; "your unsaved work was kept and is back": 6 s; the pointer over it holds
     it); one that warns of lost work, or offers a choice (Restore / Discard), stays until it is answered or dismissed */
  let engineNoticeTimer = null;
  function clearEngineNoticeTimer() { if (engineNoticeTimer) { clearTimeout(engineNoticeTimer); engineNoticeTimer = null; } }
  HX.noticeAutoDismissMs = function (text, extraBtns) {
    if (Array.isArray(extraBtns) && extraBtns.length) return 0;
    const s = String(text || '');
    if (/lost|may be missing|not in the session file/i.test(s)) return 0;
    if (/automatically switched (?:audio )?(?:output|input)|(?:Output|Input) device .+ automatically switched/i.test(s)) return 4500;
    if (/unsaved work was kept and is back/i.test(s)) return 6000;
    return 0;
  };
  function showEngineNotice(text, extraBtns, opts) {
    const bar = HX.$('#engineNotice');
    if (!bar) return;
    clearEngineNoticeTimer();
    bar.onmouseenter = null; bar.onmouseleave = null;
    bar._keep = (text && opts && opts.keep) || false;     // an offer with a button: neither a save nor the engine check takes it away
    if (!text) { bar.hidden = true; bar.replaceChildren(); return; }
    const hideBar = () => {
      clearEngineNoticeTimer();
      bar.onmouseenter = null; bar.onmouseleave = null;
      bar.hidden = true; bar.replaceChildren();
      recoveryBannerActive = false;               // dismissed: other notices may show again (the same offer does not come back)
    };
    const dismiss = h('button.link-btn', { type: 'button', onclick: hideBar }, 'Dismiss');
    const acts = h('div.notice-acts', null, ...(Array.isArray(extraBtns) ? extraBtns : []), dismiss);
    bar.replaceChildren(h('span', null, text), acts);
    bar.hidden = false;
    const ms = (opts && typeof opts.autoDismissMs === 'number') ? opts.autoDismissMs : HX.noticeAutoDismissMs(text, extraBtns);
    if (ms > 0) {
      const arm = (delay) => { clearEngineNoticeTimer(); engineNoticeTimer = setTimeout(() => { if (!bar.hidden) hideBar(); }, delay); };
      bar.onmouseenter = () => clearEngineNoticeTimer();
      bar.onmouseleave = () => { if (!bar.hidden) arm(Math.min(ms, 2500)); };
      arm(ms);
    }
  }
  function clearEngineNotice() { const bar = HX.$('#engineNotice'); if (!(bar && !bar.hidden && bar._keep)) showEngineNotice(''); }
  HX.showEngineNotice = showEngineNotice;
  HX.on('saved', clearEngineNotice);

  /* Finder / Explorer path picker (native Hypnomix.app handler with /api/daw/pick-path fallback) & drag-drop */
  let pickSeq = 0;
  const pickWaiters = new Map();
  HX._onNativePickResult = function (id, chosenPath) {
    const fn = pickWaiters.get(String(id));
    if (fn) {
      pickWaiters.delete(String(id));
      fn(chosenPath ? String(chosenPath).trim() : '');
    }
  };
  HX.pickPath = async function (mode) {
    const m = String(mode || 'open');
    const handler = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.hxPickPath;
    if (handler && typeof handler.postMessage === 'function') {
      try {
        const id = 'pick_' + (++pickSeq);
        const chosen = await new Promise((resolve) => {
          const t = setTimeout(() => { pickWaiters.delete(id); resolve(''); }, 120000);
          pickWaiters.set(id, (p) => { clearTimeout(t); resolve(p); });
          handler.postMessage({ id, mode: m });
        });
        return chosen;
      } catch (e) {}
    }
    if (!HX.api || !HX.api.inApp) return '';
    try {
      const r = await HX.api.post('/api/daw/pick-path', { mode: m });
      return (r && r.path) ? String(r.path).trim() : '';
    } catch (e) {
      return '';
    }
  };
  function extractDroppedPath(ev) {
    const dt = ev && ev.dataTransfer;
    if (!dt) return '';
    const files = dt.files && dt.files.length ? Array.from(dt.files) : [];
    for (const f of files) {
      if (f && typeof f.path === 'string' && f.path.trim()) return f.path.trim();
    }
    const uri = (dt.getData && (dt.getData('text/uri-list') || dt.getData('text/plain'))) || '';
    const first = uri.split(/\r?\n/).find((l) => l && !l.startsWith('#')) || '';
    if (first.startsWith('file://')) {
      try { return decodeURIComponent(first.replace(/^file:\/\//, '')); } catch (e) { return first.replace(/^file:\/\//, ''); }
    }
    if (/^[~/]|^[A-Za-z]:[\\/]/.test(first.trim())) return first.trim();
    return '';
  }
  function attachPathInputHelpers(inputEl, mode, opts) {
    if (!inputEl) return inputEl;
    const o = opts || {};
    let picking = false;
    inputEl.addEventListener('click', async () => {
      if (picking || String(inputEl.value || '').trim() || !HX.api.inApp) return;
      picking = true;
      try {
        const p = await HX.pickPath(mode);
        if (p) {
          inputEl.value = p;
          if (o.onChange) o.onChange(p);
        }
      } finally { picking = false; }
    });
    const dropHost = o.dropHost || inputEl;
    dropHost.addEventListener('dragover', (ev) => {
      if (!ev.dataTransfer) return;
      ev.preventDefault();
      ev.stopPropagation();
      ev.dataTransfer.dropEffect = 'copy';
      inputEl.classList.add('hx-drop-active');
    });
    dropHost.addEventListener('dragleave', () => inputEl.classList.remove('hx-drop-active'));
    dropHost.addEventListener('drop', (ev) => {
      inputEl.classList.remove('hx-drop-active');
      const p = extractDroppedPath(ev);
      if (p) {
        ev.preventDefault();
        ev.stopPropagation();
        inputEl.value = p;
        if (o.onChange) o.onChange(p);
        inputEl.focus();
      }
    });
    return inputEl;
  }
  function activePathInput() {
    const sels = ['.hx-import-ov input[type="text"]', '.hx-session-dlg input[type="text"]', '.connect-pop input:not([type="checkbox"])'];
    for (const s of sels) {
      const el = HX.$(s);
      if (el && el.isConnected && !el.closest('[hidden]')) return el;
    }
    const noEng = HX.$('#noEngine');
    const nw = HX.$('#noEngWhere');
    if (noEng && !noEng.hidden && nw) return nw;
    return null;
  }
  const AUDIO_DROP_RE = /\.(wav|wave|bwf|aif|aiff|aifc|flac|mp3|ogg|oga|caf|w64|rf64|m4a|m4b|m4p|aac|opus|wma|alac|mp4|mov|webm|amr|ac3|wv|ape|mpc|mka)$/i;
  const IMPORT_PROJ_RE = /\.(als|logicx|band|dawproject|rpp|ptx|aaf|mid|midi)$|\.band\.zip$/i;
  const PROJECT_DROP_RE = /\.(als|logicx|band|dawproject|rpp|ptx|aaf|mid|midi|ardour)$|\.band\.zip$/i;
  HX.AUDIO_DROP_RE = AUDIO_DROP_RE;
  HX.onNativeFileDrop = async function (paths) {
    const list = (Array.isArray(paths) ? paths : (paths ? [paths] : []))
      .map((item) => String(item || '').trim())
      .filter(Boolean);
    const p = list[0] || '';
    if (!p) return;
    if (typeof HX._openModalDropHandler === 'function') {
      const handled = await HX._openModalDropHandler(list);
      if (handled) return;
    }
    const inp = activePathInput();
    if (inp) {
      inp.value = p;
      inp.classList.add('hx-drop-active');
      setTimeout(() => inp.classList.remove('hx-drop-active'), 700);
      inp.focus && inp.focus();
      HX.toast('Selected: ' + p.split(/[\\/]/).pop(), 2400);
      return;
    }
    if (IMPORT_PROJ_RE.test(p)) {
      await HX.importProject(p, false).catch((e) => HX.toast('Could not import: ' + e.message, 8000));
      return;
    }
    const audioPaths = list.filter((item) => AUDIO_DROP_RE.test(item));
    if (audioPaths.length && HX.importAudio) {
      if ((!HX.mcp || !HX.mcp.connected) && HX.engineState && HX.engineState.binary && typeof HX.startQuickNewProject === 'function') {
        const created = await HX.startQuickNewProject({ silentToast: true });
        if (!created) return;
      }
      const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
      const r = await HX.importAudio(audioPaths, { beat });
      if (r && r.imported && r.imported.length && HX.toast) {
        const label = audioPaths.length === 1
          ? audioPaths[0].split(/[\\/]/).pop()
          : (audioPaths.length + ' audio files');
        HX.toast('Loaded ' + label + ' onto track', 3200);
      }
      return;
    }
    if (HX.api.inApp && HX.menuSession) {
      await HX.menuSession({ op: 'open', path: p });
    }
  };
  document.addEventListener('dragover', (ev) => {
    if (ev.defaultPrevented || !ev.dataTransfer) return;
    const types = Array.from(ev.dataTransfer.types || []);
    if (!types.includes('Files') && !types.includes('text/uri-list')) return;
    if (activePathInput()) {
      ev.preventDefault();
      ev.dataTransfer.dropEffect = 'copy';
      return;
    }
    const files = ev.dataTransfer.files ? Array.from(ev.dataTransfer.files) : [];
    const view = S.ui && S.ui.view;
    const allowAudio = view === 'arrange' || view === 'session' || view === 'dj';
    const hasProjectOrSet = files.some((f) => f && (
      PROJECT_DROP_RE.test(f.name || '')
      || (allowAudio && AUDIO_DROP_RE.test(f.name || ''))
    ));
    if (hasProjectOrSet || (allowAudio && types.includes('Files'))) {
      ev.preventDefault();
      ev.dataTransfer.dropEffect = 'copy';
    }
  });
  document.addEventListener('drop', (ev) => {
    if (ev.defaultPrevented) return;
    const p = extractDroppedPath(ev);
    const view = S.ui && S.ui.view;
    const allowAudio = view === 'arrange' || view === 'session' || view === 'dj';
    if (p && (activePathInput() || PROJECT_DROP_RE.test(p) || (allowAudio && AUDIO_DROP_RE.test(p)))) {
      ev.preventDefault();
      HX.onNativeFileDrop([p]);
      return;
    }
    const files = ev.dataTransfer && ev.dataTransfer.files ? Array.from(ev.dataTransfer.files) : [];
    const proj = files.find((f) => f && PROJECT_DROP_RE.test(f.name || ''));
    if (proj) {
      ev.preventDefault();
      HX.toast('Dropped ' + proj.name + ': click Browse Finder… or File → Import Project / Open Set to grant folder access.', 6000);
      return;
    }
    if (allowAudio) {
      const audioFiles = files.filter((f) => f && AUDIO_DROP_RE.test(f.name || ''));
      if (audioFiles.length) {
        ev.preventDefault();
        if (!HX.mcp || !HX.mcp.connected) {
          HX.toast('Importing needs the engine: open or create a session first', 4000);
          return;
        }
        if (typeof HX.importAudioFiles === 'function') {
          const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
          HX.importAudioFiles(audioFiles, { beat });
        }
      }
    }
  });

  /* the no-engine screen: what is missing, and the ways on (look again, start the engine, the demo song by choice) */
  let noEngSig = '';
  let noEngPollTimer = null;
  function renderNoEngine(st) {
    const sig = st ? [!!st.binary, st.state, st.error, !!st.connected, !!(st.session || st.new), JSON.stringify(st.addon || {})].join('|') : 'looking';
    if (sig === noEngSig) return;
    noEngSig = sig;
    if (noEngPollTimer) { clearTimeout(noEngPollTimer); noEngPollTimer = null; }
    const title = HX.$('#noEngineTitle'), body = HX.$('#noEngineBody'), err = HX.$('#noEngineErr'), btns = HX.$('#noEngineBtns');
    if (!st) { title.textContent = 'Looking for the engine…'; body.textContent = ''; err.textContent = ''; btns.replaceChildren(); return; }
    const demo = mkBtn('Practice with the demo song', '', () => HX.enterDemo());
    const again = mkBtn('Look again', '', async () => { noEngSig = ''; await watchEngine(); HX.toast('Looked again'); });
    const makePathControls = (initialPath, enterNew) => {
      const where = h('input', { type: 'text', id: 'noEngWhere', value: initialPath || '~/Music/HypnoMix/My Song', spellcheck: 'false', autocomplete: 'off',
        'aria-label': 'Folder and name of the new session, or the path of a session to open' });
      const go = async (isNew) => {
        const v = where.value.trim();
        if (!v) { HX.toast('Type a folder and a name first, for example ~/Music/HypnoMix/My Song', 6000); where.focus(); return; }
        setConn('busy', isNew ? 'Making…' : 'Opening…');
        watchEngine.busy = true;               /* the poll must not draw the screen again while the engine starts (it can take minutes) */
        HX.mcp._starting = true;
        try {
          const now = await HX.api.post(isNew ? '/api/daw/new' : '/api/daw/open', isNew ? HX.splitNewPath(v) : { path: v });
          if (!now.connected) throw new Error(now.error || ('the engine is ' + now.state));
          HX.engineLost = false; HX.userMock = false; HX.mcp._starting = false;
          await connectNow();
          watchEngine.pid = now.pid;
          if (now.notice) { watchEngine.said = now.notice; showEngineNotice(now.notice); }
        } catch (e) { setConn(null, idleLabel()); HX.toast((isNew ? 'Could not make the session: ' : 'Could not open it: ') + e.message, 8000); }
        finally { watchEngine.busy = false; HX.mcp._starting = false; setTimeout(() => watchEngine(), 300); }
      };
      where.addEventListener('keydown', e => { if (e.key === 'Enter') go(!!enterNew); });   /* Enter: New on the no-session screen, Open on the failed one */
      attachPathInputHelpers(where, enterNew ? 'folder' : 'open');
      const browse = mkBtn('Browse…', '', async () => {
        const p = await HX.pickPath(enterNew ? 'folder' : 'open');
        if (p) where.value = enterNew ? (p.replace(/\/+$/, '') + '/My Song') : p;
        where.focus();
      });
      return { where, browse, go };
    };
    if (st.state === 'starting') {
      /* the engine is on its way (a New or Open is waiting for it): the same state as the top bar, and nothing to press but Look again */
      const nm = st.new ? st.new[1] : st.session ? st.session.split('/').pop() : '';
      title.textContent = 'Starting the engine' + (nm ? ' and ' + (st.new ? 'creating ' : 'opening ') + nm : '') + '…';
      body.textContent = 'Opening Studio automatically as soon as the engine is ready.';
      btns.replaceChildren(again, demo);
    } else if (st.connected && st.state === 'running') {
      /* the engine is up and the page is on its way in (after a reload): not "not running", which the top bar would contradict */
      title.textContent = 'Connecting to the engine…';
      body.textContent = 'Loading your session…';
      btns.replaceChildren(again, demo);
    } else if (st.binary && !(st.session || st.new)) {
      /* Simple, uncluttered Studio start screen: immediate New Project or Open Existing Session popup */
      title.textContent = 'HypnoDAW';
      body.replaceChildren(
        h('strong.noeng-tagline', null, 'Human-First AI Music Studio'),
        h('span.noeng-promise', null, 'AI molds around your human feel — your takes are never overwritten.'),
        h('span', null, 'Record, write, remix, mix and master in one app. Import a project from another DAW, open one you have, or start a new one.'));
      const importBtn = mkBtn('Import Project (.als / DAW)', 'primary.noeng-hero-btn', () => {
        HX.importProject('', false).catch((e) => HX.toast('Could not import: ' + e.message, 8000));
      });
      importBtn.id = 'btnIntroImport';
      const openBtn = mkBtn('Open Project', 'noeng-hero-btn', () => HX.openExistingSessionDialog());
      openBtn.id = 'btnIntroOpen';
      const newBtn = mkBtn('New Project', 'noeng-hero-btn', () => HX.startQuickNewProject());
      newBtn.id = 'btnIntroNew';
      const heroRow = h('div.noeng-hero', null, importBtn, openBtn, newBtn);
      const demoLink = mkBtn('Try Demo', 'noeng-sub-btn', () => HX.enterDemo());
      const tplLink = mkBtn('Templates…', 'noeng-sub-btn', () => {
        if (HX.templates && typeof HX.templates.open === 'function') HX.templates.open();
        else HX.openNewSetDialog();
      });
      const canLink = mkBtn('What can it do?', 'noeng-sub-btn', () => { if (typeof window.openWhatItCanDo === 'function') window.openWhatItCanDo(); });
      const subRow = h('div.noeng-sub-row', null, demoLink, tplLink, canLink);
      btns.replaceChildren(heroRow, subRow);
    } else if (st.binary && st.state === 'failed') {
      /* failed to start (e.g. session path moved or renamed): let the person open another session right here */
      title.textContent = 'Could not open session';
      body.textContent = 'Choose another session below or start a new project.';
      const { where, browse, go } = makePathControls(st.session || '~/Music/HypnoMix/My Song', false);
      btns.replaceChildren(where, browse, mkBtn('Open session', 'primary', () => go(false)), mkBtn('New Project', '', () => HX.startQuickNewProject()), mkBtn('Open Existing Session', '', () => HX.openExistingSessionDialog()), mkBtn('Start the engine', '', () => startAgain()), again, demo);
    } else if (st.binary) {
      title.textContent = 'The engine is not running';
      body.textContent = 'Start the engine, or open a new or existing project.';
      btns.replaceChildren(mkBtn('Start the engine', 'primary', () => startAgain()), mkBtn('New Project', '', () => HX.startQuickNewProject()), mkBtn('Open Existing Session', '', () => HX.openExistingSessionDialog()), demo);
    } else {
      const ad = st.addon || {};
      if (st.studio_supported === false || ad.supported === false || !ad.available) {
        title.textContent = 'HypnoDAW is not available for this computer yet';
        body.textContent = ad.message || 'HypnoDAW is coming later for this computer; HypnoMix (Plugin Suite and DAW companion) works with Live, REAPER or another DAW.';
        const standalone = mkBtn('Open HypnoMix', 'primary', () => { location.href = '/'; });
        btns.replaceChildren(standalone, again, demo);
      } else {
        title.textContent = 'Add HypnoDAW';
        const j = ad.job || {};
        const mb = (n) => Math.round((n || 0) / 1e6) + ' MB';
        const busyText = ad.busy
          ? ({ downloading: 'Downloading ' + mb(j.got) + ' of ' + mb(j.size) + '…', verifying: 'Checking fingerprint…', unpacking: 'Unpacking…', checking: 'Checking kit…' }[j.status] || 'Installing…')
          : '';
        body.textContent = busyText
          ? ('Installing HypnoDAW: ' + busyText)
          : ('Download the HypnoDAW audio engine once (' + (ad.size_text || 'about 27 MB') + ', separate GPLv2 program)' + (ad.beta ? ' — beta on this platform.' : '.'));
        if (ad.busy) {
          const pct = j.size ? Math.min(100, Math.round(100 * (j.got || 0) / j.size)) : 0;
          const prog = h('div', { style: { width: '100%', maxWidth: '320px', height: '6px', background: 'var(--line)', borderRadius: '4px', overflow: 'hidden' } },
            h('div', { style: { width: pct + '%', height: '100%', background: 'var(--acc)' } }));
          btns.replaceChildren(prog, demo);
          noEngPollTimer = setTimeout(() => { noEngPollTimer = null; noEngSig = ''; watchEngine(); }, 1200);
        } else {
          const add = mkBtn('Add HypnoDAW', 'primary', async () => {
            try {
              await HX.api.post('/api/setup/engine/install', {});
              HX.toast('Downloading HypnoDAW engine…', 6000);
              noEngSig = '';
              await watchEngine();
            } catch (e) { HX.toast(e.message, 6000); }
          });
          btns.replaceChildren(add, again, demo);
        }
      }
    }
    err.textContent = st.binary && !(st.session || st.new) ? '' : (st.error || '');   /* "no session yet" is what the screen already says */
  }
  /* the demo song, by explicit choice (never in place of a connected session) */
  HX.enterDemo = function () {
    if (HX.mcp.connected) return;
    HX.userMock = true; HX.engineLost = false; HX.dirty = false;
    HX.loadMock(); setMode('demo'); setConn(null, idleLabel());
    HX.$('#sessionName').textContent = S.session.name;
    /* Load demo song: in Simple Mode keep Devices & Library collapsed (AI-first); in Advanced Mode show AI + Devices */
    const simpleLayout = (HX.layoutMode && typeof HX.layoutMode.get === 'function')
      ? (HX.layoutMode.get() === 'simple')
      : (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.layoutMode === 'simple');
    S.ui.bottom = 'devices';
    if (S.ui.view !== 'record' && S.ui.view !== 'dj') {
      app.classList.remove('dock-min', 'as-clip-hide', 'as-view-hide');
      HX.prefs.set('dockMin', false);
      if (!simpleLayout) {
        app.classList.remove('bottom-min');
        HX.prefs.set('bottomMin', false);
      }
    }
    HX.emit('bottom');
    HX.syncPanelToggles();
    HX.toast('The demo song: made up, plays no sound, saves nothing', 3600);
  };
  /* the engine session is left (stopped, or the person went to the demo): the page drops it and says there is no engine */
  function leaveEngine(toDemo) {
    HX.mcp.disconnect(); HX.engineLost = false; HX.dirty = false;
    HX.loadMock();
    if (toDemo) { HX.userMock = true; setMode('demo'); } else { HX.userMock = false; noEngSig = ''; setMode('noengine'); renderNoEngine(HX.engineState); }
    setConn(null, idleLabel());
    HX.$('#sessionName').textContent = S.session.name;
  }
  function syncEngineIdentity(st) {
    if (!st) return;
    if (st.pid != null) HX.enginePid = st.pid;
    if (st.session) {
      HX.engineSessionPath = st.session;
      if (S.session) S.session.path = st.session;
    }
  }
  /* Connected: the page reads the session and drives the engine through the app (POST /mcp). */
  async function connectNow() {
    setConn('busy', 'Connecting…');
    HX.mcp._starting = false;                      // the app says the engine is up: calls go through again (a poll may have seen "starting")
    if (HX.api && HX.api.inApp && (!HX.enginePid || !HX.engineSessionPath)) {
      try {
        const st = HX.engineState || await HX.api.get('/api/daw/state');
        if (st) { HX.engineState = st; syncEngineIdentity(st); }
      } catch (_) {}
    } else if (HX.engineState) {
      syncEngineIdentity(HX.engineState);
    }
    await HX.mcp.connect();
    await HX.loadFromEngine();
    if (HX.engineSessionPath && S.session) S.session.path = HX.engineSessionPath;
    /* Hydrate live transport state (rolling, sample, recordEnabled, punch, loop) before polling starts
       so reloading the page mid-record never loses Rec state or stops a rolling engine. */
    if (HX.mcp && HX.mcp.has && HX.mcp.has('transport_get_state')) {
      try {
        const ts = await HX.mcp.call('transport_get_state', {}, { quiet: true });
        if (ts && S.session) {
          const sr = S.session.sampleRate || 48000;
          const beat = typeof ts.sample === 'number' ? HX.secToBeats(ts.sample / sr) : HX.T.stopBeat;
          if (typeof ts.recordEnabled === 'boolean') HX.T.rec = ts.recordEnabled;
          if (typeof ts.punchIn === 'boolean') HX.T.punchIn = ts.punchIn;
          if (typeof ts.punchOut === 'boolean') HX.T.punchOut = ts.punchOut;
          if (S.session.loop && typeof ts.playLoop === 'boolean') S.session.loop.on = ts.playLoop;
          if (ts.rolling) {
            HX.T.playing = true;
            HX.T.anchorBeat = beat;
            HX.T.anchorT = performance.now();
            HX.T.trim = 0;
          } else if (typeof ts.sample === 'number') {
            HX.T.playing = false;
            HX.T.stopBeat = beat;
            HX.T.anchorBeat = beat;
          }
          HX.emit('transport');
        }
      } catch (_) {}
    }
    HX.userMock = false; HX.dirty = false; dirtyAt = performance.now();
    setMode('engine');
    setConn('on', 'Engine'); HX.startPoll();
    if (HX.cues && HX.cues.kick) HX.cues.kick();
    HX.$('#sessionName').textContent = S.session.name;
    if (HX.refreshSnapshots) HX.refreshSnapshots().catch(() => {});
    HX.toast('Connected to ' + S.session.name);
    setTimeout(() => watchEngine(), 300);          // the app's own count of unsaved changes
  }
  HX.connectEngine = connectNow;
  const engLine = (st) => !st ? '' : ({ running: 'Engine running', attached: 'Attached to a HypnoDAW window', starting: 'Engine starting…',
    crashed: 'Engine stopped: starting it again', exited: 'Engine stopped unexpectedly', failed: 'Engine failed', stopped: 'Engine stopped' }[st.state] || st.state)
    + (st.session ? ' · ' + st.session.split('/').pop() : '') + (st.pid ? ' · pid ' + st.pid : '') + (st.url ? '\n' + st.url : '')
    + (st.backend ? '\nbackend: ' + st.backend : '') + (st.error ? '\n' + st.error : '') + (st.notice ? '\n' + st.notice : '');
  /* the engine ended without the app asking (or failed): the session stays on screen, never the demo song; Start opens it again */
  function engineLost(st) {
    HX.engineLost = true;
    HX.freezeTransport();                         // no engine, no playing: the clock stops where it was
    HX.mcp.disconnect();
    setConn('err', 'Start');
    HX.setEngineStatus('Engine stopped unexpectedly · ' + S.session.name + ' stays on screen (edits wait): press Start to open it again');
    HX.toast(HX.pluginHealth ? HX.pluginHealth.formatStoppedMessage(st) : 'The engine stopped unexpectedly: press Start (top right) to open the session again. Changes you had not saved may be lost with it, and the undo history is dropped when the session is read again.', 8000);
    HX.log('err', 'engine · ' + ((st && st.error) || 'stopped unexpectedly'));
  }
  HX.engineLostShown = engineLost;
  async function startAgain() {
    setConn('busy', 'Starting…');
    try {
      let st = await HX.api.post('/api/daw/start', {});
      for (let i = 0; !st.connected && st.state === 'starting' && i < 90; i++) {   /* already on its way (a New or Open is waiting for it): wait, up to 3 minutes */
        await new Promise((r) => setTimeout(r, 2000));
        st = await HX.api.get('/api/daw/state');
      }
      if (!st.connected) throw new Error(st.error || ('the engine is ' + st.state));
      HX.engineLost = false;
      await connectNow();
    } catch (e) { setConn('err', HX.engineLost ? 'Start' : idleLabel()); HX.toast('Could not start the engine: ' + e.message, 5000); }
  }
  HX.startAgain = startAgain;
  /* "~/Music/New Song" -> { folder: "~/Music", name: "New Song" }; a bare name ("Song") is a folder of the app's own choice
     (".") and "/Song" is the root: slicing at an index of -1 or 0 must not cut the name or lose the slash */
  HX.splitNewPath = function (text) {
    const v = String(text || '').trim().replace(/\/+$/, ''), i = v.lastIndexOf('/');
    return i < 0 ? { folder: '.', name: v } : { folder: i === 0 ? '/' : v.slice(0, i), name: v.slice(i + 1) };
  };
  /* 3-mode import options modal: Full Import & Rebuild vs Stems Only (Wet / Effected) vs Stems Only (Dry).
     Resolves to { mode, allowOutside } or null if cancelled. */
  HX.askImportMode = function (path, defaultAllowOutside) {
    const fileName = String(path || '').replace(/[\\/]+$/, '').split(/[\\/]/).pop() || 'project';
    const options = [
      {
        value: 'full',
        title: 'Full Import & Rebuild',
        desc: 'Recreate the Live Set / project as it is with all timeline clips, MIDI, warping, routing, automation, and plugins.',
      },
      {
        value: 'stems-wet',
        title: 'Stems Only — Wet / Effected (Plugins Active)',
        desc: 'Render and import full-length audio stems from bar 1 with active plugins, effects, faders, and panning printed.',
      },
      {
        value: 'stems-dry',
        title: 'Stems Only — Dry (No Effects)',
        desc: 'Render and import raw dry full-length audio stems from bar 1 with clip edits & warps kept and plugins bypassed.',
      },
    ];
    return new Promise((resolve) => {
      const before = document.activeElement;
      const ov = h('div.overlay.hx-confirm.hx-import-ov', {
        role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Import Project Options',
      });
      let currentMode = 'full';
      const radios = [];
      const cards = [];

      const syncSelected = () => {
        cards.forEach((c, i) => c.classList.toggle('is-selected', radios[i].checked));
      };

      options.forEach((opt, idx) => {
        const radio = h('input', {
          type: 'radio', name: 'hxImportMode', value: opt.value,
          onchange: () => { currentMode = opt.value; syncSelected(); },
        });
        if (idx === 0) radio.checked = true;
        radios.push(radio);
        const card = h('label.hx-import-card' + (idx === 0 ? '.is-selected' : ''), {
          onclick: () => {
            radio.checked = true;
            currentMode = opt.value;
            syncSelected();
          },
        },
          h('div.hx-import-card-head', null, radio, h('span.hx-import-card-title', null, opt.title)),
          h('div.hx-import-card-desc', null, opt.desc));
        cards.push(card);
      });

      const allowExtInput = h('input', { type: 'checkbox', 'aria-label': 'Also copy audio from outside the project folder' });
      allowExtInput.checked = !!defaultAllowOutside;
      const outsideChoice = h('label.hx-import-outside', null, allowExtInput, 'Also copy audio from outside the project folder');

      const cancelBtn = h('button.btn', { type: 'button' }, 'Cancel');
      const importBtn = h('button.btn.primary', { type: 'button' }, 'Import');

      const needPath = !String(path || '').trim();
      const pathInput = needPath ? h('input', {
        type: 'text', placeholder: 'Click to browse Finder, drop a .als/.logicx/.band/.rpp, or type path…',
        spellcheck: 'false', 'aria-label': 'Project file path',
      }) : null;
      const browseBtn = needPath ? h('button.btn.sm', {
        type: 'button',
        onclick: async () => {
          const p = await HX.pickPath('import');
          if (p && pathInput) { pathInput.value = p; pathInput.focus(); }
        },
      }, 'Browse Finder…') : null;
      const pathRow = needPath ? h('div.hx-path-row', null, pathInput, browseBtn) : null;
      const discList = needPath ? h('div.hx-disc-list', null, h('div.top-pop-empty', null, 'Scanning for Ableton / DAW projects…')) : null;
      const discBox = needPath ? h('div.hx-disc-box', null,
        h('div.hx-disc-head', null, h('span', null, 'Recent Ableton Sets on this Mac'), h('span', null, 'Click to select · Double-click to import')),
        discList) : null;
      const saveHint = h('div.hx-session-hint', null, 'Imported HypnoMix sessions are saved in a new folder beside your project (and appear in File → Recent & Existing Sets).');
      const errLine = needPath ? h('p.err') : null;

      const done = (res) => {
        ov.remove();
        document.removeEventListener('keydown', onKey, true);
        try { if (before && before.focus) before.focus(); } catch (e) {}
        resolve(res);
      };
      const submit = () => {
        const chosenPath = needPath ? String(pathInput.value || '').trim() : String(path || '').trim();
        if (!chosenPath) {
          if (errLine) errLine.textContent = 'Enter or choose a project file to import.';
          if (pathInput) pathInput.focus();
          return;
        }
        const checked = radios.find((r) => r.checked);
        done({ path: chosenPath, mode: checked ? checked.value : currentMode, allowOutside: !!allowExtInput.checked });
      };
      cancelBtn.onclick = () => done(null);
      importBtn.onclick = submit;

      const ring = () => [...ov.querySelectorAll('button, input, select, textarea, a[href], [tabindex]')]
        .filter((el) => !el.disabled && el.tabIndex >= 0 && !el.closest('[hidden]'));

      const onKey = (e) => {
        if (e.key === 'Escape') {
          e.stopPropagation(); e.preventDefault();
          done(null);
          return;
        }
        if (e.key === 'Tab') {
          e.stopPropagation(); e.preventDefault();
          const list = ring(), i = list.indexOf(document.activeElement);
          if (list.length) list[i < 0 ? (e.shiftKey ? list.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + list.length) % list.length].focus();
          return;
        }
        if (e.key === 'Enter') {
          e.stopPropagation(); e.preventDefault();
          if (document.activeElement === cancelBtn) done(null);
          else submit();
          return;
        }
        if (!e.metaKey && !e.ctrlKey) e.stopPropagation();
      };

      const dlg = h('div.confirm.hx-import-dlg', null,
        h('h3', null, 'Import Project'),
        needPath ? pathRow : h('div.hx-import-sub', null, fileName),
        discBox,
        h('div.hx-import-cards', null, ...cards),
        outsideChoice,
        saveHint,
        errLine,
        h('div.row.hx-import-actions', null, cancelBtn, importBtn));
      if (needPath && pathInput) attachPathInputHelpers(pathInput, 'import', { dropHost: dlg });
      if (needPath && discList && HX.api && HX.api.inApp) {
        HX.api.get('/api/daw/discover-imports').then((d) => {
          const items = (d && Array.isArray(d.projects)) ? d.projects : [];
          if (!discList.isConnected) return;
          if (!items.length) {
            discList.replaceChildren(h('div.top-pop-empty', null, 'No .als / .logicx / .band / .rpp projects found in ~/Music, ~/Desktop, or ~/Documents'));
            return;
          }
          const btns = [];
          discList.replaceChildren(...items.slice(0, 24).map((it) => {
            const folderShort = String(it.folder || '').split(/[\\/]/).slice(-2).join('/');
            const rowBtn = h('button.hx-disc-item', {
              type: 'button', title: it.path,
              onclick: () => {
                btns.forEach((b) => b.classList.remove('on'));
                rowBtn.classList.add('on');
                if (pathInput) pathInput.value = it.path;
              },
              ondblclick: () => {
                if (pathInput) pathInput.value = it.path;
                submit();
              },
            }, h('span.hx-disc-name', null, it.name), h('span.hx-disc-meta', null, (it.ext || '') + ' · ' + folderShort));
            btns.push(rowBtn);
            return rowBtn;
          }));
        }).catch(() => {
          if (discList.isConnected) discList.replaceChildren(h('div.top-pop-empty', null, 'Browse Finder or drop a project file above'));
        });
      } else if (discBox) {
        discBox.hidden = true;
      }
      ov.append(dlg);
      ov.addEventListener('pointerdown', (e) => { if (e.target === ov) done(null); });
      document.body.append(ov);
      document.addEventListener('keydown', onKey, true);
      (needPath && pathInput ? pathInput : importBtn).focus();
    });
  };
  /* another DAW's project (.als, .logicx, .band, .ptx, .dawproject, .rpp, .aaf, .mid) -> a NEW session beside it, then open
     it (asked first, like Open). The server runs it as a job (POST /api/daw/import, then GET ?job=); the project is
     only read. `allowOutside`: also copy audio the project points to outside its folder (left out by default).
     Resolves to the new session's path, or null. */
  /* Persistent live Import Progress bar with smooth incremental easing (never jumps abruptly) */
  const importProg = (() => {
    let box = null, titleEl = null, metaEl = null, detailEl = null, fillEl = null;
    let dispPct = 0, targetPct = 0, ceilPct = 10, lastElapsed = 0, smoothTimer = null, active = false;
    const fmtSec = (s) => {
      const n = Math.max(0, Math.floor(Number(s) || 0));
      const m = Math.floor(n / 60), r = n % 60;
      return m + ':' + String(r).padStart(2, '0');
    };
    const ensure = () => {
      if (box && box.isConnected) return box;
      titleEl = h('span.hx-import-prog-title');
      metaEl = h('span.hx-import-prog-meta');
      detailEl = h('div.hx-import-prog-detail');
      fillEl = h('div.hx-import-prog-fill');
      /* the card is the progress bar a screen reader reads ("Importing My Song, 42%"); the detail line under the
         title is its own polite status, so each new step is spoken once instead of every percent */
      detailEl.setAttribute('role', 'status');
      detailEl.setAttribute('aria-live', 'polite');
      box = h('div.hx-import-prog', { id: 'hxImportBar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': '1', 'aria-label': 'Importing project' },
        h('div.hx-import-prog-head', null, titleEl, metaEl),
        detailEl,
        h('div.hx-import-prog-track', { 'aria-hidden': 'true' }, fillEl));
      document.body.append(box);
      return box;
    };
    /* the "Welcome / setup" card (#su-banner, setup.js) lives in the same corner: the progress card sits above it
       instead of on top of it, and comes back down when that card is closed */
    const avoidBanner = () => {
      if (!box) return;
      const b = document.getElementById('su-banner');
      const r = b && !b.hidden && b.getBoundingClientRect ? b.getBoundingClientRect() : null;
      const lift = r && r.width > 0 && r.height > 0 ? Math.max(0, Math.round((window.innerHeight || 0) - r.top + 10)) : 0;
      const want = lift > 0 ? lift + 'px' : '';
      if (box.style.bottom !== want) box.style.bottom = want;
    };
    const renderBar = () => {
      if (!box || !active) return;
      const shown = Math.max(1, Math.min(99, Math.floor(dispPct)));
      fillEl.classList.remove('is-indet');
      fillEl.style.width = Math.max(1, Math.min(99, dispPct)).toFixed(2) + '%';
      const meta = shown + '% · ' + fmtSec(lastElapsed);
      if (metaEl.textContent !== meta) metaEl.textContent = meta;
      if (box.getAttribute('aria-valuenow') !== String(shown)) {
        box.setAttribute('aria-valuenow', String(shown));
        box.setAttribute('aria-valuetext', shown + ' percent');
      }
    };
    const startSmooth = () => {
      if (smoothTimer) return;
      smoothTimer = setInterval(() => {
        if (!active) { clearInterval(smoothTimer); smoothTimer = null; return; }
        if (dispPct < targetPct) {
          /* Glide smoothly toward targetPct (at most +0.6% per 150ms tick -> ~4%/sec max) */
          dispPct = Math.min(targetPct, dispPct + Math.max(0.2, Math.min(0.6, (targetPct - dispPct) * 0.2)));
        } else if (dispPct < ceilPct) {
          /* Gentle steady trickle while a single long clip is stretching */
          dispPct = Math.min(ceilPct, dispPct + 0.05);
        }
        renderBar();
      }, 150);
    };
    return {
      update(name, modeLabel, st) {
        ensure();
        if (!active) {
          dispPct = 1;
          targetPct = 2;
          ceilPct = 12;
          active = true;
          startSmooth();
        }
        box.hidden = false;
        const rawPct = (st && typeof st.pct === 'number' && Number.isFinite(st.pct)) ? Math.max(1, Math.min(99, st.pct)) : null;
        const total = (st && Number(st.total) > 0) ? Number(st.total) : 0;
        const stepWidth = total > 0 ? (100 / total) : 10;
        if (rawPct != null) {
          targetPct = Math.max(targetPct, rawPct);
          ceilPct = Math.min(98, Math.max(targetPct, targetPct + stepWidth * 0.8));
        } else {
          ceilPct = Math.max(ceilPct, 18);
        }
        lastElapsed = st && st.elapsed_s != null ? Number(st.elapsed_s) : lastElapsed;
        const title = 'Importing ' + (name || (st && st.name) || 'project');
        if (titleEl.textContent !== title) { titleEl.textContent = title; box.setAttribute('aria-label', title); }
        const detail = (st && st.detail) ? st.detail : ((modeLabel || 'Converting') + '… (original file is only read)');
        if (detailEl.textContent !== detail) detailEl.textContent = detail;
        box.classList.remove('is-waiting');
        avoidBanner();
        renderBar();
      },
      /* a progress check did not get through (the app was busy, a 502): the bar stays and says so */
      waiting(attempt, max) {
        if (!box || !active) return;
        box.classList.add('is-waiting');
        const msg = 'Still importing… checking progress again (' + attempt + ' of ' + max + ')';
        if (detailEl.textContent !== msg) detailEl.textContent = msg;
        avoidBanner();
      },
      hide() {
        active = false;
        if (smoothTimer) { clearInterval(smoothTimer); smoothTimer = null; }
        if (box) { box.hidden = true; box.classList.remove('is-waiting'); }
      },
    };
  })();

  let _activeImportWatch = null;
  /* One failed progress check (the app busy for a moment, an HTTP 502) used to hide the bar and report "Could not
     import" while the import went on. Up to this many checks in a row may fail before giving up; each is tried
     again after a slightly longer wait (1 s, 1.5 s, 2 s, 2.5 s, 3 s), and one good answer starts the count again. */
  const IMPORT_POLL_MAX_ERRORS = 5;
  HX._importPollMs = 1000;      /* tests shorten this */
  async function _watchImportJob(jobId, name, modeLabel, mode, initialSt) {
    if (_activeImportWatch) return _activeImportWatch;
    const run = (async () => {
      let st = initialSt || { state: 'running' };
      importProg.update(name, modeLabel, st);
      try {
        let errors = 0;
        for (let i = 0; st.state === 'running' && i < 7200; i++) {
          const base = Math.max(10, Number(HX._importPollMs) || 1000);
          await new Promise((ok) => setTimeout(ok, base * (1 + 0.5 * Math.min(errors, 4))));
          let next;
          try {
            next = await HX.api.get('/api/daw/import?job=' + encodeURIComponent(jobId));
            if (!next || typeof next !== 'object' || typeof next.state !== 'string') throw new Error('the app did not say how the import is going');
          } catch (err) {
            /* a plain refusal (the job is unknown, the request is wrong) will not get better by asking again */
            const code = err && Number(err.status);
            if (code >= 400 && code < 500 && code !== 408 && code !== 429) throw err;
            errors += 1;
            if (errors > IMPORT_POLL_MAX_ERRORS) {
              throw new Error('lost contact with the import after ' + errors + ' tries (' + (err && err.message ? err.message : err) + '). It may still be running: look in File → Import again in a moment.');
            }
            importProg.waiting(errors, IMPORT_POLL_MAX_ERRORS);
            continue;
          }
          errors = 0;
          st = next;
          if (st.state === 'running') importProg.update(name || st.name, modeLabel, st);
        }
      } finally {
        importProg.hide();
        _activeImportWatch = null;
      }
      if (st.state !== 'done') throw new Error(st.error || ('the import is ' + st.state));
      const finalName = name || st.name || 'project';
      HX.log('mcp', 'import · ' + st.summary);
      const open = await HX.dialog({ title: 'Imported ' + finalName, cancel: false,
        body: [st.summary + '.', 'The new session is ' + st.session + '. What was left out or changed, and what the file type could not carry (plug-ins, instruments, automation…), is listed in IMPORT-REPORT.md beside it.'],
        buttons: [{ label: 'Not now', value: false }, { label: 'Open it', value: true, focus: true }] });
      if (!open) return st.session;
      if (HX.drumKit && (mode || st.mode) === 'full') HX.drumKit.pending = true;      /* its drum tracks get the default kit once it is open (browser.js) */
      if (HX.api.inApp && HX.menuSession) await HX.menuSession({ op: 'open', path: st.session });
      return st.session;
    })();
    _activeImportWatch = run;
    return run;
  }

  /* On load, if an import is already running on the server, re-attach the live progress bar automatically */
  if (HX.api && HX.api.inApp) {
    setTimeout(() => {
      HX.api.get('/api/daw/import').then((st) => {
        if (st && st.state === 'running' && st.job) {
          const ml = st.mode === 'stems-wet' ? 'Wet Stems' : st.mode === 'stems-dry' ? 'Dry Stems' : 'Full Import & Rebuild';
          _watchImportJob(st.job, st.name || 'project', ml, st.mode || 'full', st).catch((e) => HX.toast('Could not import: ' + e.message, 8000));
        }
      }).catch(() => {});
    }, 600);
  }

  HX.importProject = async function (path, allowOutside, opts) {
    path = String(path || '').trim();
    let mode = (opts && opts.mode) ? String(opts.mode) : 'full';
    let ao = !!allowOutside;
    if (!(opts && opts.mode && opts.ask === false)) {
      const choice = await HX.askImportMode(path, allowOutside);
      if (!choice) return null;
      if (choice.path) path = String(choice.path).trim();
      mode = choice.mode || 'full';
      ao = !!choice.allowOutside;
    }
    if (!path) throw new Error('type or choose the project to import');
    const name = path.replace(/[\\/]+$/, '').split(/[\\/]/).pop();
    const modeLabel = mode === 'stems-wet' ? 'Wet Stems' : mode === 'stems-dry' ? 'Dry Stems' : 'Full Import & Rebuild';
    let job = await HX.api.post('/api/daw/import', { path, allow_outside: ao, mode });
    if (job && job.needs_choice && Array.isArray(job.existing) && job.existing.length) {
      /* already imported from this very file: offer the sessions that are there (with their fixes) before making another copy */
      const stamp = (t) => new Date((Number(t) || 0) * 1000).toLocaleString([], { year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', hour12: true });
      const picked = await new Promise((resolve) => {
        const rows = job.existing.map((e) => {
          const s = (e.sessions || [])[0];
          if (!s) return null;
          return h('div.hx-reimport-row', { style: 'display:flex;align-items:center;gap:10px;margin:6px 0' },
            h('span', { style: 'flex:1;min-width:0;overflow-wrap:anywhere' }, h('strong', null, s.name), h('br'), h('small', null, 'Last changed ' + stamp(s.mtime))),
            h('button.btn.primary', { type: 'button', onclick: () => { ov.remove(); resolve({ open: s.path }); } }, 'Open'));
        }).filter(Boolean);
        const again = h('button.btn', { type: 'button', onclick: () => { ov.remove(); resolve({ again: true }); } }, 'Import again');
        const cancel = h('button.btn', { type: 'button', onclick: () => { ov.remove(); resolve(null); } }, 'Cancel');
        const ov = h('div.overlay.hx-confirm', { role: 'alertdialog', 'aria-modal': 'true', 'aria-label': 'You\'ve already imported this project' },
          h('div.confirm', null,
            h('h3', null, 'You\'ve already imported this project'),
            h('div.confirm-body', null,
              h('p', null, name + ' was imported before. Open that session to carry on with your changes, or import it again to start fresh in a new folder.'),
              ...rows),
            h('div.row', null, cancel, again)));
        document.body.append(ov);
        ov.addEventListener('keydown', (e) => { if (e.key === 'Escape') { ov.remove(); resolve(null); } });
        cancel.focus();
      });
      if (!picked) return null;
      if (picked.open) {
        if (HX.menuSession) await HX.menuSession({ op: 'open', path: picked.open });
        return picked.open;
      }
      job = await HX.api.post('/api/daw/import', { path, allow_outside: ao, mode, reimport: true });
    }
    HX.toast('Importing ' + name + ' (' + modeLabel + ')…', 3500);
    return await _watchImportJob(job.job, name, modeLabel, mode, job);
  };
  {
    const btnFileImp = typeof HX.$ === 'function' ? HX.$('#btnFileImportProject') : (typeof document !== 'undefined' && document.querySelector ? document.querySelector('#btnFileImportProject') : null);
    if (btnFileImp) {
      btnFileImp.addEventListener('click', () => {
        if (typeof closeAllTopMenus === 'function') closeAllTopMenus(null);
        HX.importProject('', false).catch((e) => HX.toast('Could not import: ' + e.message, 8000));
      });
    }
  }
  /* Immediate loading screen while opening, creating, or restoring a project so the Start screen never looks frozen */
  let projLoadEl = null;
  HX.showProjectLoading = function (titleText, detailText) {
    if (!projLoadEl) {
      projLoadEl = h('div.hx-proj-loading#hxProjLoading', { role: 'status', 'aria-live': 'polite', 'aria-busy': 'true' },
        h('div.hx-proj-loading-card', null,
          h('div.hx-proj-loading-head', null,
            h('span.hx-proj-loading-spin', { 'aria-hidden': 'true' }),
            h('h3.hx-proj-loading-title#hxProjLoadTitle', null, '')),
          h('p.hx-proj-loading-sub#hxProjLoadSub', null, ''),
          h('div.hx-proj-loading-track', { 'aria-hidden': 'true' }, h('div.hx-proj-loading-bar'))));
      document.body.append(projLoadEl);
    }
    const tEl = projLoadEl.querySelector('#hxProjLoadTitle');
    const sEl = projLoadEl.querySelector('#hxProjLoadSub');
    if (tEl) tEl.textContent = titleText || 'Opening project…';
    if (sEl) sEl.textContent = detailText || 'Starting the audio engine and loading tracks…';
    projLoadEl.hidden = false;
  };
  HX.hideProjectLoading = function () {
    if (projLoadEl) projLoadEl.hidden = true;
  };

  /* the Mac app's File → New Session… / Open Session… / Import Project… (Hypnomix.swift calls this with what its file panel chose) */
  HX.menuSession = async function (req) {
    if (req && req.op === 'import') {
      try { await HX.importProject(req.path, req.allow_outside === '1'); } catch (e) { HX.toast('Could not import: ' + e.message, 8000); HX.log('err', 'import · ' + e.message); }
      return;
    }
    if (req && req.op === 'open' && IMPORT_PROJ_RE.test(String(req.path || '').trim())) {
      try { await HX.importProject(req.path, false); } catch (e) { HX.toast('Could not import: ' + e.message, 8000); HX.log('err', 'import · ' + e.message); }
      return;
    }
    if (!HX.api.inApp || !req || (req.op !== 'open' && req.op !== 'new' && req.op !== 'recover')) return;
    const isNew = req.op === 'new';
    const isRecover = req.op === 'recover';
    const labelName = isNew
      ? String(req.name || 'New Project')
      : String(req.path || '').split(/[\\/]/).filter(Boolean).pop().replace(/\.ardour$/i, '') || 'project';
    const what = isNew
      ? 'make the new session ' + req.name
      : (isRecover ? 'restore ' : 'open ') + labelName;
    const loadHeading = isNew ? ('Creating “' + labelName + '”…') : (isRecover ? ('Restoring “' + labelName + '”…') : ('Opening “' + labelName + '”…'));
    const endpoint = isNew ? '/api/daw/new' : (isRecover ? '/api/daw/recovery-restore' : '/api/daw/open');
    const payload = isNew
      ? { folder: req.folder, name: req.name }
      : (isRecover ? { path: req.path, kind: req.kind || '' } : { path: req.path });
    try {
      const st = await HX.guardedPost(endpoint, payload,
        'To ' + what + ', the engine closes ' + S.session.name + '.',
        { before: () => {
          watchEngine.busy = true; HX.mcp._starting = true;
          setConn('busy', isNew ? 'Making…' : (isRecover ? 'Restoring…' : 'Opening…'));
          HX.showProjectLoading(loadHeading, 'Starting audio engine and reading session tracks…');
        } });
      if (st == null) {                           // cancelled: nothing was touched
        if (watchEngine.busy) HX.mcp.connected ? setConn('on', 'Engine') : setConn(null, idleLabel());   /* the question came after "Opening…" */
        return;
      }
      if (!st.connected) throw new Error(st.error || ('the engine is ' + st.state));
      HX.showProjectLoading(loadHeading, 'Loading tracks, clips, and waveforms…');
      HX.mcp.disconnect();
      HX.engineLost = false; HX.userMock = false; HX.mcp._starting = false;
      await connectNow();
      watchEngine.pid = st.pid;
      if (st.notice) { watchEngine.said = st.notice; showEngineNotice(st.notice); }
    } catch (e) {
      const now = await HX.api.get('/api/daw/state').catch(() => null);
      if (now && now.connected && HX.mcp.connected) setConn('on', 'Engine');   /* refused before the engine was touched */
      else if (HX.mcp.connected) { HX.mcp.disconnect(); setConn('err', 'Start'); HX.engineLost = true; }
      else setConn(null, idleLabel());
      HX.toast('Could not ' + what + ': ' + e.message, 6000); HX.log('err', 'session · ' + e.message);
    } finally { watchEngine.busy = false; HX.mcp._starting = false; HX.hideProjectLoading(); }
  };
  /* One-click New Project: immediately creates a uniquely named Untitled session and opens it in Studio */
  HX.startQuickNewProject = async function (opts) {
    const o = opts || {};
    if (!HX.api || !HX.api.inApp) { HX.enterDemo(); return false; }
    if (HX.startQuickNewProject._busy) return false;
    HX.startQuickNewProject._busy = true;
    try {
      const payload = { auto_name: true, name: o.name || 'Untitled' };
      if (o.folder) payload.folder = o.folder;
      if (o.template) payload.template = o.template;
      const now = await HX.guardedPost('/api/daw/new', payload, 'Creating a new project closes the open session.', {
        before: () => {
          setConn('busy', 'Creating project…');
          watchEngine.busy = true;
          HX.mcp._starting = true;
          HX.showProjectLoading('Creating new project…', 'Starting audio engine and initializing tracks…');
        },
      });
      if (now == null) return false;
      if (!now.connected) throw new Error(now.error || ('the engine is ' + now.state));
      HX.showProjectLoading('Opening new project…', 'Loading workspace…');
      HX.mcp.disconnect();
      HX.engineLost = false; HX.userMock = false; HX.mcp._starting = false;
      await connectNow();
      watchEngine.pid = now.pid;
      if (now.notice) { watchEngine.said = now.notice; showEngineNotice(now.notice); }
      if (!o.silentToast) HX.toast('Created ' + (S.session && S.session.name || 'New Project'), 2400);
      return true;
    } catch (e) {
      const stNow = await HX.api.get('/api/daw/state').catch(() => null);
      if (stNow && stNow.connected && HX.mcp.connected) setConn('on', 'Engine');
      else if (HX.mcp.connected) { HX.mcp.disconnect(); setConn('err', 'Start'); HX.engineLost = true; }
      else setConn(null, idleLabel());
      HX.toast('Could not create project: ' + (e && e.message ? e.message : e), 8000);
      return false;
    } finally {
      HX.startQuickNewProject._busy = false;
      watchEngine.busy = false;
      HX.mcp._starting = false;
      HX.hideProjectLoading();
      setTimeout(() => watchEngine(), 300);
    }
  };

  /* Open Existing Session popup: Scan Local Projects | Select from File Browser | Drag & Drop */
  HX.openExistingSessionDialog = function () {
    return new Promise((resolve) => {
      const before = document.activeElement;
      const ov = h('div.overlay.hx-open-ov', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Open Existing Session' });
      let closed = false;
      const finish = (val) => {
        if (closed) return;
        closed = true;
        if (HX._openModalDropHandler === onDropPaths) HX._openModalDropHandler = null;
        ov.remove();
        document.removeEventListener('keydown', onKey, true);
        try { if (before && before.focus) before.focus(); } catch (e) {}
        resolve(val);
      };

      const openOrImportPath = async (rawPath) => {
        const p = String(rawPath || '').trim();
        if (!p) return;
        finish(p);
        if (IMPORT_PROJ_RE.test(p)) {
          await HX.importProject(p, false).catch((e) => HX.toast('Could not import: ' + e.message, 8000));
          return;
        }
        if (AUDIO_DROP_RE.test(p)) {
          await HX.onNativeFileDrop([p]);
          return;
        }
        await HX.menuSession({ op: 'open', path: p });
      };

      const onDropPaths = async (paths) => {
        const list = Array.isArray(paths) ? paths : (paths ? [paths] : []);
        const first = String(list[0] || '').trim();
        if (!first) return false;
        if (list.every((it) => AUDIO_DROP_RE.test(String(it || '')))) {
          finish(first);
          await HX.onNativeFileDrop(list);
          return true;
        }
        await openOrImportPath(first);
        return true;
      };
      HX._openModalDropHandler = onDropPaths;

      const statusLine = h('div.hx-open-status', null, 'Recent sessions & compatible DAW projects (.ardour, .als, .logicx, .band, .rpp, .dawproject, .mid)');
      const filterIn = h('input.hx-open-filter', { type: 'search', placeholder: 'Filter projects…', 'aria-label': 'Filter projects', hidden: true });
      const listEl = h('div.hx-open-list', { id: 'hxOpenProjList', role: 'list' }, h('div.hx-open-empty', null, 'Click Scan Local Projects to find DAW sessions on this computer, or browse / drop a file below.'));

      let allItems = [];
      const badgeFor = (it) => {
        if (it.is_studio || /\.ardour$/i.test(it.path || '') || it.ext === '.ardour') return 'Studio';
        if (it.daw) return it.daw;
        const m = String(it.path || '').match(/\.([a-z0-9]+)$/i);
        return m ? ('.' + m[1].toLowerCase()) : 'Session';
      };
      const renderList = () => {
        const q = String(filterIn.value || '').trim().toLowerCase();
        const shown = q
          ? allItems.filter((it) => (it.name + ' ' + it.path + ' ' + badgeFor(it)).toLowerCase().includes(q))
          : allItems;
        filterIn.hidden = allItems.length < 4;
        if (!shown.length) {
          listEl.replaceChildren(h('div.hx-open-empty', null, allItems.length ? 'No matching projects.' : 'No local DAW projects found yet.'));
          return;
        }
        listEl.replaceChildren(...shown.slice(0, 80).map((it) => {
          const isStudio = it.is_studio || /\.ardour$/i.test(it.path || '') || it.ext === '.ardour';
          const folderShort = String(it.folder || it.path || '').split(/[\\/]/).slice(-3, -1).join('/') || '';
          return h('div.hx-open-row', { role: 'listitem' },
            h('button.hx-open-item', {
              type: 'button',
              title: it.path,
              onclick: () => openOrImportPath(it.path),
            },
            h('span.hx-open-item-main', null,
              h('span.hx-open-item-name', null, it.name || it.path.split(/[\\/]/).pop()),
              folderShort ? h('span.hx-open-item-dir', null, folderShort) : null),
            h('span.hx-open-badge' + (isStudio ? '.studio' : ''), null, badgeFor(it))));
        }));
      };
      filterIn.addEventListener('input', renderList);

      const mergeProjects = (recentArr, scannedArr) => {
        const seen = new Map();
        const add = (it, isStudio) => {
          if (!it || !it.path) return;
          const key = String(it.path).replace(/[\\/]+$/, '');
          if (!seen.has(key)) seen.set(key, Object.assign({}, it, { is_studio: isStudio || /\.ardour$/i.test(key) }));
        };
        (Array.isArray(recentArr) ? recentArr : []).forEach((it) => add(it, true));
        (Array.isArray(scannedArr) ? scannedArr : []).forEach((it) => add(it, it.ext === '.ardour'));
        allItems = [...seen.values()].sort((a, b) => (Number(b.mtime) || 0) - (Number(a.mtime) || 0));
        renderList();
      };

      const scanBtn = h('button.btn.primary', {
        type: 'button',
        id: 'btnScanLocalProjects',
        onclick: async () => {
          if (!HX.api || !HX.api.inApp) { HX.toast('Scanning needs HypnoDAW: open the song there'); return; }
          scanBtn.disabled = true;
          scanBtn.textContent = 'Scanning…';
          statusLine.textContent = 'Scanning ~/Music, ~/Desktop, ~/Documents, and ~/Downloads for compatible DAW sessions…';
          try {
            const [rec, ext] = await Promise.all([
              HX.api.get('/api/daw/recent').catch(() => null),
              HX.api.post('/api/daw/external-projects', { action: 'scan', include_studio: true }).catch(() => null),
            ]);
            const recItems = (rec && Array.isArray(rec.recent)) ? rec.recent : [];
            const scanItems = (ext && Array.isArray(ext.projects)) ? ext.projects : ((rec && Array.isArray(rec.ableton_projects)) ? rec.ableton_projects : []);
            mergeProjects(recItems, scanItems);
            statusLine.textContent = allItems.length
              ? ('Found ' + allItems.length + ' compatible project' + (allItems.length === 1 ? '' : 's') + '. Click any project to open or import.')
              : 'No compatible projects found in default folders. Use Browse Files… or drag a file below.';
          } catch (e) {
            statusLine.textContent = 'Scan failed: ' + (e && e.message ? e.message : e);
          } finally {
            scanBtn.disabled = false;
            scanBtn.textContent = 'Scan Local Projects';
          }
        },
      }, 'Scan Local Projects');

      const fileFallback = h('input', {
        type: 'file',
        hidden: true,
        onchange: async () => {
          const files = fileFallback.files ? Array.from(fileFallback.files) : [];
          if (!files.length) return;
          const first = files[0];
          if (first.path) { await openOrImportPath(first.path); return; }
          if (files.every((f) => AUDIO_DROP_RE.test(f.name || ''))) {
            finish(first.name);
            if ((!HX.mcp || !HX.mcp.connected) && HX.engineState && HX.engineState.binary) {
              const ok = await HX.startQuickNewProject({ silentToast: true });
              if (!ok) return;
            }
            if (typeof HX.importAudioFiles === 'function') await HX.importAudioFiles(files, { beat: 0 });
            return;
          }
          HX.toast('In a web browser, use Browse Files in the HypnoMix desktop app or paste the project path below.', 6000);
        },
      });

      const browseBtn = h('button.btn', {
        type: 'button',
        id: 'btnBrowseSessionFile',
        onclick: async () => {
          const p = await HX.pickPath('open');
          if (p) { await openOrImportPath(p); return; }
          if (!HX.api || !HX.api.inApp) fileFallback.click();
        },
      }, 'Browse Files…');

      const dropZone = h('div.hx-open-drop', { id: 'hxOpenDropZone', tabindex: '0', role: 'button', 'aria-label': 'Drop a project or audio file here, or click to browse' },
        h('div.hx-open-drop-title', null, 'Drag & drop a project or audio file here'),
        h('div.hx-open-drop-sub', null, '.ardour · .als · .logicx · .band · .rpp · .dawproject · .mid · any audio file'));
      dropZone.addEventListener('click', () => browseBtn.click());
      dropZone.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); browseBtn.click(); } });
      dropZone.addEventListener('dragover', (ev) => {
        if (!ev.dataTransfer) return;
        ev.preventDefault();
        ev.stopPropagation();
        ev.dataTransfer.dropEffect = 'copy';
        dropZone.classList.add('over');
      });
      dropZone.addEventListener('dragleave', () => dropZone.classList.remove('over'));
      dropZone.addEventListener('drop', async (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        dropZone.classList.remove('over');
        const p = extractDroppedPath(ev);
        if (p) { await openOrImportPath(p); return; }
        const files = ev.dataTransfer && ev.dataTransfer.files ? Array.from(ev.dataTransfer.files) : [];
        if (files.length && files.every((f) => AUDIO_DROP_RE.test(f.name || ''))) {
          finish(files[0].name);
          if ((!HX.mcp || !HX.mcp.connected) && HX.engineState && HX.engineState.binary) {
            const ok = await HX.startQuickNewProject({ silentToast: true });
            if (!ok) return;
          }
          if (typeof HX.importAudioFiles === 'function') await HX.importAudioFiles(files, { beat: 0 });
          return;
        }
        if (files.length) HX.toast('Click Browse Files… to open ' + files[0].name, 5000);
      });

      const cancelBtn = h('button.btn', { type: 'button', onclick: () => finish(null) }, 'Cancel');
      const dlg = h('div.confirm.hx-open-dlg', null,
        h('h3', null, 'Open Existing Session'),
        h('div.hx-open-actions', null, scanBtn, browseBtn, fileFallback),
        dropZone,
        statusLine,
        filterIn,
        listEl,
        h('div.row.hx-open-foot', null, cancelBtn));

      const onKey = (e) => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(null); return; }
        if (e.key === 'Tab') {
          const focusables = [...dlg.querySelectorAll('button:not([disabled]), input:not([hidden]):not([disabled]), [tabindex="0"]')].filter((el) => !el.hidden);
          if (!focusables.length) return;
          const first = focusables[0], last = focusables[focusables.length - 1];
          if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
          else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        }
      };
      ov.append(dlg);
      ov.addEventListener('pointerdown', (e) => { if (e.target === ov) finish(null); });
      document.body.append(ov);
      document.addEventListener('keydown', onKey, true);
      scanBtn.focus();

      /* Pre-load recent HypnoDAW sessions immediately so returning users can open in 1 click */
      if (HX.api && HX.api.inApp) {
        HX.api.get('/api/daw/recent').then((rec) => {
          if (closed || !rec) return;
          const recItems = Array.isArray(rec.recent) ? rec.recent : [];
          const discItems = Array.isArray(rec.ableton_projects) ? rec.ableton_projects : [];
          if (recItems.length || discItems.length) {
            mergeProjects(recItems, discItems);
            statusLine.textContent = 'Recent & detected projects (click Scan Local Projects to search deeper):';
          }
        }).catch(() => {});
      }
    });
  };

  /* Open New Set / Open Set dialogs with ~/Music/HypnoMix default, Finder Browse, and drag-and-drop */
  HX.openNewSetDialog = async function () {
    const nameIn = h('input', { type: 'text', value: 'My Song', placeholder: 'Session name', spellcheck: 'false', 'aria-label': 'New session name' });
    const folderIn = h('input', { type: 'text', value: '~/Music/HypnoMix', placeholder: '~/Music/HypnoMix', spellcheck: 'false', 'aria-label': 'Parent folder' });
    attachPathInputHelpers(folderIn, 'folder');
    const browseFolder = h('button.btn.sm', {
      type: 'button',
      onclick: async () => {
        const p = await HX.pickPath('folder');
        if (p) folderIn.value = p;
        folderIn.focus();
      },
    }, 'Browse…');
    const ok = await HX.dialog({
      title: 'New Set…',
      cancel: null,
      body: [
        'Create a new HypnoDAW session (saved in ~/Music/HypnoMix/ by default).',
        h('div.hx-session-hint', null, 'Session Name:'),
        nameIn,
        h('div.hx-session-hint', null, 'Folder:'),
        h('div.hx-path-row', null, folderIn, browseFolder),
      ],
      buttons: [{ label: 'Cancel', value: null }, { label: 'Create Set', value: 'create', kind: 'primary', focus: true }],
    });
    if (ok !== 'create') return false;
    const nm = String(nameIn.value || '').trim();
    const fld = String(folderIn.value || '').trim() || '~/Music/HypnoMix';
    if (!nm) { HX.toast('Enter a session name first'); return false; }
    await HX.menuSession({ op: 'new', folder: fld, name: nm });
    return true;
  };
  HX.openOpenSetDialog = async function () {
    return !!(await HX.openExistingSessionDialog());
  };

  /* Open playable AI EDM Demo Song (in engine via /api/daw/demo-session when available, else WebAudio offline) */
  HX.openEdmDemoSession = async function () {
    closePop();
    const hasApp = !!(HX.api && HX.api.inApp);
    if (hasApp) {
      try {
        const st = await HX.guardedPost('/api/daw/demo-session', {}, 'Opening the AI EDM Demo Session closes the current session.', {
          before: () => { watchEngine.busy = true; HX.mcp._starting = true; setConn('busy', 'Opening EDM Demo…'); },
        });
        if (st == null) return null;
        if (st.connected) {
          HX.mcp.disconnect();
          HX.engineLost = false; HX.userMock = false; HX.mcp._starting = false;
          await connectNow();
          watchEngine.pid = st.pid;
          HX.toast('Opened AI EDM Demo Session (128 BPM)');
          return st;
        }
      } catch (e) {
        if (!/unavailable|not found|offline|no engine/i.test(String(e && e.message || ''))) {
          HX.toast('Could not open EDM Demo in engine: ' + e.message + ' — loading WebAudio offline demo', 4800);
        }
      } finally {
        watchEngine.busy = false;
        HX.mcp._starting = false;
      }
    }
    try { if (HX.mcp.connected) await HX.mcp.stop(); } catch (e) {}
    HX.mcp.disconnect();
    HX.engineLost = false; HX.userMock = true; HX.dirty = false;
    if (typeof HX.loadEdmBangerDemo === 'function') HX.loadEdmBangerDemo();
    else HX.loadMock();
    setMode('demo'); setConn(null, idleLabel());
    HX.$('#sessionName').textContent = S.session.name;
    HX.toast('Loaded playable AI EDM Demo Song (press Space to play)', 4000);
    return null;
  };

  /* Clean end-to-end Audio Engine restart (closes popovers, clears old MCP connection before connectNow) */
  HX.restartEngine = async function () {
    closePop();
    const prevConnected = !!HX.mcp.connected;
    const restoreBadge = () => {
      if (HX.mcp.connected) setConn('on', 'Engine');
      else if (HX.engineLost) setConn('err', 'Start');
      else setConn(null, idleLabel());
    };
    try {
      const st = await HX.guardedPost('/api/daw/restart', {}, 'Restarting the engine closes the open session; it opens again from its saved file.', {
        before: () => {
          watchEngine.busy = true;
          HX.mcp._starting = true;
          setConn('busy', 'Restarting…');
        },
      });
      if (st == null) {
        restoreBadge();
        return null;
      }
      if (!st.connected) throw new Error(st.error || ('the engine is ' + st.state));
      HX.mcp.disconnect();
      HX.engineLost = false;
      HX.userMock = false;
      HX.mcp._starting = false;
      await connectNow();
      watchEngine.pid = st.pid;
      setConn('on', 'Engine');
      if (st.notice) { watchEngine.said = st.notice; showEngineNotice(st.notice); }
      HX.toast('Audio engine restarted');
      return st;
    } catch (e) {
      const now = await HX.api.get('/api/daw/state').catch(() => null);
      if (now && now.connected && prevConnected && HX.mcp.connected) setConn('on', 'Engine');
      else if (HX.mcp.connected) { HX.mcp.disconnect(); setConn('err', 'Start'); HX.engineLost = true; }
      else setConn('err', HX.engineLost ? 'Start' : idleLabel());
      HX.toast('Could not restart engine: ' + e.message, 6000);
      HX.log('err', 'restart · ' + e.message);
      return null;
    } finally {
      watchEngine.busy = false;
      HX.mcp._starting = false;
    }
  };

  /* from the engine's session to the playable AI EDM demo song: asked first */
  async function showDemoInstead() {
    closePop();
    const hasEngineApp = !!(HX.api.inApp && HX.engineState && HX.engineState.binary);
    const choice = await HX.dialog({
      title: 'Open AI EDM Demo Song?',
      cancel: null,
      body: [
        'This page can open the playable AI EDM Demo Song (128 BPM — real synth, bass, drums & drops).',
        hasEngineApp
          ? 'Open in the HypnoDAW engine for full DSP & mixing, or load the instant WebAudio offline demo.'
          : 'Plays real audio via WebAudio right in Studio.',
      ],
      buttons: [
        { label: 'Cancel', value: false, focus: true },
        ...(hasEngineApp ? [{ label: 'WebAudio Offline Demo', value: 'offline' }] : []),
        { label: hasEngineApp ? 'Open AI EDM Demo Session' : 'Open AI EDM Demo Song', value: 'edm', kind: 'primary' },
      ],
    });
    if (!choice) return;
    if (choice === 'edm' && hasEngineApp) {
      await HX.openEdmDemoSession();
      return;
    }
    try { await HX.mcp.stop(); } catch (e) {}
    if (typeof HX.loadEdmBangerDemo === 'function') {
      HX.mcp.disconnect(); HX.engineLost = false; HX.userMock = true; HX.dirty = false;
      HX.loadEdmBangerDemo();
      setMode('demo'); setConn(null, idleLabel());
      HX.$('#sessionName').textContent = S.session.name;
      HX.toast('Loaded playable AI EDM Demo Song (press Space to play)', 4200);
    } else {
      leaveEngine(true);
      HX.toast('Showing the demo song: Connect (top right) brings the engine’s session back');
    }
  }
  HX.showDemo = showDemoInstead;                       /* the tours offer it when a tour needs regions and the session has none */
  /* the engine panel: Stop, Restart, Open and New close the open session, so they ask about unsaved changes first */
  async function stopEngine() {
    try {
      return await HX.guardedPost('/api/daw/stop', {}, 'Stopping the engine closes the open session.',
        { before: () => { watchEngine.busy = true; }, after: () => leaveEngine(false) });
    } finally { watchEngine.busy = false; }
  }
  btnC.addEventListener('click', async () => {
    if (HX.engineLost && HX.api.inApp) return startAgain();
    closePop();
    const connected = HX.mcp.connected;
    const r = btnC.getBoundingClientRect();
    const err = h('p.err');
    const stEl = h('pre.eng', null, HX.api.inApp ? 'Asking the app…' : 'Opened outside the HypnoDAW app: only the demo song.');
    const go = h('button.btn.primary', { type: 'button' }, 'Connect');
    const sess = h('input', { placeholder: 'Click to browse Finder, drop .ardour/.als, or type path…', spellcheck: 'false', 'aria-label': 'Session or project path' });
    const browseSess = h('button.btn', {
      type: 'button',
      'data-info': 'Browse Finder for a session (.ardour) or project file',
      onclick: async () => {
        const p = await HX.pickPath('open');
        if (p) sess.value = p;
        sess.focus();
      },
    }, 'Browse…');
    const sessRow = HX.api.inApp ? sess : null;
    const btn = (label, fn, info) => h('button.btn', { type: 'button', onclick: () => act(fn), 'data-info': info }, label);
    const act = async (fn) => {
      err.textContent = '';
      try {
        const st = await fn();
        if (st == null) return;
        stEl.textContent = engLine(st);
        if (st && st.connected) {
          watchEngine.pid = st.pid;
          await attempt();
        }
      } catch (e) { err.textContent = e.message; }
    };
    const panelGuarded = (post, busyLabel) => async () => {   /* post(before): the guarded call, given the hook that shows the state at once */
      let pollId = null;
      const startPoll = () => {
        watchEngine.busy = true;
        HX.mcp._starting = true;
        setConn('busy', busyLabel);
        stEl.textContent = busyLabel;
        pollId = setInterval(async () => {
          try {
            const cur = await HX.api.get('/api/daw/state');
            if (cur && pop && pop.stEl) pop.stEl.textContent = cur.state === 'starting' ? busyLabel + '\n' + engLine(cur) : engLine(cur);
            if (cur && cur.connected) { clearInterval(pollId); pollId = null; }
          } catch (e) {}
        }, 1000);
      };
      try {
        const st = await post(startPoll);
        if (st && st.pid) watchEngine.pid = st.pid;
        return st;
      } finally {
        if (pollId) clearInterval(pollId);
        watchEngine.busy = false;
        HX.mcp._starting = false;
      }
    };
    const logEl = h('pre.eng.eng-log', { hidden: true, 'aria-label': 'Engine log' });
    const viewLogBtn = HX.api.inApp ? h('button.btn', {
      type: 'button',
      'data-info': 'Show or hide the engine log (read-only)',
      onclick: async () => {
        if (!logEl.hidden) { logEl.hidden = true; return; }
        logEl.textContent = 'Loading log…';
        logEl.hidden = false;
        try {
          const cur = await HX.api.get('/api/daw/state');
          logEl.textContent = (cur && cur.log && cur.log.length) ? cur.log.join('\n') : '(no engine log yet)';
        } catch (e) { logEl.textContent = 'Could not read log: ' + e.message; }
      }
    }, 'View log') : null;
    const outside = h('input', { type: 'checkbox', 'aria-label': 'Also copy audio from outside the project' });
    const outsideRow = HX.api.inApp ? h('label.row.left', { title: 'Import: also copy audio the project points to outside its own folder (left out and listed in the report otherwise)' },
      outside, ' Import: also copy audio from outside the project') : null;
    const ctl = HX.api.inApp ? h('div.row.left', null,
      btn('Start', () => HX.api.post('/api/daw/start', {}).then((st) => { if (st.connected) HX.engineLost = false; else if (st.state === 'stopped' && st.error) throw new Error(st.error); return st; }), 'Start the HypnoDAW engine (or use a HypnoDAW window that is already running)'),
      btn('Restart', () => HX.restartEngine(), 'Stop the engine and start it again on the same session'),
      btn('Stop', stopEngine, 'Stop the engine the app started (a HypnoDAW window is only let go of)'),
      btn('Open', () => panelGuarded((before) => HX.guardedPost('/api/daw/open', { path: sess.value.trim() }, 'Opening another session closes this one.', { before }), 'Opening…')(), 'Open this session in the engine'),
      btn('New', () => { const f = HX.splitNewPath(sess.value); return panelGuarded((before) => HX.guardedPost('/api/daw/new', f, 'Making a new session closes this one.', { before }), 'Making…')(); }, 'Make a new session: type the folder and the new name, e.g. ~/Music/HypnoMix/New Song'),
      btn('Import project…', () => { const ao = outside.checked; closePop(); HX.importProject(sess.value, ao).catch((e) => HX.toast('Could not import: ' + e.message, 8000)); return null; }, 'Import a project from another DAW (.als, .logicx, .band, .dawproject, .rpp, .mid; .ptx and .aaf with the HypnoDAW add-on) as a new session beside it, or beside its folder'),
      browseSess,
      ...((HX.batchd && typeof HX.batchd.templateButtons === 'function' && HX.batchd.templateButtons(sess, act, closePop)) || [])) : null;
    const startBtn = HX.api.inApp ? ctl.firstChild : null;
    const updateRow = h('div.row.left', { hidden: true, style: { marginTop: '6px' } });
    popReturn = document.activeElement || btnC;
    pop = h('div.connect-pop', { role: 'dialog', 'aria-label': 'The HypnoDAW engine', style: { top: r.bottom + 6 + 'px', left: Math.min(Math.max(8, r.left), Math.max(8, innerWidth - 328)) + 'px' } },
      h('b', { style: { color: 'var(--tx0)' } }, 'The HypnoDAW engine'),
      h('p', null, 'HypnoDAW runs its audio engine locally and passes this page’s calls to it (POST /mcp).'),
      stEl, updateRow, logEl, sessRow, ctl, outsideRow, err,
      h('div.row', null, viewLogBtn, h('button.btn', { type: 'button', onclick: () => closePop(true) }, 'Close'),
        connected ? h('button.btn', { type: 'button', onclick: showDemoInstead, 'data-info': 'Switch to the playable AI EDM Demo Song (asks first)' }, 'Show the demo song') : null,
        connected ? null : go));
    if (HX.api.inApp) attachPathInputHelpers(sess, 'open', { dropHost: pop });
    document.body.append(pop);
    /* If opened from a footer pill near the bottom of the viewport, flip popover above the button so it is never off-screen */
    const popH = pop.offsetHeight || 280;
    if (r.bottom + 6 + popH > innerHeight - 8) {
      pop.style.top = Math.max(8, r.top - popH - 6) + 'px';
    }
    pop.stEl = stEl;
    const first = focusables(pop)[0];
    if (first) first.focus();
    const attempt = async () => {
      err.textContent = '';
      try { await connectNow(); closePop(true); }
      catch (e) { HX.mcp.disconnect(); setConn('err', idleLabel()); err.textContent = e.message; HX.log('err', 'connect · ' + e.message); }
    };
    go.addEventListener('click', attempt);
    sess.addEventListener('keydown', (e) => { if (e.key === 'Tab') return; e.stopPropagation(); if (e.key === 'Escape') closePop(true); });   // Tab goes on to the page's trap, once
    const NOSESS = 'No session is open yet: type a folder and name above and press New, or a session path and Open.';
    if (HX.api.inApp) HX.api.get('/api/daw/state').then((st) => {
      stEl.textContent = engLine(st);
      if (st.addon && st.addon.needs_update && st.addon.available) {
        updateRow.hidden = false;
        const updBtn = h('button.btn.primary', {
          type: 'button',
          'data-info': st.addon.message || ('Download and install HypnoDAW engine ' + st.addon.version),
          onclick: async () => {
            updBtn.disabled = true;
            updBtn.textContent = 'Updating to ' + st.addon.version + '…';
            err.textContent = '';
            try {
              await HX.api.post('/api/setup/engine/install', {});
              HX.toast('Downloading HypnoDAW engine ' + st.addon.version + '…', 6000);
              let pollBusy = false;
              let polls = 0;
              const poll = setInterval(async () => {
                if (!updBtn.isConnected) { clearInterval(poll); return; }
                if (pollBusy) return;
                pollBusy = true;
                polls++;
                try {
                  const s2 = await HX.api.get('/api/daw/state');
                  const j = s2 && s2.addon && s2.addon.job;
                  if (j && j.status === 'done') {
                    clearInterval(poll);
                    updBtn.textContent = 'Updated to ' + st.addon.version + ' — Click Restart';
                    HX.toast('Engine ' + st.addon.version + ' installed! Click Restart to switch to it.', 8000);
                  } else if (j && j.status === 'error') {
                    clearInterval(poll);
                    updBtn.disabled = false;
                    updBtn.textContent = 'Retry Update to ' + st.addon.version;
                    err.textContent = j.error || 'Engine update failed';
                  } else if (!j || polls > 250) {
                    clearInterval(poll);
                    updBtn.disabled = false;
                    updBtn.textContent = 'Retry Update to ' + st.addon.version;
                    err.textContent = !j ? 'Engine update status was reset; please retry.' : 'Engine update timed out.';
                  }
                } catch (_) {
                  if (polls > 250) { clearInterval(poll); updBtn.disabled = false; }
                } finally {
                  pollBusy = false;
                }
              }, 1200);
            } catch (e) {
              updBtn.disabled = false;
              updBtn.textContent = 'Update Engine to ' + st.addon.version;
              err.textContent = e.message;
            }
          },
        }, 'Update Engine to ' + st.addon.version + (st.addon.size_text ? ' (' + st.addon.size_text + ')' : ''));
        updateRow.replaceChildren(updBtn);
        const nh = pop.offsetHeight || 280;
        if (r.bottom + 6 + nh > innerHeight - 8) pop.style.top = Math.max(8, r.top - nh - 6) + 'px';
      }
      if (st.binary && !(st.session || st.new) && !st.connected) {     /* the engine starts with a session: Start and Connect can only fail */
        for (const b of [startBtn, go]) if (b) { b.disabled = true; b.title = NOSESS; b.dataset.info = NOSESS; }
        err.textContent = NOSESS;
      }
    }).catch((e) => { stEl.textContent = e.message; });
  });

  /* ── Crash Autosave & Recovery ── */
  let autosaveSec = 60, lastAutosaveRunAt = 0, autosaveBusy = false, recoveryPromptKey = '', recoveryBannerActive = false, autosaveNoticeActive = false;
  HX.getAutosaveIntervalSec = () => autosaveSec;
  HX.setAutosaveIntervalSec = async function (sec) {
    const val = Math.max(0, Math.min(3600, Number(sec) || 0));
    autosaveSec = val;
    if (HX.api && HX.api.inApp) {
      try {
        await HX.api.post('/api/daw/autosave', { action: 'config', interval_sec: val });
      } catch (e) {}
    }
    HX.toast(val > 0 ? ('Crash autosave: every ' + (val < 60 ? val + 's' : (val / 60) + ' min')) : 'Crash autosave: Off', 2200);
  };
  function showAutosaveHint(saved) {
    const el = HX.$('#selStatus');
    if (saved && el) {
      const prev = el.textContent;
      el.textContent = 'Autosaved';
      setTimeout(() => { if (el.textContent === 'Autosaved') el.textContent = prev; }, 2500);
    }
  }
  /* an engine with no way to save the current state aside: say so once, quietly, and never show an "Autosaved" time */
  function showAutosaveUnavailable(why) {
    if (autosaveNoticeActive || recoveryBannerActive) return;
    autosaveNoticeActive = true;
    showEngineNotice(why ? 'Autosave cannot save your song. ' + why : 'Autosave is not available with this engine version. Save often.');
  }
  HX.on('saved', () => { autosaveNoticeActive = false; });   /* the banner goes on Save; it comes back with the next edit's tick */
  async function maybeRunAutosave() {
    if (!HX.api.inApp || autosaveSec <= 0 || autosaveBusy || watchEngine.busy) return;
    if (!HX.mcp.connected || !HX.dirty || HX.dragging) return;
    if (HX.autosaveWaitsForTransport(HX.T, HX.mcp.tools)) return;   /* older engines: never stall the main thread mid-playback; session_autosave is safe while playing */
    const now = Date.now();
    if (now - lastAutosaveRunAt < autosaveSec * 1000) return;
    autosaveBusy = true;
    try {
      const r = await HX.api.post('/api/daw/autosave', { action: 'tick' });
      lastAutosaveRunAt = Date.now();
      if (r && r.saved) showAutosaveHint(true);
      else if (r && (r.why || r.reason === 'engine_cannot_autosave')) showAutosaveUnavailable(r.why);   /* a full or read-only disk: say so while there is time */
    } catch (e) {}
    finally { autosaveBusy = false; }
  }
  setInterval(maybeRunAutosave, 5000);
  HX.on('transport', () => {
    if (HX.T && !HX.T.playing && !HX.T.rec && HX.dirty) {
      setTimeout(maybeRunAutosave, 1500);
    }
  });
  function showRecoveryBanner(asInfo) {
    const key = String((asInfo && asInfo.recovery_path) || '') + '@' + String((asInfo && asInfo.recovery_mtime) || '');
    if (!key || key === recoveryPromptKey) return;
    recoveryPromptKey = key;
    recoveryBannerActive = true;
    const restoreBtn = h('button.btn.sm.primary', {
      type: 'button',
      onclick: async () => {
        try {
          watchEngine.busy = true;
          HX.mcp._starting = true;
          const res = await HX.api.post('/api/daw/autosave', { action: 'recover' });
          recoveryBannerActive = false;
          clearEngineNotice();
          if (res && res.state && res.state.connected) {
            HX.mcp.disconnect();
            HX.mcp._starting = false;
            await connectNow();
          }
          HX.toast('Restored unsaved session changes from autosave', 4000);
        } catch (e) {
          HX.toast('Could not restore autosave: ' + e.message, 6000);
        } finally {
          watchEngine.busy = false;
          HX.mcp._starting = false;
        }
      },
    }, 'Restore Unsaved Changes');
    const discardBtn = h('button.btn.sm', {
      type: 'button',
      onclick: async () => {
        try { await HX.api.post('/api/daw/autosave', { action: 'discard' }); } catch (e) {}
        recoveryBannerActive = false;
        clearEngineNotice();
        HX.toast('Discarded autosave snapshot', 2200);
      },
    }, 'Discard Autosave');
    showEngineNotice((asInfo && asInfo.note) || 'Crash autosave found newer unsaved changes for this session.', [restoreBtn, discardBtn]);
  }

  /* The offer belongs to one song. It came up for the last song on the welcome page and stayed over a new, empty one; it is taken
     back when the open song has none, and comes again with the song it belongs to. */
  function endRecoveryOffer() {
    if (!recoveryBannerActive) return;
    recoveryBannerActive = false;
    recoveryPromptKey = '';
    clearEngineNotice();
  }

  /* in the app: connect by itself once the engine is up (unless you chose the demo), and say when it goes */
  async function watchEngine() {
    if (!HX.api.inApp) return;
    if (watchEngine.inflight || document.hidden) return;
    watchEngine.inflight = true;
    const t0 = performance.now();
    try {
      const st = await HX.api.get('/api/daw/state');
      HX.engineState = st;
      if (HX.phoneEdits) HX.phoneEdits(st);
      syncEngineIdentity(st);
      if (st.autosave) {
        if (typeof st.autosave.interval_sec === 'number') autosaveSec = st.autosave.interval_sec;
        if (st.autosave.recovery_available) showRecoveryBanner(st.autosave);
        else endRecoveryOffer();
      }
      if (st.addon && (st.addon.installed || st.addon.version)) {
        const v = String(st.addon.installed || st.addon.version).trim();
        if (v && v !== HX.engineVersion) { HX.engineVersion = v; syncVersion(); }
      }
      if (st.addon && !st.addon.needs_update && HX.$('#engineNotice') && HX.$('#engineNotice')._keep === 'update') showEngineNotice('');      // it is updated
      if (st.addon && st.addon.needs_update && !watchEngine.toldUpdate) {      /* a newer engine is wanted by this version of the app */
        watchEngine.toldUpdate = true;
        if (st.addon.available) {
          const updNow = h('button.btn.sm.primary', {
            type: 'button',
            onclick: async () => {
              updNow.disabled = true;
              updNow.textContent = 'Updating to ' + st.addon.version + '…';
              try {
                await HX.api.post('/api/setup/engine/install', {});
                HX.toast('Downloading HypnoDAW engine ' + st.addon.version + '…', 6000);
              } catch (e) {
                updNow.disabled = false;
                updNow.textContent = 'Update Engine to ' + st.addon.version;
                HX.toast('Could not update engine: ' + e.message, 6000);
              }
            },
          }, 'Update Engine to ' + st.addon.version);
          showEngineNotice(st.addon.message, [updNow], { keep: 'update' });      // it went with the next check, 3 seconds later
        } else {
          HX.toast(st.addon.message + ' Setup → Extras has the button.', 12000);
        }
      }
      if (typeof st.dirty === 'boolean' && t0 > dirtyAt && HX.mcp.connected) { HX.dirty = st.dirty; syncSave(); }   // the app's count, unless an edit was made since this was asked
      if (watchEngine.busy) return;           /* a connect (or File → Open / New Session) is under way */
      if (!st.notice && !recoveryBannerActive && !autosaveNoticeActive) { watchEngine.said = ''; clearEngineNotice(); }
      if (st.state === 'crashed') {
        HX.mcp._starting = true;
        HX.freezeTransport();
        setConn('err', 'Restarting…');
        HX.setEngineStatus('Engine stopped: starting it again…');
      } else if (st.state === 'starting') {
        HX.mcp._starting = true;
        setConn('busy', 'Starting…');
        HX.setEngineStatus('Engine starting…');
      } else {
        HX.mcp._starting = false;                 // running, or stopped/failed: nothing is on its way, so calls are not held back
      }
      if (HX.mode === 'noengine') renderNoEngine(st);
      if (!st.connected && st.state === 'stopped' && /no session is open yet/.test(st.error || '') && !watchEngine.toldNoSession) {
        watchEngine.toldNoSession = true;     /* the first start with the engine: nothing to open yet */
        HX.toast('No session open yet: click New session or Open session (or use the Engine panel).', 8000);
      }
      if (HX.reopening) { watchEngine.pid = null; return; }   /* Review is opening a new snapshot: it reconnects by itself */
      if (st.connected && !HX.mcp.connected && !HX.userMock && !watchEngine.busy) {
        HX.engineLost = false;
        watchEngine.busy = true;
        try {
          await connectNow();
          watchEngine.pid = st.pid;
          if (st.notice && watchEngine.said !== st.notice) { watchEngine.said = st.notice; if (!recoveryBannerActive) showEngineNotice(st.notice); }
        } catch (e) { HX.mcp.disconnect(); setConn('err', idleLabel()); HX.log('err', 'connect · ' + e.message); }
        watchEngine.busy = false;
      }
      if (st.connected && HX.mcp.connected && watchEngine.pid && st.pid !== watchEngine.pid) {
        /* the engine was started again (after a crash): it reopened the saved session, so read it again */
        try {
          await HX.loadFromEngine();
          HX.dirty = !!st.dirty; dirtyAt = performance.now(); syncSave();   /* recovered work stays unsaved until a save */
          setConn('on', 'Engine');
          if (st.notice && watchEngine.said !== st.notice) { watchEngine.said = st.notice; if (!recoveryBannerActive) showEngineNotice(st.notice); }
          else HX.toast('The engine was started again: the session was read again', 3600);
        } catch (e) { HX.log('err', 'reload · ' + e.message); }
      } else if (st.connected && HX.mcp.connected && !btnC.classList.contains('on')) {
        setConn('on', 'Engine');
      }
      if (st.connected) watchEngine.pid = st.pid;   // kept while it restarts ("starting"), so the new pid is noticed
      if (!st.connected && HX.mcp.connected && st.state !== 'crashed' && st.state !== 'starting') {
        watchEngine.pid = null;
        engineLost(st);                       /* stopped by itself (or failed): keep the session, offer Start */
      }
      HX.emit('engine-app', st);
    } catch (e) { if (HX.mode === 'noengine') renderNoEngine({ state: 'stopped', binary: null, error: 'HypnoDAW did not answer: ' + e.message }); }
    finally { watchEngine.inflight = false; }
  }
  setInterval(watchEngine, 3000);
  setTimeout(watchEngine, 300);
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && HX.api && HX.api.inApp) watchEngine();
    });
  }
  document.addEventListener('pointerdown', (e) => { if (pop && !pop.contains(e.target) && e.target !== btnC && !btnC.contains(e.target)) closePop(); });

  /* ── help (table + overlay live in js/shortcuts.js) ── */
  HX.$('#btnHelp').addEventListener('click', () => HX.showHelp());

  /* ── keyboard ──
     The page's keys are dead while a dialog, the shortcuts list or a popover is open, in a text field, and on the no-engine
     screen. A button, link or lane header reached with the keyboard keeps its own Enter and Space. Tab is never taken. */
  const typing = () => { const a = document.activeElement; return !!(a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName) || a.isContentEditable)); };
  /* a control that has the focus because the keyboard put it there (Tab) answers Enter and Space itself; one the mouse
     just clicked does not (Space still plays). */
  let byMouse = true;
  document.addEventListener('pointerdown', () => { byMouse = true; }, true);
  document.addEventListener('mousedown', () => { byMouse = true; }, true);       /* a driver that sends only mouse events */
  document.addEventListener('keydown', (e) => { if (e.key === 'Tab' && !e.altKey) byMouse = false; }, true);
  HX.keyboardFocus = () => !byMouse;                 /* the Session grid's slots answer keys only when Tab put the focus there */
  const keyboardControl = () => {
    const a = document.activeElement;
    return !byMouse && !!a && a !== document.body && !!a.closest('button, a[href], summary, [role="button"], .th');
  };
  /* Momentary key latching (Ableton Live 12 parity): holding A, S, or Tab for >= 500 ms and releasing reverts the toggle. */
  HX.LATCH_MS = 500;
  const latchMap = new Map();
  const latchNow = () => (typeof HX._now === 'function' ? HX._now() : Date.now());
  const latchStart = (tok, revert) => { latchMap.set(tok, { downAt: latchNow(), revert }); };
  document.addEventListener('keyup', (e) => {
    const tok = e.key === 'Tab' ? 'tab' : String(e.key || '').toLowerCase();
    const entry = latchMap.get(tok);
    if (!entry) return;
    latchMap.delete(tok);
    if (latchNow() - entry.downAt >= HX.LATCH_MS) entry.revert();
  });
  window.addEventListener('blur', () => { latchMap.clear(); });

  document.addEventListener('keydown', (e) => {
    const mod = e.metaKey || e.ctrlKey;
    const act = (name) => !!(HX.matchAction && HX.matchAction(e, name));
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'n') {
      e.preventDefault();
      if (!HX.modalOpen() && HX.openNewSetDialog) HX.openNewSetDialog();
      return;
    }
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'o') {
      e.preventDefault();
      if (!HX.modalOpen() && HX.openOpenSetDialog) HX.openOpenSetDialog();
      return;
    }
    if (act('save') || (mod && !e.altKey && e.shiftKey && e.key.toLowerCase() === 's')) {            /* the browser's own "save page" is never wanted here */
      e.preventDefault();
      if (!HX.modalOpen() && !HX.noEngineScreen()) {
        if (e.shiftKey) HX.saveAsSession();
        else HX.saveSession();
      }
      return;
    }
    if (mod && !e.altKey && e.shiftKey && e.key.toLowerCase() === 'r') {  /* Export Audio dialog (⇧⌘R) */
      e.preventDefault();
      if (!HX.modalOpen() && !HX.noEngineScreen() && HX.exportDialog) HX.exportDialog.open();
      return;
    }
    if (mod && !e.altKey && (e.key === '=' || e.key === '+' || e.key === '-' || e.key === '_' || e.key === '0')) {
      if (act('switchView')) {
        if (!HX.noEngineScreen() && !HX.modalOpen() && !typing()) {
          e.preventDefault();
          return HX.toggleSessionArrange();
        }
        return;
      }
      e.preventDefault();
      if (e.key === '0') {
        if (HX.setScale) HX.setScale('xlarge');
        if (HX.toast) HX.toast('UI Zoom: 100%', 1400);
      } else if (HX.setUiZoomPct && HX.getUiZoomPct) {
        const step = (e.key === '-' || e.key === '_') ? -10 : 10;
        const np = HX.setUiZoomPct(HX.getUiZoomPct() + step);
        if (HX.toast) HX.toast('UI Zoom: ' + np + '%', 1400);
      }
      return;
    }
    if (HX.noEngineScreen()) return;
    /* the chord picker is a small pop-over, not a dialog: Undo and Redo still reach the app while it is the only
       thing open (chord_track.js keeps every other key to itself) */
    const undoInChordPicker = mod && !e.altKey && e.key.toLowerCase() === 'z' && HX.onlyChordPickerOpen && HX.onlyChordPickerOpen();
    if (HX.modalOpen() && !undoInChordPicker) {
      const openOverlay = (id) => {
        const el = typeof document.querySelector === 'function' ? document.querySelector('#' + id + ':not([hidden])') : HX.$('#' + id);
        return (el && !el.hidden) ? el : null;
      };
      const o = openOverlay('helpOverlay');
      const eo = openOverlay('exportOverlay');
      const so = openOverlay('settingsOverlay');
      const ao = openOverlay('appOverlay');
      const co = openOverlay('cmdPaletteOverlay');
      if (e.key === 'Tab') {
        if (co) trapTab(co, e);
        else if (ao) trapTab(ao, e);
        else if (so) trapTab(so, e);
        else if (eo) trapTab(eo, e);
        else if (o) trapTab(o, e);      // a Tab inside the list stops at shortcuts.js's own handler; this one is for the rest
        else if (pop) trapTab(pop, e);
      } else if (e.key === 'Escape') {
        const crOv = HX.$('.cr-part-ov');
        const devOv = HX.$('.dev-win-ov');
        if (co) { e.preventDefault(); if (HX.commandPalette) HX.commandPalette.close(true); }
        else if (crOv) { e.preventDefault(); if (HX.closeAiPartModal) HX.closeAiPartModal(); else crOv.remove(); }
        else if (devOv) { e.preventDefault(); if (HX.closeDeviceWindow) HX.closeDeviceWindow(); else devOv.remove(); }
        else if (ao) { e.preventDefault(); if (HX.closeAppOverlay) HX.closeAppOverlay(); }
        else if (so) { e.preventDefault(); if (HX.settings) HX.settings.close(); }
        else if (eo) { e.preventDefault(); if (HX.exportDialog) HX.exportDialog.close(); }
        else if (o) { e.preventDefault(); HX.hideHelp(); }
        else if (pop) closePop(true);
      } else if (e.key === '?' && o && !typing()) { e.preventDefault(); HX.hideHelp(); }
      return;
    }
    if (mod && !e.altKey && !e.shiftKey && e.key === ',') { e.preventDefault(); if (HX.settings) HX.settings.toggle(); return; }
    if (!mod && e.altKey && !e.shiftKey && e.code === 'KeyL' && !typing()) { e.preventDefault(); if (HX.lowLatency) HX.lowLatency.toggle(); return; }
    if (mod && e.altKey && !e.shiftKey && e.code === 'KeyK') { e.preventDefault(); const b = HX.$('#btnKeyMap'); if (b) b.click(); return; }   /* Key Map mode (⌘K stays the Assistant palette) */
    if (typing()) return;
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k') { e.preventDefault(); return HX.focusAssistant(); }
    if (mod && e.altKey && e.code === 'KeyA' && !e.shiftKey) {
      e.preventDefault();
      if (act('addAudioTrack')) return HX.addTrack && HX.addTrack('audio');
      return HX.toggleDock();
    }
    if (mod && e.altKey && e.shiftKey && e.code === 'KeyH') { e.preventDefault(); HX.toggleTopbar(); return; }
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'm' && (!HX.getKeymap || HX.getKeymap() === 'ableton')) {   /* MIDI Map: the Live-style keymap only (FL/Logic-style use ⌘M) */ e.preventDefault(); const b = HX.$('#btnMidiMap'); if (b) b.click(); return; }
    if (mod && !e.altKey && !e.shiftKey && e.key === '7' && HX.getGenerativeMode && HX.getGenerativeMode()) { e.preventDefault(); HX.setView('create'); return; }
    if (mod && !e.altKey && !e.shiftKey && e.key === '8') { e.preventDefault(); HX.setView('remix'); return; }
    if (mod && !e.altKey && !e.shiftKey && e.key === '9') { e.preventDefault(); HX.openLooperView(); return; }
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'f') {
      e.preventDefault();
      if (app.classList.contains('browser-min') && HX.toggleBrowser) HX.toggleBrowser();
      else app.classList.remove('browser-min');
      return HX.browserSearch.focus();
    }
    if (!mod && !e.shiftKey && e.key === 'Tab' && HX.tabTogglesView(document.activeElement, !!pop)) {
      e.preventDefault();
      if (e.repeat) return;
      const prevView = S.ui.view;
      HX.toggleSessionArrange();
      latchStart('tab', () => { if (S.ui.view !== prevView) HX.setView(prevView); });
      return;
    }
    if ((e.key === ' ' || e.key === 'Enter') && keyboardControl()) return;           /* the focused control answers */
    const modOpen = S.ui.view === 'modular' || !!(HX.modularPlugin && HX.modularPlugin.isOpen && HX.modularPlugin.isOpen());
    if (modOpen && !mod && !e.altKey && /^[a-z]$/i.test(String(e.key || ''))) return;
    if (act('switchView')) { e.preventDefault(); return HX.toggleSessionArrange(); }
    if (act('rename')) { e.preventDefault(); return HX.renameSelectedTrack && HX.renameSelectedTrack(); }
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'l') { if (e.defaultPrevented) return; e.preventDefault(); return HX.loopToSelectedClip && HX.loopToSelectedClip(); }
    if (act('addAudioTrack')) { e.preventDefault(); return HX.addTrack && HX.addTrack('audio'); }
    if (act('addMidiTrack')) { e.preventDefault(); return HX.addTrack && HX.addTrack('midi'); }
    if (mod && e.altKey && !e.shiftKey && e.code === 'KeyT') { e.preventDefault(); return HX.addTrack && HX.addTrack('bus'); }
    if (mod && e.altKey && e.code === 'KeyN' && !e.shiftKey) { e.preventDefault(); return HX.openAddTrackMenu && HX.openAddTrackMenu(); }
    if (act('undo')) {
      e.preventDefault();
      if (HX.dragging || (e.repeat && HX.editBusy && HX.editBusy())) return;      // a held key goes on when the last step is through
      if ((S.ui.view === 'modular' || (HX.modularPlugin && HX.modularPlugin.isOpen && HX.modularPlugin.isOpen())) && HX.modularRack && typeof HX.modularRack.undo === 'function')
        return (e.stopImmediatePropagation && e.stopImmediatePropagation(), HX.modularRack.undo());
      return HX.undo();
    }
    if (act('redo')) {
      e.preventDefault();
      if (HX.dragging || (e.repeat && HX.editBusy && HX.editBusy())) return;      // a held key goes on when the last step is through
      if ((S.ui.view === 'modular' || (HX.modularPlugin && HX.modularPlugin.isOpen && HX.modularPlugin.isOpen())) && HX.modularRack && typeof HX.modularRack.redo === 'function')
        return (e.stopImmediatePropagation && e.stopImmediatePropagation(), HX.modularRack.redo());
      return HX.redo();
    }
    if (mod && e.altKey && e.code === 'KeyP') { e.preventDefault(); return HX.toggleBottom(); }
    if (!mod && e.altKey && e.shiftKey && e.code === 'KeyP') { e.preventDefault(); return HX.push3 && HX.push3.toggle && HX.push3.toggle(); }
    if (act('browser')) { e.preventDefault(); HX.toggleBrowser(); return; }
    if (act('play')) { e.preventDefault(); return HX.toggle(); }
    if (act('record')) { e.preventDefault(); return HX.toggleRec(); }
    if (act('loop')) { e.preventDefault(); return HX.toggleLoop(); }
    if (act('metronome') && !(S.ui.view === 'looper' && !mod && !e.altKey && /^[0-9]$/.test(String(e.key || '')))) { e.preventDefault(); return HX.toggleMetro(); }
    if (act('help')) { e.preventDefault(); return HX.showHelp(); }
    if (mod && !e.altKey && !e.shiftKey && /^[1-6]$/.test(e.key)) { e.preventDefault(); return HX.setView(['arrange', 'session', 'mixer', 'review', 'record', 'dj'][+e.key - 1]); }
    if (mod) return;
    if (e.key === 'Escape' && !e.repeat && HX.browserPreviewing && HX.browserPreviewing()) { e.preventDefault(); HX.stopBrowserPreview(); return; }
    if (e.key === 'Escape' && !e.repeat && HX.cardKey(e.key)) { e.preventDefault(); return; }       /* Esc cancels the newest card; Enter approves nothing from here */
    const k = e.key;
    const beat = HX.pos();
    const hidden = (t) => !!(t && HX.groups && HX.groups.hidden(t));     /* folded away in a group: not on screen */
    const sel0 = HX.track(S.ui.trackId), sel = hidden(sel0) ? null : sel0;
    const list = HX.allTracks().filter((t) => t === sel0 || !hidden(t));
    if ((act('mute') || (!HX.matchAction && !mod && !e.altKey && !e.shiftKey && (k === 'm' || k === 'M'))) && sel && !sel.isMaster) { e.preventDefault(); HX.edit({ trackId: sel.id, param: 'mute' }, !sel.mute, (sel.mute ? 'Unmute ' : 'Mute ') + sel.name); return; }
    if ((act('solo') || (!HX.matchAction && !mod && !e.altKey && !e.shiftKey && (k === 's' || k === 'S'))) && sel && !sel.isMaster) {
      e.preventDefault();
      if (e.repeat) return;
      const trackId = sel.id, prevSolo = !!sel.solo, others = HX.allTracks().filter((t) => t.solo && t.id !== trackId).map((t) => t.id);
      HX.soloTrack(sel, false);
      latchStart(String(e.key || '').toLowerCase(), () => {
        const cur = HX.track(trackId);
        if (!cur || !!cur.solo === prevSolo) return;
        /* Exclusive Solo took other tracks' solo away: letting go of S gives it back in the same step */
        const back = others.map((id) => HX.track(id)).filter((t) => t && !t.solo);
        const label = (prevSolo ? 'Unsolo ' : 'Solo ') + cur.name;
        if (!back.length) { HX.edit({ trackId, param: 'solo' }, prevSolo, label); return; }
        HX.commit(label, [{ trackId, param: 'solo', before: !prevSolo, after: prevSolo }, ...back.map((t) => ({ trackId: t.id, param: 'solo', before: false, after: true }))]);
      });
      return;
    }
    switch (true) {
      case k === 'Home' || k === 'Enter': e.preventDefault(); (HX.goToStart ? HX.goToStart() : HX.locate(0)); break;
      case k === 'End': HX.locate(S.session.lengthBeats - 4); break;
      case k === 'ArrowLeft': e.preventDefault(); HX.locate(HX.grid && HX.grid.many && HX.grid.many() ? HX.barStart(Math.floor(HX.barOf(beat) - (e.shiftKey ? 4 : 1) + 0.001)) : Math.max(0, Math.floor(beat / 4 - (e.shiftKey ? 4 : 1) + 0.001) * 4)); HX.scrollToBeat(HX.pos()); break;
      case k === 'ArrowRight': e.preventDefault(); HX.locate(HX.grid && HX.grid.many && HX.grid.many() ? HX.barStart(Math.floor(HX.barOf(beat) + 0.001) + (e.shiftKey ? 4 : 1)) : (Math.floor(beat / 4 + 0.001) + (e.shiftKey ? 4 : 1)) * 4); HX.scrollToBeat(HX.pos()); break;
      case k === 'ArrowUp' || k === 'ArrowDown': { e.preventDefault(); const i = list.indexOf(sel0) + (k === 'ArrowUp' ? -1 : 1); if (list[i]) HX.select(list[i].id); break; }
      case k === 't' && !e.shiftKey: if (!e.repeat) HX.tempo.tap(); break;   // a held key is one tap, not a burst
      case k === 'T' && e.shiftKey: HX.toggleTheme(); break;
      case k === 'z' || k === 'Z': HX.setView('arrange'); HX.zoomFit({ vertical: true }); break;
      case k === 'f' || k === 'F': { const on = HX.arrange.toggleFollow(); HX.toast('Follow ' + (on ? 'on' : 'off')); break; }
      case (k === 'b' || k === 'B') && !e.altKey && !e.shiftKey && S.ui.view !== 'review': HX.toggleDrawMode(); break;
      /* ⌥ with + or − : every track taller or shorter (by the key's place: ⌥ changes the character it types) */
      case e.altKey && (e.code === 'Equal' || e.code === 'NumpadAdd'): e.preventDefault(); HX.setView('arrange'); HX.trackHeights(1); break;
      case e.altKey && (e.code === 'Minus' || e.code === 'NumpadSubtract'): e.preventDefault(); HX.setView('arrange'); HX.trackHeights(-1); break;
      case k === '+' || k === '=': HX.zoomBy(HX.tv.ZOOM_STEP); break;
      case k === '-' || k === '_': HX.zoomBy(1 / HX.tv.ZOOM_STEP); break;
      case (k === 'a' || k === 'A') && !e.altKey && (e.shiftKey || S.ui.view === 'arrange') && !!(HX.auto && HX.auto.setMode): {
        e.preventDefault();
        if (e.repeat) break;
        if (e.shiftKey && S.ui.view !== 'arrange') {
          HX.setView('arrange');
          HX.auto.setMode(true);
          break;
        }
        const prevMode = !!HX.auto.mode;
        HX.auto.setMode(!prevMode);
        if (!e.shiftKey) latchStart('a', () => { if (HX.auto && !!HX.auto.mode !== prevMode) HX.auto.setMode(prevMode); });
        break;
      }
      case (k === 'r' || k === 'R') && S.ui.bottom === 'clip' && S.ui.clipId: HX.reverseClip && HX.reverseClip(S.ui.clipId); break;
      case /^[1-8]$/.test(k) && S.ui.view === 'session': HX.launchScene(+k - 1); break;
      default: return;
    }
  });

  HX.on('engine', (st) => {
    if (!HX.mcp.connected) return;
    const es = HX.$('#engineStatus');
    if (st === 'lost') { HX.freezeTransport(); es.classList.remove('on'); es.textContent = 'MCP · the engine is not answering (retrying)'; }   // the playhead stops; the next answer puts it right
    else setConn('on', 'Engine');
  });
  HX.on('session-light', () => {
    HX.renderArrangeHeaders();
    if (S.ui.view === 'mixer') { mixerDirty = false; HX.mountMixer(); }
    else mixerDirty = true;
  });
  HX.on('live', () => { if (HX.mcp.connected) setConn('on', 'Engine'); });
  HX.on('session', () => { HX.$('#sessionName').textContent = S.session.name; HX.$('#tempo').textContent = S.session.tempo.toFixed(2); syncTransport(); HX.emit('select'); syncSave(); syncUndoRedo(); });

  /* ── chrome-aware bottom Devices / Clip panel height bounds (exported for splitters & layout reset) ── */
  let bottomAutoClamped = false;
  const getBottomHeightBounds = () => {
    const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1.5;
    const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
    const measureH = (sel, fallback) => {
      const el = HX.$(sel);
      if (!el || !el.getBoundingClientRect) return fallback;
      if (typeof getComputedStyle === 'function' && getComputedStyle(el).display === 'none') return 0;
      const hv = el.getBoundingClientRect().height;
      return hv > 0 ? hv : fallback;
    };
    const appH = measureH('.appbar', Math.round(28 * sc));
    const emuBar = HX.$('#emulatorToolbar');
    const emuH = (emuBar && !emuBar.hidden) ? measureH('#emulatorToolbar', 0) : 0;
    const logicBar = HX.$('#logicTracksBar');
    const logicBarH = (logicBar && !logicBar.hidden) ? measureH('#logicTracksBar', 0) : 0;
    const topH = (app && app.classList.contains('top-min') ? 0 : measureH('.topbar', Math.round(66 * sc))) + emuH + logicBarH;
    const stH = measureH('footer.status', Math.round(28 * sc));
    const minH = Math.round(220 * Math.min(1.08, Math.max(1.0, sc)));
    const maxH = Math.max(minH, Math.floor(vh - appH - topH - stH - Math.round(180 * Math.min(1.15, sc))));
    return { minH, maxH };
  };
  HX.clampBottomHeight = function (v) {
    const { minH, maxH } = getBottomHeightBounds();
    if (v != null && Number.isFinite(Number(v))) {
      return Math.round(Math.max(minH, Math.min(maxH, Number(v))));
    }
    if (!app || !app.style) return minH;
    const saved = HX.prefs ? HX.prefs.get('bottomH', null) : null;
    if (saved != null && Number.isFinite(Number(saved)) && Number(saved) <= 1600) {
      bottomAutoClamped = false;
      const clamped = Math.round(Math.max(minH, Math.min(maxH, Number(saved))));
      app.style.setProperty('--bottom-h', clamped + 'px');
      return clamped;
    }
    if (bottomAutoClamped) {
      app.style.removeProperty('--bottom-h');
      bottomAutoClamped = false;
    }
    const targetEl = HX.$('#bottomRow') || HX.$('#devices');
    if (targetEl && targetEl.getBoundingClientRect && !app.classList.contains('bottom-min')) {
      const curH = targetEl.getBoundingClientRect().height;
      if (curH > maxH + 1) {
        app.style.setProperty('--bottom-h', maxH + 'px');
        bottomAutoClamped = true;
        return maxH;
      }
    }
    return maxH;
  };

  /* ── boot ── */
  /* the theme was set before first paint in index.html */
  HX.loadMock();
  { const b = HX.prefs.get('bottom', 'devices'); if (b === 'devices' || b === 'clip') HX.S.ui.bottom = b; }
  HX.mountArrange(); HX.mountSession(); HX.mountMixer(); HX.mountDevices(); HX.mountBrowser(); HX.mountReview(); HX.mountRecord && HX.mountRecord(); HX.mountCreate && HX.mountCreate(); HX.mountAssistant();
  ['toggleBottom', 'toggleDock', 'toggleAssistantBottomDock', 'toggleAssistantFloat'].forEach((fnName) => {
    const orig = HX[fnName];
    if (typeof orig === 'function') {
      HX[fnName] = function () {
        const res = orig.apply(this, arguments);
        /* minimizing also ends the small pop-up placement (.ai-float), whose rule used to keep the Assistant on
           screen after its minimize button was clicked. A floating window (.as-floating) keeps its place for when
           the Assistant is shown again; the stylesheet hides it while minimized. */
        if (fnName === 'toggleDock' && app.classList.contains('dock-min')) app.classList.remove('ai-float');
        if (HX.autoFitActiveView) HX.autoFitActiveView();
        return res;
      };
    }
  });
  HX.on('view', () => { if (HX.syncPanelToggles) HX.syncPanelToggles(); });
  HX.setGenerativeMode(HX.getGenerativeMode());
  HX.emit('session');
  /* the Devices / Clip panel's top edge: drag to give the lanes or the devices more room (chrome-aware bounds so
     .main and .status are never crushed); double-click puts the default back */
  {
    const dev = HX.$('#devices');
    const saved = HX.prefs.get('bottomH', null);
    if (saved != null && saved <= 1600) app.style.setProperty('--bottom-h', HX.clampBottomHeight(saved) + 'px');
    const hd = HX.h('div.dev-resize', { title: 'Drag up or down to resize the Devices / Clip panel · double-click: default height', role: 'separator', 'aria-orientation': 'horizontal' });
    const devPill = HX.h('button.split-pill.split-pill-h', {
      type: 'button',
      'aria-label': 'Collapse or expand Devices panel',
      title: 'Collapse Devices panel',
      onpointerdown: (e) => { e.stopPropagation(); },
      ondblclick: (e) => { e.stopPropagation(); },
      onclick: (e) => { e.stopPropagation(); HX.toggleBottom && HX.toggleBottom(); },
    }, '⌄');
    hd.append(devPill);
    hd.ondblclick = (e) => {
      if (e && e.target && e.target.closest && e.target.closest('.split-pill')) return;
      app.style.removeProperty('--bottom-h');
      bottomAutoClamped = false;
      HX.prefs.set('bottomH', null);
      HX.clampBottomHeight();
      if (HX.arrange) HX.arrange.dirty = true;
      HX.autoFitActiveView && HX.autoFitActiveView();
      HX.reflowToolbars && HX.reflowToolbars();
    };
    hd.onpointerdown = (e) => {
      if (e.target && e.target.closest && e.target.closest('.split-pill')) return;
      if (e.button !== 0) return;
      e.preventDefault();
      hd.classList.add('dragging');
      const targetEl = HX.$('#bottomRow') || dev;
      const y0 = e.clientY, h0 = targetEl.getBoundingClientRect().height;
      const mv = (ev) => {
        bottomAutoClamped = false;
        app.style.setProperty('--bottom-h', HX.clampBottomHeight(h0 + (y0 - ev.clientY)) + 'px');
        if (HX.arrange) HX.arrange.dirty = true;
      };
      const end = () => {
        hd.classList.remove('dragging');
        window.removeEventListener('pointermove', mv);
        window.removeEventListener('pointerup', end);
        window.removeEventListener('pointercancel', end);
        const hNow = HX.clampBottomHeight(targetEl.getBoundingClientRect().height);
        app.style.setProperty('--bottom-h', hNow + 'px');
        HX.prefs.set('bottomH', hNow);
        if (HX.arrange) HX.arrange.dirty = true;
        HX.autoFitActiveView && HX.autoFitActiveView();
        HX.reflowToolbars && HX.reflowToolbars();
      };
      window.addEventListener('pointermove', mv);
      window.addEventListener('pointerup', end);
      window.addEventListener('pointercancel', end);
    };
    dev.style.position = dev.style.position || 'relative';
    (HX.$('#bottomRow') || dev).append(hd);
    const reclampBottom = () => {
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => HX.clampBottomHeight());
      else HX.clampBottomHeight();
    };
    window.addEventListener('resize', reclampBottom);
    if (HX.on) {
      HX.on('scale', reclampBottom);
      HX.on('view', reclampBottom);
    }
    reclampBottom();
  }
  HX.$('#app').classList.remove('top-min');
  if (HX.lowLatency && HX.lowLatency.init) HX.lowLatency.init();
  if (HX.cueMon && HX.cueMon.init) HX.cueMon.init();
  if (HX.midiMap && HX.midiMap.init) HX.midiMap.init();
  if (HX.controllerCompanion && typeof HX.controllerCompanion.mountMenu === 'function') {
    const ctrlMenuBtn = HX.$('#btnControllers');
    if (ctrlMenuBtn) HX.controllerCompanion.mountMenu(ctrlMenuBtn);
  }
  if (HX.prefs.get('browserMin', false) === true) HX.$('#app').classList.add('browser-min');
  if (HX.prefs.get('bottomMin', false) === true) HX.$('#app').classList.add('bottom-min');   /* the Devices / Clip panel stays folded if it was */
  if (HX.prefs.get('dockMin', false) === true) HX.$('#app').classList.add('dock-min');   /* the Assistant stays hidden if it was */
  HX.syncPanelToggles();
  HX.emit('theme');
  let v = 'arrange'; try { v = localStorage.getItem('hx.view') || 'arrange'; } catch (e) {}
  try {
    const hView = (typeof location !== 'undefined' && location.hash) ? location.hash.replace(/^#/, '').toLowerCase() : '';
    const qView = (typeof location !== 'undefined' && location.search && typeof URLSearchParams === 'function')
      ? (new URLSearchParams(location.search).get('view') || '').toLowerCase() : '';
    const reqView = qView || hView;
    if (reqView === 'remix' || reqView === 'modular' || reqView === 'dj' || reqView === 'looper' || reqView === 'controller' || reqView === 'arrange' || reqView === 'session' || reqView === 'mixer' || reqView === 'review' || reqView === 'record') {
      v = reqView;
    }
  } catch (e) {}
  HX.setView(v);
  /* the page starts on nothing: inside the app it looks for the engine (and says so if there is none); opened on its own
     (not served by the app) there is only the demo song, and it is labelled */
  /* Remote Support (Tier 1 Read-Only Diagnostics + Tier 2 Ed25519-Signed Hotfix Approval) */
  /* One dialog at a time, and one small "Live Help" pill that stays on screen for as long as logs are being sent
     to support, so nobody forgets a 24-hour session is on after closing the dialog. Clicking the pill opens the
     dialog again. The pill sits in the status bar; on the start screen, which covers the status bar, it moves to
     the bottom left corner. */
  const support = { dlg: null, pill: null, last: null, watch: 0 };
  const supportTimeLeft = (sec) => {
    const s = Math.max(0, Number(sec) || 0);
    if (s >= 3600) {
      const hrs = Math.floor(s / 3600);
      const mins = Math.floor((s % 3600) / 60);
      return hrs + 'h ' + mins + 'm left';
    }
    return Math.max(1, Math.ceil(s / 60)) + 'm left';
  };
  const setTextIfNew = (el, txt) => { if (el.textContent !== txt) el.textContent = txt; };
  function placeSupportPill() {
    const pill = support.pill;
    if (!pill) return;
    const foot = HX.$('footer.status');
    if (HX.mode === 'noengine' || !foot) {
      if (pill.parentNode !== document.body) document.body.append(pill);
      pill.classList.add('is-floating');
    } else {
      if (pill.parentNode !== foot) {
        const before = HX.$('#engineStatus');
        foot.insertBefore(pill, before && before.parentNode === foot ? before : null);
      }
      pill.classList.remove('is-floating');
    }
  }
  function syncSupportPill() {
    if (!window._hxSupportActive) {
      if (support.pill) support.pill.hidden = true;
      return;
    }
    if (!support.pill) {
      support.pill = h('button.hx-livehelp-pill', {
        id: 'hxLiveHelpPill', type: 'button',
        onclick: () => HX.openRemoteSupportDialog(),
      }, h('span.hx-livehelp-dot', { 'aria-hidden': 'true' }), h('span.hx-livehelp-txt', null, 'Live Help'));
    }
    placeSupportPill();
    support.pill.hidden = false;
    const st = support.last || {};
    const left = Number(st.expires_in) > 0 ? ' (' + supportTimeLeft(st.expires_in) + ')' : '';
    const tip = 'Live Help is on: logs and errors are being sent to support' + left + ' · click to open Live Help';
    if (support.pill.getAttribute('title') !== tip) {
      support.pill.setAttribute('title', tip);
      support.pill.setAttribute('aria-label', tip);
      support.pill.setAttribute('data-info', tip);
    }
  }
  /* with the dialog closed nothing else asks the app whether the session is still on: look once a minute (or just
     after it is due to end), so the pill goes away when a session runs out */
  function scheduleSupportWatch() {
    if (support.watch) { clearTimeout(support.watch); support.watch = 0; }
    if (!window._hxSupportActive || support.dlg) return;
    const left = support.last && Number(support.last.expires_in) > 0 ? Number(support.last.expires_in) : 60;
    support.watch = setTimeout(() => {
      support.watch = 0;
      HX.api.get('/api/daw/support').then(setSupportState).catch(() => scheduleSupportWatch());
    }, Math.min(60000, Math.max(5000, left * 1000 + 1500)));
  }
  function setSupportState(st) {
    if (!st || typeof st.active !== 'boolean') return;
    window._hxSupportActive = st.active;
    support.last = st;
    syncSupportPill();
    scheduleSupportWatch();
  }
  HX.on('mode', placeSupportPill);

  HX.openRemoteSupportDialog = function () {
    if (!HX.api || !HX.api.inApp) {
      HX.toast('Remote Support requires the HypnoDAW desktop app.', 4000);
      return null;
    }
    /* already open (the Help menu and the Live Help pill both lead here): bring that one forward, never a second
       dialog with a second 4-second check behind it */
    if (support.dlg) {
      if (support.dlg.ov.isConnected) { support.dlg.focus(); return support.dlg.ov; }
      support.dlg.close();
    }
    const ov = h('div.overlay.hx-open-ov.hx-support-ov', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Remote Support' });
    const statusEl = h('div.hx-support-status', { role: 'status', 'aria-live': 'polite', style: { fontSize: '12px', color: 'var(--tx1)' } });
    const prevFocus = document.activeElement;
    let pollTimer = null;
    let closed = false;
    let polling = false;
    let actionErr = '';
    let curCode = '';
    let hotfixSig = null;
    let backupSig = null;
    let wasActive = null;

    const close = () => {
      if (closed) return;
      closed = true;
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      ov.remove();
      document.removeEventListener('keydown', onKey, true);
      if (support.dlg && support.dlg.ov === ov) support.dlg = null;
      scheduleSupportWatch();
      try { if (prevFocus && prevFocus.isConnected && prevFocus.focus) prevFocus.focus(); } catch (e) {}
    };
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
      else if (e.key === 'Tab') trapTab(dlg, e);
    };

    /* `quiet`: the 4-second check, which must not clear a message about something the person just did */
    const callSupport = async (action, extra, quiet) => {
      if (!quiet) actionErr = '';
      try {
        const res = await HX.api.post('/api/daw/support', { action, ...(extra || {}) });
        render(res);
        return res;
      } catch (e) {
        const msg = 'Error: ' + (e && e.message ? e.message : e);
        if (!quiet) actionErr = msg;
        if (!closed) setTextIfNew(statusEl, msg);
        if (e && e.body && typeof e.body.active === 'boolean') setSupportState(e.body);
        return null;
      }
    };
    const poll = async () => {
      if (closed || polling || document.hidden) return;
      polling = true;
      try { await callSupport('poll', null, true); } finally { polling = false; }
    };

    /* Every part of the dialog is built once and then only updated. The 4-second check used to rebuild all of it,
       which threw away a half-typed bug note and took the cursor out of the box. */
    const codeLabel = h('div', { style: { fontSize: '11px', color: 'var(--tx2)', textTransform: 'uppercase', letterSpacing: '0.08em' } });
    const codeVal = h('div', { style: { fontSize: '22px', fontWeight: '700', fontFamily: 'var(--mono)', letterSpacing: '0.08em', color: 'var(--tx0)' } });
    const codeBox = h('div', {
      style: {
        display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px',
        padding: '12px 14px', borderRadius: '8px', background: 'var(--bg2)', border: '1px solid var(--acc)',
      },
    },
      h('div', null, codeLabel, codeVal),
      h('button.btn.sm', {
        type: 'button',
        onclick: () => {
          try { navigator.clipboard.writeText(curCode); HX.toast('Copied support code', 1800); } catch (e) {}
        },
      }, 'Copy'));
    const hotfixSlot = h('div');
    const hintEl = h('div', { style: { fontSize: '12px', color: 'var(--tx2)' } });

    let sending = false;
    const sendBug = async () => {
      const note = String(bugInput.value || '').trim();
      if (!note || sending) return;
      sending = true;
      sendBtn.disabled = true;
      const res = await callSupport('bug', { message: note });
      sending = false;
      sendBtn.disabled = false;
      if (closed) return;
      if (res) {
        /* only the note that was sent is cleared: anything typed while it was on its way stays */
        if (String(bugInput.value || '').trim() === note) bugInput.value = '';
        HX.toast('Bug note sent to support', 2500);
      }
      /* not sent: the note stays in the box and the reason is under the dialog */
    };
    const bugInput = h('input.hx-support-note', {
      type: 'text', placeholder: 'Describe a bug to stream directly with logs…',
      'aria-label': 'Bug note for support (Enter sends it)', autocomplete: 'off', spellcheck: 'true',
      style: { flex: '1', minWidth: '0' },
      onkeydown: (e) => {
        if (e.key === 'Enter' && !e.isComposing && !e.shiftKey && !e.altKey && !e.metaKey && !e.ctrlKey) {
          e.preventDefault();
          e.stopPropagation();
          sendBug();
        }
      },
    });
    const sendBtn = h('button.btn.sm.hx-support-send', { type: 'button', onclick: sendBug }, 'Send Bug Note');
    const activeBox = h('div.hx-support-active', { hidden: true, style: { display: 'flex', flexDirection: 'column', gap: '10px' } },
      codeBox, hotfixSlot, hintEl,
      h('div.row', null, bugInput, sendBtn),
      h('div.row', null,
        h('button.btn.sm', { type: 'button', onclick: () => callSupport('refresh') }, 'Refresh Diagnostics'),
        h('button.btn.sm', { type: 'button', onclick: () => callSupport('poll') }, 'Check Hotfix'),
        h('button.btn.sm', { type: 'button', onclick: () => callSupport('close') }, 'Disconnect & Wipe')));
    const start24 = h('button.btn.primary', { type: 'button', onclick: () => callSupport('open', { mode: '24h' }) }, 'Start 24-Hr Live Help');
    const startBox = h('div.hx-support-start', { hidden: true, style: { display: 'flex', flexDirection: 'column', gap: '10px' } },
      h('div', { style: { fontSize: '12px', color: 'var(--tx1)', lineHeight: '1.45' } },
        'Share a support code so Dr. Trance can livestream secret-scrubbed logs, import progress & bug reports and optionally send an Ed25519-signed hotfix that only applies when you click Apply Hotfix. Keys, e-mail addresses and your account name are taken out; the names of your songs, files and audio devices can be in it.'),
      h('div.row', null,
        start24,
        h('button.btn', { type: 'button', onclick: () => callSupport('open', { mode: '15m' }) }, 'Start 15-Min Session')));
    const backupSlot = h('div');
    const bodyEl = h('div', { style: { display: 'flex', flexDirection: 'column', gap: '10px', marginTop: '8px' } }, activeBox, startBox, backupSlot);

    const hotfixCard = (pf) => {
      const fileNames = (pf.files || []).map((f) => f.path).join(', ');
      return h('div', {
        style: { padding: '12px', borderRadius: '8px', background: 'var(--bg2)', border: '1px solid #2ef2a4' },
      },
        h('div', { style: { fontWeight: '600', color: '#2ef2a4', marginBottom: '4px' } }, 'Verified Signed Hotfix Ready'),
        h('div', { style: { fontSize: '13px', color: 'var(--tx0)', marginBottom: '6px' } }, pf.summary || 'Support hotfix'),
        h('div', { style: { fontSize: '11px', fontFamily: 'var(--mono)', color: 'var(--tx2)', marginBottom: '10px' } }, 'Files: ' + fileNames),
        h('div.row', null,
          h('button.btn.primary.sm', {
            type: 'button',
            onclick: async () => {
              const applied = await callSupport('apply');
              if (applied && applied.ok) {
                HX.toast('Hotfix applied! Quit (⌘Q) and reopen HypnoDAW to load it.', 8000);
              }
            },
          }, 'Apply Hotfix'),
          h('button.btn.sm', { type: 'button', onclick: () => callSupport('decline') }, 'Decline')));
    };

    const render = (st) => {
      if (!st) return;
      setSupportState(st);
      if (closed) return;
      const active = !!st.active;
      setTextIfNew(statusEl, actionErr || (st.error ? ('Note: ' + st.error) : ''));
      activeBox.hidden = !active;
      startBox.hidden = active;

      if (active) {
        curCode = String(st.display_code || st.code || '');
        setTextIfNew(codeLabel, (st.mode === '24h' ? '24h Live Help · ' : '') + 'Support Code (' + supportTimeLeft(st.expires_in) + ')');
        setTextIfNew(codeVal, curCode);
        const pf = st.pending_hotfix || null;
        const sig = pf ? JSON.stringify([pf.summary || '', (pf.files || []).map((f) => f.path)]) : '';
        if (sig !== hotfixSig) {      /* the Apply / Decline card is rebuilt only when the hotfix on offer changes */
          hotfixSig = sig;
          hotfixSlot.replaceChildren(...(pf ? [hotfixCard(pf)] : []));
        }
        hintEl.hidden = !!pf;
        setTextIfNew(hintEl, st.mode === '24h'
          ? '24-hour Live Help active: auto-streaming sanitized logs, import progress & UI errors (persists across restarts until you Disconnect).'
          : 'Diagnostics & live logs streaming (read-only). Checking for verified hotfixes every 4s…');
        if (!pollTimer) pollTimer = setInterval(poll, 4000);
      } else {
        if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
        if (hotfixSig) { hotfixSig = null; hotfixSlot.replaceChildren(); }
      }

      const bk = st.has_backup && st.latest_backup ? st.latest_backup : null;
      const bsig = bk ? String(bk.summary || bk.id || '') : '';
      if (bsig !== backupSig) {
        backupSig = bsig;
        backupSlot.replaceChildren(...(bk ? [h('div', { style: { marginTop: '6px', paddingTop: '8px', borderTop: '1px solid var(--line)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' } },
          h('span', { style: { fontSize: '11px', color: 'var(--tx2)' } }, 'Last hotfix: ' + bsig),
          h('button.btn.sm', {
            type: 'button',
            onclick: async () => {
              const rev = await callSupport('revert');
              if (rev && rev.ok) HX.toast('Reverted last hotfix. Quit (⌘Q) and reopen HypnoDAW.', 7000);
            },
          }, 'Revert Last Hotfix'))] : []));
      }

      /* starting or ending a session hides the buttons that were in use: keep the keyboard inside the dialog */
      if (wasActive !== active) {
        const a = document.activeElement;
        /* the button just pressed (Start…, Disconnect) is inside the half that is now hidden: the browser is about
           to drop its focus to the page, so that counts as "not in the dialog" */
        const inDlg = !!a && dlg.contains(a) && !(active ? startBox : activeBox).contains(a);
        if (wasActive === null ? (a === closeBtn) : !inDlg) (active ? bugInput : start24).focus();
        wasActive = active;
      }
    };

    const closeBtn = h('button.btn', { type: 'button', onclick: close }, 'Close');
    const dlg = h('div.confirm.hx-open-dlg', null,
      h('h3', null, 'Remote Support'),
      bodyEl,
      statusEl,
      h('div.row.hx-open-foot', null, closeBtn));
    ov.append(dlg);
    ov.addEventListener('pointerdown', (e) => { if (e.target === ov) close(); });
    document.body.append(ov);
    document.addEventListener('keydown', onKey, true);
    support.dlg = { ov, close, focus: () => { const a = document.activeElement; if (!(a && dlg.contains(a))) (wasActive ? bugInput : closeBtn).focus(); } };
    if (support.watch) { clearTimeout(support.watch); support.watch = 0; }
    closeBtn.focus();
    HX.api.get('/api/daw/support').then(render).catch((e) => { setTextIfNew(statusEl, String(e && e.message || e)); });
    return ov;
  };

  /* Auto-resume 24h Live Help session across restarts & stream uncaught browser errors while active */
  if (HX.api && HX.api.inApp) {
    HX.api.get('/api/daw/support').then(setSupportState).catch(() => {});
    const sendUiErr = (source, msg) => {
      if (!window._hxSupportActive) return;
      HX.api.post('/api/daw/support', { action: 'event', level: 'error', source, message: String(msg || '').slice(0, 800) }).catch(() => {});
    };
    window.addEventListener('error', (ev) => sendUiErr('js', (ev && ev.message) || 'window error'));
    window.addEventListener('unhandledrejection', (ev) => sendUiErr('promise', (ev && ev.reason && (ev.reason.message || ev.reason)) || 'unhandled rejection'));
  }

  /* ── Human-first studio tools: Time Travel, Amp & Tone Studio, Share, Voice Convert, deep stems, Human Feel ──
     The Tools menu, both command palettes and the Assistant's next steps all open them through HX.studioTools. */
  HX.closeTopPopovers = () => {
    closeAllTopMenus(null);
    const tools = HX.$('#toolsPop'), btn = HX.$('#btnToolsMenu');         // layout_mode.js runs this one on its own
    if (tools) tools.hidden = true;
    if (btn) btn.setAttribute('aria-expanded', 'false');
    syncTopMenuLayer();
  };
  /* A menu cannot rise out of its own bar's layer, and both bars sit below the studio drawers. So a bar is lifted while
     one of its menus is open, and only then: dialogs still cover the bars. */
  if (window.MutationObserver) {
    document.querySelectorAll('#appNav, #app .topbar').forEach((bar) => {
      const lift = () => bar.classList.toggle('hx-menu-open', !!bar.querySelector('.top-pop:not([hidden])'));
      new MutationObserver(lift).observe(bar, { subtree: true, attributes: true, attributeFilter: ['hidden'] });
      lift();
    });
  }
  const bindExternalMenuSync = () => {
    ['#btnToolsMenu', '#btnEmulatorMenu', '#toolsPop'].forEach((sel) => {
      const el = HX.$(sel);
      if (el) el.addEventListener('click', syncTopMenuLayer);
    });
  };
  if (typeof document !== 'undefined' && document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => setTimeout(bindExternalMenuSync, 0));
  } else {
    setTimeout(bindExternalMenuSync, 0);
  }
  /* Escape closes an open menu first: a drawer that hears the key before the menu does asks here */
  HX.topMenuOpen = () => !!document.querySelector('.hx-menu-open');
  /* The studio drawers share one place on the screen: each closes the others as it opens, so they never stack and Escape
     has one drawer to close. Each drawer's close() gives focus back to what opened it. */
  HX.closeOtherStudioDrawers = (exceptName) => {
    const drawers = {
      humanFeel: [HX.humanFeel, (d) => d.getState().open],
      timeTravel: [HX.timeTravelDrawer, (d) => d.state.open],
      ampModeler: [HX.ampModeler, (d) => d.getState().open && !d.getState().inline],   // one built into the page stays
      automixGenres: [HX.automixGenres, (d) => d.getState().open],
      aiArranger: [HX.aiArranger, (d) => d.state.open],
      collab: [HX.collab, () => true],                                                 // its close() does nothing when shut
    };
    Object.keys(drawers).forEach((name) => {
      const [d, isOpen] = drawers[name];
      if (name !== exceptName && d && isOpen(d)) d.close();
    });
  };
  /* the clip a tool should work on: the selected one, else one on the selected track, else the first that fits */
  function findAudioClip(role) {
    const fits = (t, c) => !!(t && c && c.kind === 'audio' && !t.isMaster && !t.isReturn && (!role || HX.classifyTrackRole(t) === role));
    const sel = S.ui.clipId && HX.findClip ? HX.findClip(S.ui.clipId) : null;
    if (sel && fits(sel.track, sel.clip)) return { track: sel.track, clip: sel.clip };
    const tracks = (S.session && S.session.tracks) || [];
    const order = tracks.filter((t) => t.id === S.ui.trackId).concat(tracks.filter((t) => t.id !== S.ui.trackId));
    for (const t of order) {
      const c = (t.clips || []).find((x) => fits(t, x));
      if (c) return { track: t, clip: c };
    }
    return null;
  }
  /* the bars a part should cover: the time selection, else the loop, else the whole song */
  function partRange() {
    const ts = S.ui.timeSel, lp = S.session && S.session.loop;
    if (ts && ts.end > ts.start + 1e-6) return { startBeat: ts.start, endBeat: ts.end };
    if (lp && lp.on && lp.end > lp.start) return { startBeat: lp.start, endBeat: lp.end };
    return { startBeat: HX.grid && HX.grid.pickup && HX.grid.pickup() ? HX.barStart(2) : 0, endBeat: Math.max(16, Math.min(128, Number(S.session && S.session.lengthBeats) || 32)) };
  }
  const missing = (what) => { HX.toast(what + ' could not be loaded. Reload the page and try again.', 5000); return null; };
  HX.studioTools = {
    timeTravel: () => (HX.timeTravelDrawer ? HX.timeTravelDrawer.open() : missing('Time Travel')),
    saveMilestone: () => (HX.timeTravelDrawer ? HX.timeTravelDrawer.captureNow() : missing('Time Travel')),
    ampStudio: () => (HX.ampModeler ? HX.ampModeler.open() : missing('Amp & Tone Studio')),
    collab: () => (HX.collab ? HX.collab.open() : missing('Share & Mobile Collab')),
    humanFeel: () => (HX.humanFeel ? HX.humanFeel.open() : missing('Human Feel Profile')),
    voiceConvert: () => HX.openVoiceConvert(),
    stemBatch: () => (HX.stemBatch ? HX.stemBatch.open() : missing('Stem separation')),
    deepStems: (role) => {
      if (!role && HX.stemBatch && HX.stemBatch.count() > 1) return HX.stemBatch.open();   // several clips are selected: all of them
      if (!HX.stemSeparate || !HX.stemSeparate.openModeSelector) return missing('Stem separation');
      if (HX.noEngineScreen && HX.noEngineScreen()) {
        HX.toast('Open a song and select an audio clip first to split stems.', 4000);
        return null;
      }
      const hit = findAudioClip(role) || findAudioClip();
      if (!hit) { HX.toast('Add or record an audio clip first, then split it into stems.', 4000); return null; }
      return HX.stemSeparate.openModeSelector(hit.track, hit.clip, role === 'drums' ? { initialMode: 'drum_explode' } : undefined);
    },
    /* a new part on its own take lane that follows what you played */
    matchPart: (role) => {
      if (!HX.askAIForSelection) return missing('Ask AI');
      HX.askAIForSelection(Object.assign({ kind: 'section', sectionName: 'Match my groove' }, partRange()));
      const pick = HX.$('#hxAskAiRegenRole');
      if (pick) { pick.value = role || 'bass'; const go = HX.$('#hxAskAiRegenerateBtn'); if (go) go.focus(); }
      return pick;
    },
    findAudioClip,
    automixGenres: () => (HX.automixGenres ? HX.automixGenres.open() : missing('Auto-Mix & Master Genres')),
  };
  [['btnToolAutomixGenres', 'automixGenres'], ['btnToolAmpStudio', 'ampStudio'], ['btnToolVoiceConvert', 'voiceConvert'], ['btnToolCollab', 'collab'], ['btnToolHumanFeel', 'humanFeel']].forEach(([id, tool]) => {
    const b = HX.$('#' + id);
    /* the menu closes before the tool opens, so the tool gives focus back to the Tools button, not to a hidden row */
    if (b) b.addEventListener('click', () => { HX.closeTopPopovers(); const menu = HX.$('#btnToolsMenu'); if (menu) menu.focus(); HX.studioTools[tool](); });
  });

  /* A shared session shows bandmates the song's key. Only a key this song really has is sent: the stand-in shown for a
     song that names none (_keyDefault) is not, and neither is the key of another song opened after sharing. */
  let sharedSong = null;
  const songId = () => String((S.session && (S.session.path || S.session.id || S.session.name)) || '');
  function shareSongKey() {
    if (!sharedSong || !S.session || songId() !== sharedSong.song || S.session._keyDefault || !HX.getSongKey) return;
    const now = HX.getSongKey(), key = now.scaleId === 'none' ? '' : now.label;
    if (key === sharedSong.key) return;
    const mine = sharedSong;
    mine.key = key;
    HX.api.post('/api/daw/collab/sessions/' + encodeURIComponent(mine.id) + '/song', { key }).catch(() => {
      if (sharedSong !== mine) return;
      mine.key = null;                                 // not sent: the next change tries again
      HX.toast('Bandmates may still see the old song key. Check your connection, then set the key again.', 5000);
    });
  }
  HX.on('collab:shared', (d) => {
    if (!d || !d.id) return;
    sharedSong = { id: String(d.id), song: songId(), key: String((d.session && d.session.key) || '') };
    shareSongKey();
  });
  HX.on('song-key', shareSongKey);

  /* Voice Convert: your performance in another voice, on a new track. The converters run on this computer and are
     separate installs, so the dialog says plainly when there is none instead of offering a button that cannot work. */
  let voiceDlg = null;
  /* asks with this song's ids, so the answer carries the song's own Keep Vibrato and Keep Breath */
  function voiceCapsUrl() {
    const ids = (HX.humanFeel && HX.humanFeel.getContextIds ? HX.humanFeel.getContextIds() : {}) || {};
    const q = new URLSearchParams();
    ['artist_id', 'project_id'].forEach((k) => { if (ids[k]) q.set(k, ids[k]); });
    const query = q.toString();
    return '/api/daw/voice-convert/capabilities' + (query ? '?' + query : '');
  }
  HX.openVoiceConvert = function () {
    if (voiceDlg && voiceDlg.ov.isConnected) { voiceDlg.focus(); return voiceDlg.ov; }
    const prevFocus = document.activeElement;
    const hit = findAudioClip('vox') || findAudioClip();
    const st = { source: '', clip: null, beat: 0, target: '', caps: null, backend: 'seed_vc', busy: false, closed: false };
    const fileName = (p) => String(p || '').split(/[\\/]/).pop();
    if (hit) { st.clip = hit.clip; st.beat = Number(hit.clip.start) || 0; }   // its file is asked for when the work starts: a cut clip sends only its own part

    const status = h('div.vc-status', { role: 'status', 'aria-live': 'polite' }, 'Checking which voice converters are on this computer…');
    const srcName = h('span.vc-file');
    const tgtName = h('span.vc-file');
    const tgtLabel = h('span.vc-lbl');
    const engine = h('select.vc-select', { 'aria-label': 'Voice converter', onchange: () => { st.backend = engine.value; st.target = ''; sync(); } });
    const slider = (label, value) => {
      const out = h('output.vc-num', null, value + '%');
      const s = { touched: false };   // moved by hand: the song's saved amount no longer replaces it
      const inp = h('input', { type: 'range', min: '0', max: '100', step: '5', value: String(value), 'aria-label': label, oninput: () => { s.touched = true; out.textContent = inp.value + '%'; } });
      return Object.assign(s, { inp, out, row: h('label.vc-row', null, h('span.vc-lbl', null, label), inp, out) });
    };
    const vibrato = slider('Keep my vibrato', 90);
    const breath = slider('Keep my breaths', 85);
    const pitch = h('select.vc-select', { 'aria-label': 'Change pitch' });
    for (let n = 12; n >= -12; n--) pitch.append(h('option', { value: String(n) }, n === 0 ? 'Same pitch' : (n > 0 ? '+' : '−') + Math.abs(n) + ' semitone' + (Math.abs(n) === 1 ? '' : 's')));
    pitch.value = '0';
    const pickFile = (set) => async () => { const p = await HX.pickPath('audio'); if (p && !st.closed) { set(p); sync(); } };
    const srcBtn = h('button.btn.sm', { type: 'button', onclick: pickFile((p) => { st.source = p; st.clip = null; st.beat = 0; }) }, 'Choose…');
    const tgtBtn = h('button.btn.sm', { type: 'button', onclick: pickFile((p) => { st.target = p; }) }, 'Choose…');
    const goBtn = h('button.btn.primary', { type: 'button', disabled: true, onclick: () => convert() }, 'Convert to a New Track');
    const closeBtn = h('button.btn', { type: 'button', onclick: () => close() }, 'Close');

    const cap = () => (st.caps && st.caps.backends && st.caps.backends[st.backend]) || null;
    /* RVC counts a voice model you pick here, so a missing model alone only means "choose one" */
    const needsModelOnly = (c) => !!c && !c.available && st.backend === 'rvc_v2' && (c.missing_dependencies || []).length > 0 && c.missing_dependencies.every((m) => /\.pth/.test(m));
    function sync() {
      srcName.textContent = st.clip ? (st.clip.name || 'Audio clip') : (st.source ? fileName(st.source) : 'None chosen');
      srcName.title = st.clip ? 'The clip in the song, exactly as long as it plays' : st.source;
      tgtName.textContent = st.target ? fileName(st.target) : 'None chosen';
      tgtName.title = st.target;
      tgtLabel.textContent = st.backend === 'rvc_v2' ? 'Voice model (.pth)' : 'New voice (sample)';
      const c = cap();
      const usable = !!c && (c.available || needsModelOnly(c));
      goBtn.disabled = st.busy || !(usable && (st.source || st.clip) && st.target);
      goBtn.textContent = st.busy ? 'Converting…' : 'Convert to a New Track';
      [srcBtn, tgtBtn, engine, pitch, vibrato.inp, breath.inp].forEach((el) => { el.disabled = st.busy; });
      if (st.busy || !st.caps) return;
      status.classList.toggle('warn', !usable);
      if (usable) {
        status.replaceChildren(h('span', null, c.name + (needsModelOnly(c) && !st.target ? ' needs a voice model: choose a .pth file below.' : ' is ready. Everything stays on this computer.')));
      } else {
        const plainSummary = (c && c.summary) || 'Voice Convert connects to an optional free local voice engine that runs privately on your computer — nothing is sent to the cloud. Best for users comfortable with a quick terminal setup.';
        const steps = (c && Array.isArray(c.setup_steps) && c.setup_steps.length)
          ? c.setup_steps
          : [(c && c.install_hint) || 'Install a local voice engine (Seed-VC or RVC v2) in your Python environment.'];
        status.replaceChildren(
          h('strong', null, (c ? c.name : 'This voice converter') + ' is not set up on this computer yet.'),
          h('span', null, plainSummary),
          h('details.vc-setup', null,
            h('summary', null, 'Setup instructions'),
            h('ol.vc-setup-steps', null, ...steps.map((step) => h('li', null, step))))
        );
      }
    }
    const say = (msg, bad) => { status.classList.toggle('warn', !!bad); status.replaceChildren(h('span', null, msg)); };
    async function convert() {
      st.busy = true; sync();
      say('Converting your vocal. A full song can take several minutes; you can close this and keep working.');
      let failed = '', doneMsg = '', source = st.source;
      if (st.clip) {
        try {
          source = (await HX.stemSeparate.clipFile(st.clip)).path;
          if (!source) failed = HX.stemSeparate.NO_CLIP_FILE;
        } catch (e) { failed = String((e && e.message) || e); }
        if (failed) {
          st.busy = false;
          if (st.closed) { HX.toast('Could not convert the vocal: ' + failed, 7000); return; }
          sync(); say('Could not convert the vocal: ' + failed, true);
          return;
        }
        st.beat = Number(st.clip.start) || 0;
      }
      const body = {
        backend: st.backend, source_audio_path: source, take_name: st.clip ? st.clip.name || '' : '',
        keep_human_vibrato: Number(vibrato.inp.value) / 100, keep_human_breath: Number(breath.inp.value) / 100,
        pitch_shift_semitones: Number(pitch.value) || 0,
      };
      body[st.backend === 'rvc_v2' ? 'model_path' : 'reference_audio_path'] = st.target;
      try {
        const r = await HX.api.post('/api/daw/voice-convert/run', body);
        if (!r || !r.output_path) throw new Error((r && r.error) || 'no new take was made');
        doneMsg = 'New take saved as ' + fileName(r.output_path) + '. Your original vocal is untouched.';
        const now = st.clip && HX.mcp.connected && HX.findClip ? HX.findClip(st.clip.id) : null;   // where the clip is by now
        if (now) {
          const made = await HX.stemSeparate.addCompanionTrack(now.track, now.clip,
            { path: r.output_path, name: (now.clip.name || now.track.name || 'Vocal') + ' · New Voice', label: 'New Voice' }, 'Voice Convert');
          if (!made) throw new Error('the song refused the new track');
          doneMsg = 'The new voice is on its own track. Your original is still there, muted: unmute it to hear both. One Undo takes the new track away.';
        } else if (HX.mcp.connected && HX.importAudio) await HX.importAudio([r.output_path], { beat: st.beat });
      } catch (e) { failed = String((e && e.message) || e); }
      st.busy = false;
      const msg = failed ? (doneMsg ? doneMsg + ' It could not be added to the session: ' : 'Could not convert the vocal: ') + failed : doneMsg;
      if (st.closed) { HX.toast(msg, 7000); return; }
      sync(); say(msg, !!failed);
    }

    const titleId = 'vcTitle';
    const dlg = h('div.confirm.vc-dlg', null,
      h('h3#' + titleId, null, 'Voice Convert'),
      h('p.vc-intro', null, 'Hear your vocal in another voice. Your phrasing leads, and the result goes on a new track, so your take is never overwritten.'),
      status,
      h('div.vc-row', null, h('span.vc-lbl', null, 'Your vocal'), srcName, srcBtn),
      h('div.vc-row', null, h('span.vc-lbl', null, 'Converter'), engine),
      h('div.vc-row', null, tgtLabel, tgtName, tgtBtn),
      vibrato.row, breath.row,
      h('div.vc-row', null, h('span.vc-lbl', null, 'Pitch'), pitch),
      h('p.vc-note', null, 'Only use a voice you have permission to use.'),
      h('div.row', null, closeBtn, goBtn));
    const ov = h('div.overlay.hx-confirm.vc-ov', { role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': titleId }, dlg);
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
      else if (e.key === 'Tab') { e.stopPropagation(); trapTab(dlg, e); }
      else if (!e.metaKey && !e.ctrlKey) e.stopPropagation();              // Space and the letters are the dialog's, not the transport's
    };
    function close() {
      if (st.closed) return;
      st.closed = true; ov.remove(); voiceDlg = null;
      document.removeEventListener('keydown', onKey, true);
      try { if (prevFocus && prevFocus.isConnected) prevFocus.focus(); } catch (e) {}
    }
    ov.addEventListener('pointerdown', (e) => { if (e.target === ov) close(); });
    document.body.append(ov);
    document.addEventListener('keydown', onKey, true);
    voiceDlg = { ov, focus: () => closeBtn.focus() };
    [['seed_vc', 'Seed-VC: from a sample'], ['rvc_v2', 'RVC: from a voice model']].forEach(([id, label]) => engine.append(h('option', { value: id }, label)));
    sync();
    closeBtn.focus();
    if (!HX.api.inApp) say('Voice Convert needs the HypnoDAW app. This page is the demo.', true);
    else {
      HX.api.get(voiceCapsUrl()).then((c) => {
        if (st.closed) return;
        st.caps = c;
        if (c && c.any_available && c.recommended_backend) { st.backend = c.recommended_backend; engine.value = st.backend; }
        const d = c && c.human_preservation_defaults;
        if (d) [[vibrato, d.keep_human_vibrato], [breath, d.keep_human_breath]].forEach(([s, v]) => { if (Number.isFinite(v) && !s.touched) { s.inp.value = String(Math.round(v * 100)); s.out.textContent = s.inp.value + '%'; } });
        sync();
      }).catch((e) => { if (!st.closed) say('Could not check for voice converters: ' + ((e && e.message) || e), true); });
    }
    return ov;
  };

  if (HX.api.inApp) { setMode('noengine'); renderNoEngine(null); setConn(null, idleLabel()); }
  else { HX.userMock = true; setMode('demo'); setConn(null, idleLabel()); }
  requestAnimationFrame(() => HX.zoomFit());
})();
