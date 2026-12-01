/* Hypnomix · wiring: views, theme, transport bar, keyboard, info line, Connect. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h, T = HX.T;
  const app = HX.$('#app');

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
      const txt = (el.dataset && (el.dataset.info || el.dataset.hxTip)) || el.getAttribute('title') || '';
      if (el.hasAttribute && el.hasAttribute('title')) {
        if (el.dataset && !el.dataset.hxTip) el.dataset.hxTip = el.getAttribute('title');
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
    const set = (id, shown) => {
      const b = HX.$('#' + id);
      if (!b) return;
      b.classList.toggle('on', shown);
      b.setAttribute('aria-pressed', String(shown));
    };
    set('togTopbar', !app.classList.contains('top-min'));
    const narrow = window.matchMedia && window.matchMedia('(max-width: 1100px)').matches;   /* the layout hides the Library below 1101 px */
    set('togBrowser', !narrow && !app.classList.contains('browser-min'));
    { const tb = HX.$('#togBrowser'); if (tb) { tb.disabled = !!narrow; tb.dataset.info = narrow ? 'The Library needs a window at least 1101 px wide' : 'Show or hide the Library (folders; their items open in the pop-out) · ⌘⌥B'; } }
    set('togDevices', !app.classList.contains('bottom-min') && S.ui.view !== 'review');
    const dockOpen = !app.classList.contains('dock-min') && !app.classList.contains('as-clip-hide') && !app.classList.contains('as-view-hide');
    const asTab = (HX.getAssistantTab && HX.getAssistantTab()) || 'chat';
    set('togAssistant', dockOpen && asTab === 'chat');
    set('togHistory', dockOpen && asTab === 'history');
    set('togLog', dockOpen && asTab === 'log');
    set('togControls', !!(HX.controlsOpen && HX.controlsOpen()));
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
  };
  { const tt = HX.$('#togTopbar'); if (tt) tt.onclick = () => HX.toggleTopbar(); }
  { const tb = HX.$('#togBrowser'); if (tb) tb.onclick = () => HX.toggleBrowser(); }
  { const tc = HX.$('#togControls'); if (tc) tc.onclick = () => HX.toggleControls && HX.toggleControls(); }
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
    const playing = !!(HX.T && (HX.T.playing || HX.T.recording));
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
    S.ui.backToArr = false;
    el.classList.remove('on');
    el.setAttribute('aria-pressed', 'false');
    if (HX.stopAllClips) HX.stopAllClips();
    HX.info('Back to Arrangement — stopped Session clip overrides');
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

  /* ── workspace layout presets & Reset Layout (bottom bar popover) ── */
  const layoutBtn = HX.$('#btnLayoutMenu'), layoutPop = HX.$('#layoutPop');
  function closeLayoutMenu() {
    if (!layoutPop || layoutPop.hidden) return;
    layoutPop.hidden = true;
    if (layoutBtn) layoutBtn.setAttribute('aria-expanded', 'false');
  }
  HX.applyLayoutPreset = function (preset) {
    closeLayoutMenu();
    const setClass = (cls, on, prefKey) => {
      app.classList.toggle(cls, !!on);
      if (prefKey && HX.prefs) HX.prefs.set(prefKey, !!on);
    };
    if (preset === 'reset') {
      app.style.removeProperty('--browser-w');
      app.style.removeProperty('--br-h');
      app.style.removeProperty('--as-h');
      app.style.removeProperty('--bottom-h');
      app.style.removeProperty('--arrg-w');
      if (HX.prefs) {
        ['browserW', 'browserH', 'assistantH', 'bottomH', 'topMin', 'browserMin', 'bottomMin', 'dockMin', 'djPeekArrH', 'djPeekSesH'].forEach((k) => HX.prefs.set(k, null));
      }
      ['top-min', 'browser-min', 'bottom-min', 'dock-min', 'ai-float'].forEach((c) => app.classList.remove(c));
      if (HX.browserPopout) HX.browserPopout.close();
      HX.syncPanelToggles();
      HX.arrange.dirty = true;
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
  };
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
    S.ui.monDim = next;
    if (next) {
      S.ui.monDimPrev = m.faderDb;
      const dimmed = HX.clamp(Math.round((m.faderDb - 12) * 10) / 10, -60, 6);
      HX.live({ trackId: m.id, param: 'fader' }, dimmed);
    } else if (S.ui.monDimPrev != null) {
      const prev = S.ui.monDimPrev;
      S.ui.monDimPrev = null;
      HX.live({ trackId: m.id, param: 'fader' }, prev);
    }
    const b = HX.$('#btnMonDim');
    if (b) { b.classList.toggle('on', next); b.setAttribute('aria-pressed', String(next)); }
    HX.info(next ? 'Monitor DIM ON (−12 dB on Master)' : 'Monitor DIM OFF');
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

  /* ── shared Track Search / Filter (Arrange + Mixer) ── */
  S.ui.trackFilter = '';
  HX.trackMatchesFilter = function (t) {
    const q = (S.ui.trackFilter || '').trim().toLowerCase();
    if (!q || !t || t.isMaster) return true;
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
    if (HX.mountMixer && S.ui.view === 'mixer') HX.mountMixer();
    HX.emit('track-filter', next);
  };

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

  /* ── views ── */
  let recordSavedBottom = null;
  let reviewSavedDock = null;
  HX.setView = function (v) {
    if (v === 'create' && !(HX.getGenerativeMode && HX.getGenerativeMode())) v = 'arrange';
    const prev = S.ui.view;
    if (prev === 'dj' && v !== 'dj' && djSavedPanels) {
      app.classList.toggle('bottom-min', djSavedPanels.bottom);
      djSavedPanels = null;
    } else if (prev === 'record' && v !== 'record' && recordSavedBottom !== null) {
      app.classList.toggle('bottom-min', recordSavedBottom);
      recordSavedBottom = null;
    } else if (prev === 'review' && v !== 'review' && reviewSavedDock) {
      const saved = reviewSavedDock;
      reviewSavedDock = null;
      if (HX.toggleAssistantBottomDock) HX.toggleAssistantBottomDock(saved.wasBot, true);
      app.classList.toggle('dock-min', saved.wasDockMin);
      app.classList.toggle('browser-min', saved.wasBrowserMin);
    }
    if (v === 'dj' && prev !== 'dj') {
      djSavedPanels = {
        bottom: app.classList.contains('bottom-min'),
      };
      app.classList.add('bottom-min');
      if (!app.dataset.djPeek) app.dataset.djPeek = 'arrange';
      HX.arrange.dirty = true;
    } else if (v === 'record' && prev !== 'record') {
      recordSavedBottom = app.classList.contains('bottom-min');
      app.classList.add('bottom-min');
      HX.arrange.dirty = true;
    } else if (v === 'record' && prev === 'record' && !app.dataset.view) {
      recordSavedBottom = app.classList.contains('bottom-min');
      app.classList.add('bottom-min');
    } else if ((v === 'review' && prev !== 'review') || (v === 'review' && prev === 'review' && !app.dataset.view)) {
      reviewSavedDock = {
        wasBot: app.classList.contains('as-bottom-dock'),
        wasDockMin: app.classList.contains('dock-min'),
        wasBrowserMin: app.classList.contains('browser-min'),
      };
      if (HX.toggleAssistantBottomDock) HX.toggleAssistantBottomDock(true, true);
      app.classList.remove('dock-min');
      app.classList.add('browser-min');
      if (HX.browserPopout && HX.browserPopout.close) HX.browserPopout.close();
      HX.arrange.dirty = true;
    }
    S.ui.view = v; app.dataset.view = v;
    HX.$$('#viewTabs button').forEach((b) => b.classList.toggle('on', b.dataset.view === v));
    HX.syncPanelToggles && HX.syncPanelToggles();
    try { localStorage.setItem('hx.view', v); } catch (e) {}
    HX.syncPanelToggles();
    HX.emit('view', v);
  };
  HX.toggleSessionArrange = function () {
    return HX.setView(S.ui.view === 'session' ? 'arrange' : 'session');
  };
  HX.$$('#viewTabs button').forEach((b) => b.addEventListener('click', () => HX.setView(b.dataset.view)));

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

  /* ── UI size (shared with main HypnoMix app via hx_ui_scale + hx_ui_zoom) ── */
  const UI_SCALES = [
    { key: 'compact',     name: 'Compact',                val: 1.00 },
    { key: 'comfortable', name: 'Comfortable',            val: 1.15 },
    { key: 'large',       name: 'Large',                  val: 1.30 },
    { key: 'xlarge',      name: 'Extra Large (Default)',  val: 1.50 },
  ];
  HX.getUiScaleValue = function () {
    const docEl = document.documentElement;
    const st = docEl && docEl.style;
    const raw = st && st.getPropertyValue ? parseFloat(st.getPropertyValue('--ui-scale')) : NaN;
    if (Number.isFinite(raw) && raw >= 0.85 && raw <= 1.85) return Math.round(raw * 100) / 100;
    const hit = UI_SCALES.find((x) => x.key === (docEl && docEl.dataset && docEl.dataset.scale));
    return hit ? hit.val : 1.50;
  };
  HX.setScale = function (scale) {
    const s = UI_SCALES.some((x) => x.key === scale) ? scale : 'xlarge';
    document.documentElement.dataset.scale = s;
    delete document.documentElement.dataset.customScale;
    document.documentElement.style.removeProperty('--ui-scale');
    S.ui.scale = s;
    try { localStorage.setItem('hx_ui_scale', s); localStorage.removeItem('hx_ui_zoom'); } catch (e) {}
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('scale', s);
  };
  HX.setUiScaleValue = function (val) {
    const clamped = Math.round(Math.max(0.85, Math.min(1.85, Number(val) || 1.50)) * 100) / 100;
    const preset = UI_SCALES.find((x) => Math.abs(x.val - clamped) < 0.005);
    if (preset) {
      HX.setScale(preset.key);
      return clamped;
    }
    document.documentElement.style.setProperty('--ui-scale', String(clamped));
    document.documentElement.dataset.customScale = '1';
    try { localStorage.setItem('hx_ui_zoom', String(clamped)); } catch (e) {}
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('scale', clamped);
    return clamped;
  };
  S.ui.scale = document.documentElement.dataset.scale || 'xlarge';
  window.addEventListener('storage', (ev) => {
    if (ev.key === 'hx_ui_scale') {
      const s = UI_SCALES.some((x) => x.key === ev.newValue) ? ev.newValue : 'xlarge';
      document.documentElement.dataset.scale = s;
      delete document.documentElement.dataset.customScale;
      document.documentElement.style.removeProperty('--ui-scale');
      S.ui.scale = s;
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('scale', s);
    } else if (ev.key === 'hx_ui_zoom') {
      const zn = ev.newValue != null ? parseFloat(ev.newValue) : NaN;
      if (Number.isFinite(zn) && zn >= 0.85 && zn <= 1.85) {
        document.documentElement.style.setProperty('--ui-scale', String(zn));
        document.documentElement.dataset.customScale = '1';
      } else {
        delete document.documentElement.dataset.customScale;
        document.documentElement.style.removeProperty('--ui-scale');
      }
      if (HX.arrange) HX.arrange.dirty = true;
      HX.emit('scale', HX.getUiScaleValue());
    }
  });

  /* ── topbar popovers (File ▾, Assistant ▾, Song Key ▾ and More ▾) ── */
  const topMenus = [
    { btn: HX.$('#btnFileMenu'), pop: HX.$('#filePop'), closeOnItemClick: true },
    { btn: HX.$('#btnAssistantMenu'), pop: HX.$('#assistantPop'), closeOnItemClick: false },
    { btn: HX.$('#btnSongKey'), pop: HX.$('#songKeyPop'), closeOnItemClick: false },
    { btn: HX.$('#btnTransportMore'), pop: HX.$('#transportPop'), closeOnItemClick: false },
  ].filter((m) => m.btn && m.pop);
  const closeAllTopMenus = (exceptPop) => {
    topMenus.forEach((m) => {
      if (m.pop !== exceptPop) {
        m.pop.hidden = true;
        m.btn.setAttribute('aria-expanded', 'false');
      }
    });
  };
  topMenus.forEach((m) => {
    m.btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const willOpen = m.pop.hidden;
      closeAllTopMenus(willOpen ? m.pop : null);
      m.pop.hidden = !willOpen;
      m.btn.setAttribute('aria-expanded', String(willOpen));
      if (willOpen && m.btn.getBoundingClientRect) {
        const r = m.btn.getBoundingClientRect();
        m.pop.style.position = 'fixed';
        m.pop.style.top = Math.round(r.bottom + 4) + 'px';
        m.pop.style.left = Math.round(r.left) + 'px';
        m.pop.style.right = 'auto';
        m.pop.style.zIndex = '80';
        const pr = m.pop.getBoundingClientRect();
        const vw = window.innerWidth || 1280;
        if (pr.right > vw - 8) {
          m.pop.style.left = Math.max(8, Math.round(vw - pr.width - 8)) + 'px';
        }
      }
    });
    if (m.closeOnItemClick) {
      m.pop.addEventListener('click', (ev) => {
        if (ev.target.closest('button')) closeAllTopMenus(null);
      });
    }
  });
  document.addEventListener('click', (ev) => {
    if (!ev.target.closest('.top-menu')) closeAllTopMenus(null);
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') closeAllTopMenus(null);
  });

  /* ── Song Key / Scale pill + Mini Stereo Master Meter (topbar Row 1) ── */
  {
    const ROOTS = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
    const SHORT_SCALE = {
      major: 'Major', minor: 'Minor', dorian: 'Dorian', phrygian: 'Phrygian',
      lydian: 'Lydian', mixolydian: 'Mixolydian', locrian: 'Locrian',
      minor_pentatonic: 'Min Pent', major_pentatonic: 'Maj Pent',
      blues: 'Blues', harmonic_minor: 'Harm Min', chromatic: 'Chromatic', none: 'Off',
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
      const noteName = ROOTS[songKey.root] || 'C';
      const scLabel = SHORT_SCALE[songKey.scaleId] || songKey.scaleId;
      if (keyLbl) keyLbl.textContent = songKey.scaleId === 'none' ? 'Scale: Off' : (noteName + ' ' + scLabel);
      if (rootsBox) {
        rootsBox.replaceChildren();
        ROOTS.forEach((rn, idx) => {
          rootsBox.append(HX.h('button.sk-root-btn' + (idx === songKey.root ? '.on' : ''), {
            type: 'button',
            onclick: () => setSongKey(idx, songKey.scaleId === 'none' ? 'minor' : songKey.scaleId, true),
          }, rn));
        });
      }
      if (scalesBox) {
        scalesBox.replaceChildren();
        const scaleIds = (HX.midiTools && HX.midiTools.SCALES) ? Object.keys(HX.midiTools.SCALES) : ['major', 'minor', 'dorian', 'mixolydian', 'harmonic_minor', 'minor_pentatonic', 'major_pentatonic', 'blues', 'chromatic'];
        scaleIds.concat(['none']).forEach((sid) => {
          const lbl = sid === 'none' ? 'Scale Off' : (SHORT_SCALE[sid] || sid);
          scalesBox.append(HX.h('button.sk-scale-btn' + (sid === songKey.scaleId ? '.on' : ''), {
            type: 'button',
            onclick: () => setSongKey(songKey.root, sid, true),
          }, lbl));
        });
      }
    }

    function setSongKey(root, scaleId, broadcast) {
      songKey.root = ((parseInt(root, 10) || 0) % 12 + 12) % 12;
      songKey.scaleId = scaleId || 'minor';
      try { localStorage.setItem('hx_song_key_scale', JSON.stringify(songKey)); } catch (e) {}
      if (S.session) {
        S.session.key = ROOTS[songKey.root];
        S.session.scale = songKey.scaleId === 'none' ? '' : songKey.scaleId;
      }
      renderSongKeyUI();
      if (broadcast) HX.emit('song-key', { root: songKey.root, scaleId: songKey.scaleId, source: 'topbar' });
    }
    HX.getSongKey = () => ({ root: songKey.root, scaleId: songKey.scaleId, label: ROOTS[songKey.root] + ' ' + (SHORT_SCALE[songKey.scaleId] || songKey.scaleId) });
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
      if (S.session) { S.session.key = ROOTS[songKey.root]; S.session.scale = songKey.scaleId === 'none' ? '' : songKey.scaleId; }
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
          const curVal = item.value != null ? String(item.value) : String(item.default != null ? item.default : '');
          let ctrl;
          if (Array.isArray(item.options) && item.options.length) {
            ctrl = HX.h('select.hx-ov-sel', {
              'aria-label': item.key,
              onchange: async (e) => {
                const nv = e.target.value;
                try {
                  const payload = {};
                  payload[item.key] = nv;
                  await postJson('/api/prefs', payload);
                  item.value = nv;
                  if (HX.toast) HX.toast('Saved ' + item.key + ' = ' + nv, 1600);
                } catch (err) {
                  if (HX.toast) HX.toast('Could not save preference: ' + err.message, 2400);
                }
              },
            }, ...item.options.map((opt) => HX.h('option', { value: String(opt), selected: String(opt) === curVal }, String(opt))));
            ctrl.value = curVal;
          } else {
            ctrl = HX.h('input.hx-ov-in', {
              type: 'text',
              value: curVal,
              'aria-label': item.key,
              onchange: async (e) => {
                const nv = e.target.value;
                try {
                  const payload = {};
                  payload[item.key] = nv;
                  await postJson('/api/prefs', payload);
                  item.value = nv;
                  if (HX.toast) HX.toast('Saved ' + item.key, 1600);
                } catch (err) {
                  if (HX.toast) HX.toast('Could not save preference: ' + err.message, 2400);
                }
              },
            });
          }
          wrap.append(HX.h('div.hx-ov-row', null,
            HX.h('div.hx-ov-row-info', null,
              HX.h('b', null, item.key),
              HX.h('p', null, item.ask || ''),
              item.why ? HX.h('small', null, item.why) : null),
            HX.h('div.hx-ov-row-ctl', null, ctrl)));
        });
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
                    const parts = node.textContent.split(/(?<=[.!?])\s+(?=[A-Z0-9"'])/);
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
              HX.h('span.hx-ov-tag', null, 'In HypnoMix Studio'),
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

      function renderStoreTab(pane, data) {
        const items = (data && data.items) || [];
        const status = (data && data.status) || {};
        let query = '', kindFilter = 'all';
        const kinds = ['all'].concat(Array.from(new Set(items.map((it) => it.kind).filter(Boolean))));
        const searchIn = HX.h('input.hx-ov-search', {
          type: 'search', placeholder: 'Search ' + items.length + ' free & open-source plug-ins, instruments & packs…', 'aria-label': 'Search Store',
          oninput: (e) => { query = e.target.value.trim().toLowerCase(); draw(); },
        });
        const pills = HX.h('div.hx-ov-pills');
        const grid = HX.h('div.hx-ov-grid');

        function drawPills() {
          pills.replaceChildren();
          kinds.forEach((kind) => {
            pills.append(HX.h('button.hx-ov-pill' + (kind === kindFilter ? '.on' : ''), {
              type: 'button',
              onclick: () => { kindFilter = kind; drawPills(); draw(); },
            }, kind === 'all' ? 'All (' + items.length + ')' : kind));
          });
        }
        function draw() {
          grid.replaceChildren();
          const filtered = items.filter((it) => {
            if (kindFilter !== 'all' && it.kind !== kindFilter) return false;
            if (!query) return true;
            return (String(it.name || '') + ' ' + String(it.kind || '') + ' ' + String(it.about || it.what || it.summary || '') + ' ' + String(it.vendor || it.creator || '') + ' ' + (Array.isArray(it.tags) ? it.tags.join(' ') : '')).toLowerCase().includes(query);
          });
          filtered.slice(0, 100).forEach((it) => {
            const st = status[it.id] || {};
            const installed = !!(st.installed || it.installed);
            const actBtn = HX.h('button.btn.sm' + (installed ? '' : '.primary'), {
              type: 'button',
              onclick: async () => {
                if (installed) {
                  HX.closeAppOverlay();
                  if (HX.toast) HX.toast(it.name + ' is installed — find it in the Studio Browser', 2200);
                  return;
                }
                actBtn.disabled = true;
                actBtn.textContent = 'Installing…';
                try {
                  await postJson('/api/store/install', { id: it.id });
                  actBtn.textContent = 'Queued ✓';
                  if (HX.toast) HX.toast('Installing ' + it.name + '…', 2400);
                } catch (err) {
                  actBtn.disabled = false;
                  actBtn.textContent = 'Install Free';
                  if (HX.toast) HX.toast('Store install: ' + err.message, 2600);
                }
              },
            }, installed ? 'Installed ✓' : 'Install Free');
            const fmts = Array.isArray(it.formats) && it.formats.length ? it.formats.join('/') : '';
            const metaLine = [it.vendor || it.creator, fmts, it.size, it.licence || it.license].filter(Boolean).join(' · ');
            grid.append(HX.h('div.hx-ov-card', null,
              HX.h('div.hx-ov-card-h', null,
                HX.h('b', null, it.name || it.id),
                HX.h('div.hx-ov-badges', null,
                  it.mpe ? HX.h('span.hx-ov-active-dot', null, 'MPE') : null,
                  HX.h('span.hx-ov-badge', null, it.kind || 'plugin'))),
              HX.h('p', null, it.about || it.what || it.summary || it.description || 'Free & open-source studio tool.'),
              HX.h('div.hx-ov-card-acts', null,
                HX.h('small', null, metaLine),
                actBtn)));
          });
        }
        drawPills();
        draw();
        pane.replaceChildren(HX.h('div.hx-ov-toolbar', null, searchIn), pills, grid);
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
              HX.h('b', null, 'HypnoMix Studio Engine'),
              HX.h('span.hx-ov-badge', null, eng.installed ? ('v' + eng.installed) : 'Ready')),
            HX.h('p', null, (eng.message || 'Built-in multi-track audio engine.') + ' App v' + (window.HX_VERSION || '1.0.0') + ' · ' + (st.platform || 'macOS') + '.'),
            HX.h('div.hx-ov-card-acts', null,
              HX.h('button.btn.sm.primary', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.settings) HX.settings.open('audio'); } }, '⚙ Audio & Buffer Settings'),
              HX.h('button.btn.sm', { type: 'button', onclick: () => { HX.closeAppOverlay(); if (HX.settings) HX.settings.open('plugins'); } }, 'Plug-In Scanner'))),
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
        appTitleEl = HX.h('b', null, 'HypnoMix');
        appSubEl = HX.h('small', null, 'Studio');
        appFullLink = HX.h('a.btn.sm.ghost', {
          href: '/#home', target: '_blank', rel: 'noopener',
          title: 'Open this screen in a separate browser tab',
        }, '↗ Full tab');
        const closeBtn = HX.h('button.btn.sm', {
          type: 'button', 'aria-label': 'Close overlay',
          onclick: () => HX.closeAppOverlay(),
        }, 'Close ×');

        const sidebar = HX.h('nav.hx-app-nav', { 'aria-label': 'HypnoMix sections' });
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
          role: 'dialog', 'aria-modal': 'true', 'aria-label': 'HypnoMix Studio overlay',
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
          const a = ev.target && ev.target.closest ? ev.target.closest('a[href^="/#"]') : null;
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

        asMenuBtn.addEventListener('click', async () => {
          if (asPop.hidden) return;
          asPop.replaceChildren(HX.h('div.top-pop-h', null, 'Loading LLMs…'));
          try {
            const d = await fetchJson('/api/chat/state');
            renderAsMenu(d && d.settings ? d.settings : d);
          } catch (err) {
            asPop.replaceChildren(HX.h('div.top-pop-h', null, 'Could not load LLMs'));
          }
        });
      }
    }

    /* ✦ Scan Mix + Mix A/B Compare buttons in topbar Row 1 */
    const scanBtn = HX.$('#btnTopScan');
    if (scanBtn) {
      scanBtn.addEventListener('click', () => {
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
        abBtn.textContent = 'A/B';
      }
      if (!silent && HX.toast) HX.toast('Mix A/B: A (processed mix restored)', 1600);
      if (HX.emit) HX.emit('param');
    }
    if (HX.onEnd) HX.onEnd(() => restoreMixAB(true));
    HX.on('session', () => {
      mixBypassSnap = null;
      if (abBtn) {
        abBtn.classList.remove('on');
        abBtn.setAttribute('aria-pressed', 'false');
        abBtn.textContent = 'A/B';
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
          if (HX.emit) HX.emit('param');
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
    let lastValT = 0;
    if (HX.onFrame && fillL && fillR) {
      HX.onFrame((beat, dt, now) => {
        const ms = S.session && S.session.master;
        if (!ms || !ms.meter) return;
        const pL = HX.meterPos ? HX.meterPos(ms.meter.l) : 0;
        const pR = HX.meterPos ? HX.meterPos(ms.meter.r) : 0;
        fillL.style.width = Math.round(pL * 100) + '%';
        fillR.style.width = Math.round(pR * 100) + '%';
        if (clipDot) clipDot.classList.toggle('on', !!(ms.meter.clip || ms.meter.pk > -0.1));
        if (valEl && now - lastValT > 140) {
          lastValT = now;
          const liveM = HX.liveEngine && HX.liveEngine.master;
          if (liveM && typeof liveM.s === 'number' && Number.isFinite(liveM.s)) {
            valEl.textContent = liveM.s.toFixed(1) + ' LU';
          } else {
            const pk = Math.max(Number.isFinite(ms.meter.l) ? ms.meter.l : -100, Number.isFinite(ms.meter.r) ? ms.meter.r : -100);
            valEl.textContent = pk <= -68 ? '–' : (pk >= 0 ? '+' + pk.toFixed(1) : pk.toFixed(1)) + ' dB';
          }
        }
      });
    }
  }

  /* ── shared Ableton-style right-click context menu (used by Arrange, Session, Mixer & Devices) ── */
  HX.STUDIO_COLORS = ['#d9967a', '#d4a373', '#c8b37c', '#93b39a', '#8eaab8', '#a9a0c4', '#b098f0', '#c88c9e', '#88a69e', '#9aa3ad'];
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
    menu._scroll = () => HX.closeContextMenu();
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

  /* ── Single-row Top Bar Row 1 overflow folders (keeps #viewTabs dead-center in the 3-column grid) ── */
  {
    const topLeft = HX.$('#topbarLeft');
    const topRight = HX.$('#topbarRight');
    const ovs = [];
    if (topLeft && HX.bindToolbarOverflow) ovs.push(HX.bindToolbarOverflow(topLeft, { keepFirst: 1, label: 'Mix' }));
    if (topRight && HX.bindToolbarOverflow) ovs.push(HX.bindToolbarOverflow(topRight, { keepFirst: 1, label: 'More' }));
    const reflowRow1 = () => ovs.forEach((ov) => ov && ov.reflow && ov.reflow(true));
    if (HX.on && ovs.length) {
      HX.on('low-latency', reflowRow1);
      HX.on('scale', reflowRow1);
      HX.on('session', reflowRow1);
      HX.on('live', reflowRow1);
    }
  }

  /* ── adaptive topbar overflow: promote as many Studio ▾ controls onto the centered transport row as fit ── */
  {
    const transportEl = HX.$('#transport');
    const menuWrap = HX.$('#transportMenuWrap');
    const popEl = HX.$('#transportPop');
    const moreBtn = HX.$('#btnTransportMore');
    const PROMOTE_IDS = [
      'btnFollow', 'btnDraw', 'btnClearSolo',
      'btnPunchIn', 'btnPunchOut',
      'btnMidiKbd', 'btnCaptureMidi', 'btnLink', 'btnLinkStartStop', 'btnSyncOpts',
    ];
    if (transportEl && menuWrap && popEl && moreBtn && transportEl.insertBefore) {
      const extras = HX.h('div.transport-extras#transportExtras');
      extras.hidden = true;
      transportEl.insertBefore(extras, menuWrap);

      const slots = PROMOTE_IDS.map((id) => {
        const el = document.getElementById(id);
        if (!el || !el.parentElement) return null;
        return { id, el, homeRow: el.parentElement, nextSib: el.nextSibling };
      }).filter(Boolean);

      const restoreToPop = (slot) => {
        if (slot.el.parentElement === slot.homeRow) return;
        if (slot.nextSib && slot.nextSib.parentElement === slot.homeRow) {
          slot.homeRow.insertBefore(slot.el, slot.nextSib);
        } else {
          slot.homeRow.appendChild(slot.el);
        }
      };

      const syncPopSections = () => {
        const children = Array.from(popEl.children || []);
        let curHead = null, headHasVisible = false;
        const flushHead = () => { if (curHead) curHead.hidden = !headHasVisible; };
        children.forEach((ch) => {
          if (ch.classList && ch.classList.contains('top-pop-h')) {
            flushHead();
            curHead = ch;
            headHasVisible = false;
          } else if (ch.classList && ch.classList.contains('top-pop-row')) {
            const hasActiveBtn = Array.from(ch.children || []).some((c) => !c.hidden && c.tagName !== 'LABEL' && c.id !== 'countInSel');
            const hasCountIn = !!ch.querySelector && !!ch.querySelector('#countInSel') && !document.getElementById('topCountIn');
            const showRow = hasActiveBtn || hasCountIn;
            ch.hidden = !showRow;
            if (showRow) headHasVisible = true;
          }
        });
        flushHead();
      };

      let syncing = false;
      const syncTransportOverflow = () => {
        if (syncing || !transportEl.getBoundingClientRect || transportEl.clientWidth <= 0) return;
        syncing = true;
        try {
        const avail = Math.floor(transportEl.clientWidth) - 16;
        const cs = typeof getComputedStyle === 'function' ? getComputedStyle(transportEl) : null;
        const gap = Math.max(2, parseFloat((cs && (cs.columnGap || cs.gap)) || '4') || 4);

        /* Measure core visible transport controls (everything except extras + Studio ▾) */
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

        /* Temporarily place all promotable controls into extras so we can measure exact widths at current zoom */
        extras.hidden = false;
        slots.forEach((s) => { if (s.el.parentElement !== extras) extras.appendChild(s.el); });
        const itemWidths = slots.map((s) => Math.ceil(s.el.getBoundingClientRect().width));

        const wasMenuHidden = menuWrap.hidden;
        menuWrap.hidden = false;
        const menuW = Math.ceil(menuWrap.getBoundingClientRect().width) || 68;
        menuWrap.hidden = wasMenuHidden;

        const allExtrasW = itemWidths.reduce((a, b) => a + b, 0) + Math.max(0, slots.length - 1) * gap;
        const fitsAll = coreW + (slots.length ? gap + allExtrasW : 0) <= avail;

        let overflowCount = 0;
        if (fitsAll) {
          /* Every Studio control fits neatly on the centered transport bar — no dropdown needed */
          transportEl.classList.add('adaptive-row');
          extras.hidden = slots.length === 0;
          menuWrap.hidden = true;
          popEl.hidden = true;
          moreBtn.setAttribute('aria-expanded', 'false');
        } else {
          /* Core controls + Studio ▾ check: reserve space for core + gap + extras + gap + menu */
          const roomForExtras = avail - coreW - gap * 2 - menuW;
          if (roomForExtras <= 0) {
            transportEl.classList.remove('adaptive-row');
            slots.forEach(restoreToPop);
            overflowCount = slots.length;
            extras.hidden = true;
            menuWrap.hidden = false;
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
            extras.hidden = kept === 0;
            menuWrap.hidden = overflowCount === 0;
            /* Post-layout guard: never let Studio ▾ or any promoted button exceed the transport bar's right edge */
            const trRight = transportEl.getBoundingClientRect().right;
            while (extras.lastElementChild && (transportEl.scrollWidth > transportEl.clientWidth + 0.5 || (!menuWrap.hidden && menuWrap.getBoundingClientRect().right > trRight + 0.5))) {
              const last = slots.find((s) => s.el === extras.lastElementChild);
              if (!last) break;
              restoreToPop(last);
              overflowCount++;
              menuWrap.hidden = false;
            }
            extras.hidden = extras.childElementCount === 0;
            if (transportEl.scrollWidth > transportEl.clientWidth + 0.5 || (!menuWrap.hidden && menuWrap.getBoundingClientRect().right > trRight + 0.5)) {
              transportEl.classList.remove('adaptive-row');
            }
            if (overflowCount === 0) {
              popEl.hidden = true;
              moreBtn.setAttribute('aria-expanded', 'false');
            }
          }
        }
        syncPopSections();
        } finally {
          syncing = false;
        }
      };

      HX.syncTransportOverflow = syncTransportOverflow;
      const scheduleOverflow = () => {
        if (typeof requestAnimationFrame === 'function') requestAnimationFrame(syncTransportOverflow);
        else syncTransportOverflow();
      };
      if (typeof ResizeObserver === 'function') {
        const ro = new ResizeObserver(syncTransportOverflow);
        ro.observe(transportEl);
        const loudEl = HX.$('#loudField');
        if (loudEl) ro.observe(loudEl);
      }
      if (typeof MutationObserver === 'function') {
        const loudEl = HX.$('#loudField');
        if (loudEl) {
          new MutationObserver(syncTransportOverflow).observe(loudEl, {
            attributes: true, attributeFilter: ['hidden', 'style', 'class'],
            childList: true, characterData: true, subtree: true,
          });
        }
      }
      window.addEventListener('resize', scheduleOverflow);
      if (HX.on) {
        HX.on('scale', scheduleOverflow);
        HX.on('theme', scheduleOverflow);
        HX.on('live', scheduleOverflow);
      }
      if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
        document.fonts.ready.then(scheduleOverflow);
      }
      scheduleOverflow();
    }
  }

  /* ── transport bar ── */
  HX.$('#btnPlay').addEventListener('click', () => HX.toggle());
  HX.$('#btnStop').addEventListener('click', () => HX.stop());
  HX.$('#btnStart').addEventListener('click', () => HX.locate(0));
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
  const btnAutoMode = HX.$('#btnAutoMode');
  if (btnAutoMode) btnAutoMode.addEventListener('click', () => { if (HX.auto && HX.auto.toggleMode) HX.auto.toggleMode(); });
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
    startInlineEdit(tempoField, tempoEl, S.session.tempo.toFixed(2), (v) => HX.tempo.setBpm(v));
  }
  function openMeterEdit() {
    if (!HX.tempo.canEditMeter()) { HX.toast('Time signature editing is not yet available in Studio.', 3600); return; }
    const m = S.session.meter || S.session.sig || [4, 4];
    startInlineEdit(meterField, timeSigEl, m[0] + '/' + m[1], (v) => HX.tempo.setMeter(v));
  }

  HX.dragY(tempoField, () => {
    tempoBefore = S.session.tempo; tempoMoved = 0;
    if (!HX.tempo.canEditTempo()) HX.toast('Tempo editing is not yet available in Studio.', 3600);
  }, (dy, fine) => {
    if (!HX.tempo.canEditTempo() || tempoField.classList.contains('editing')) return;
    tempoMoved += Math.abs(dy);
    if (tempoMoved < 2) return;
    const next = HX.clamp(Math.round((S.session.tempo + dy * (fine ? 0.01 : 0.25)) * 100) / 100, HX.tempo.MIN_BPM, HX.tempo.MAX_BPM);
    HX.tempo.previewBpm(next);
  }, () => {
    if (tempoField.classList.contains('editing') || !HX.tempo.canEditTempo()) return;   // a locked field said why on the press
    if (tempoMoved < 2) { openTempoEdit(); return; }
    if (S.session.tempo !== tempoBefore) HX.tempo.setBpm(S.session.tempo);
    else HX.tempo.endPreview();                                                        // dragged back to where it was: nothing to send
  });
  tempoField.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openTempoEdit(); } });
  meterField.addEventListener('click', () => openMeterEdit());
  meterField.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openMeterEdit(); } });
  if (btnTap) btnTap.addEventListener('click', () => HX.tempo.tap());

  const bbtEl = HX.$('#posBBT'), timeEl = HX.$('#posTime');
  if (HX.cpuMeter) HX.cpuMeter.init();
  HX.onFrame((beat, dt, now) => {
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
    document.title = (dirty ? '● ' : '') + 'HypnoMix Studio';
  }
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
      if (HX.api.inApp) await HX.api.post('/api/daw/save', {}); else await HX.mcp.save();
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
        opts.after && opts.after(st);
        return st;
      } catch (e) {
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
    if (tbEl) new ResizeObserver(syncNoEngineTop).observe(tbEl);
  }
  window.addEventListener('resize', syncNoEngineTop);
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
    el.textContent = app + (app && eng ? ' · ' : '') + (eng ? 'engine ' + eng : '');
    el.hidden = !el.textContent;
  }
  function setConn(state, label) {
    syncVersion();
    btnC.classList.remove('on', 'busy', 'err'); if (state) btnC.classList.add(state);
    HX.$('#connectLabel').textContent = label;
    const es = HX.$('#engineStatus');
    if (pop && pop.stEl) pop.stEl.textContent = state === 'on' ? 'Engine running · connected' : state === 'busy' ? label : pop.stEl.textContent;   /* an open Engine panel follows the connection */
    es.classList.toggle('on', state === 'on');
    es.textContent = state === 'on' ? 'MCP · ' + HX.engineLabel(HX.mcp.serverInfo) + ' · ' + HX.mcp.tools.length + ' tools · ' + S.session.sampleRate / 1000 + ' kHz · ' + (HX.liveEngine.stream && HX.liveEngine.stream.live ? 'meters streaming' : HX.liveEngine.metersLive ? 'meters live' : 'meters simulated (no meters_get)')
      : state === 'busy' ? label
      : HX.mode === 'demo' ? 'Demo song · made up: it plays no sound, saves nothing and sends nothing to an engine'
      : HX.mode === 'noengine' ? (HX.api.inApp ? 'No engine connected' : 'Opened outside the HypnoMix app: only the demo song')
      : es.textContent;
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
  function focusables(root) {
    return [...root.querySelectorAll('button, input, textarea, select, a[href], [tabindex]:not([tabindex="-1"])')].filter((el) => !el.disabled && !el.hidden);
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
  const mkBtn = (label, cls, fn) => h('button.btn' + (cls ? '.' + cls : ''), { type: 'button', onclick: fn }, label);
  /* lasting notice banner (e.g. unsaved edits lost after a crash restart): stays until dismissed or the next save */
  function showEngineNotice(text) {
    const bar = HX.$('#engineNotice');
    if (!bar) return;
    if (!text) { bar.hidden = true; bar.replaceChildren(); return; }
    const dismiss = h('button.link-btn', { type: 'button', onclick: () => { bar.hidden = true; bar.replaceChildren(); } }, 'Dismiss');
    bar.replaceChildren(h('span', null, text), dismiss);
    bar.hidden = false;
  }
  function clearEngineNotice() { showEngineNotice(''); }
  HX.showEngineNotice = showEngineNotice;
  HX.on('saved', clearEngineNotice);

  /* the no-engine screen: what is missing, and the ways on (look again, start the engine, the demo song by choice) */
  let noEngSig = '';
  function renderNoEngine(st) {
    const sig = st ? [!!st.binary, st.state, st.error, !!st.connected, !!(st.session || st.new), JSON.stringify(st.addon || {})].join('|') : 'looking';
    if (sig === noEngSig) return;
    noEngSig = sig;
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
          if (now.notice) showEngineNotice(now.notice);
        } catch (e) { setConn(null, idleLabel()); HX.toast((isNew ? 'Could not make the session: ' : 'Could not open it: ') + e.message, 8000); }
        finally { watchEngine.busy = false; HX.mcp._starting = false; setTimeout(() => watchEngine(), 300); }
      };
      where.addEventListener('keydown', e => { if (e.key === 'Enter') go(!!enterNew); });   /* Enter: New on the no-session screen, Open on the failed one */
      return { where, go };
    };
    if (st.state === 'starting') {
      /* the engine is on its way (a New or Open is waiting for it): the same state as the top bar, and nothing to press but Look again */
      const nm = st.new ? st.new[1] : st.session ? st.session.split('/').pop() : '';
      title.textContent = 'Starting the engine' + (nm ? ' and ' + (st.new ? 'creating ' : 'opening ') + nm : '') + '…';
      body.textContent = 'This can take a little while the first time. The page connects by itself when the engine is ready. The demo song is made up: it plays no sound, saves nothing and sends nothing.';
      btns.replaceChildren(again, demo);
    } else if (st.connected && st.state === 'running') {
      /* the engine is up and the page is on its way in (after a reload): not "not running", which the top bar would contradict */
      title.textContent = 'Connecting to the engine…';
      body.textContent = 'The engine is running. The page connects by itself in a moment.';
      btns.replaceChildren(again, demo);
    } else if (st.binary && !(st.session || st.new)) {
      /* the engine starts with a session, so with none known "Start" can only fail: offer the two ways to get one */
      title.textContent = 'No session is open yet';
      body.textContent = 'HypnoMix Studio starts its engine when a session is open. Make a new one, or open one you already have: type where it goes (or where it is) below. The demo song is made up: it plays no sound, saves nothing and sends nothing.';
      const { where, go } = makePathControls('~/Music/HypnoMix/My Song', true);
      btns.replaceChildren(where, mkBtn('New session', 'primary', () => go(true)), mkBtn('Open session', '', () => go(false)), again, demo);
    } else if (st.binary && st.state === 'failed') {
      /* failed to start (e.g. session path moved or renamed): let the person open another session right here */
      title.textContent = 'The engine could not start';
      body.textContent = 'The session could not be opened. Type the path of a session to open (or a folder and name for a new one) below, or try starting again.';
      const { where, go } = makePathControls(st.session || '~/Music/HypnoMix/My Song', false);
      btns.replaceChildren(where, mkBtn('Open session', 'primary', () => go(false)), mkBtn('New session', '', () => go(true)), mkBtn('Start the engine', '', () => startAgain()), again, demo);
    } else if (st.binary) {
      title.textContent = 'The engine is not running';
      body.textContent = 'The DAW view shows and edits what the HypnoMix Studio engine has open: it plays, records and saves nothing by itself. Start the engine, then open or make a session. The demo song is made up: it plays no sound, saves nothing and sends nothing.';
      btns.replaceChildren(mkBtn('Start the engine', 'primary', () => startAgain()), again, demo);
    } else {
      const ad = st.addon || {};
      if (st.studio_supported === false || ad.supported === false || !ad.available) {
        title.textContent = 'HypnoMix Studio is for Apple-silicon Macs only';
        body.textContent = ad.message || 'HypnoMix Studio is coming later for this computer; HypnoMix Standalone works with Live, REAPER or another DAW.';
        const standalone = mkBtn('Open Standalone', 'primary', () => { location.href = '/'; });
        btns.replaceChildren(standalone, again, demo);
      } else {
        title.textContent = 'There is no engine on this computer';
        body.textContent = 'The DAW view drives the HypnoMix Studio engine, a separate audio program (under the GNU General Public License) that is not part of the app: it is added from Setup, only when you choose to. '
          + 'It is ready to add: press Add HypnoMix Studio (about 100 MB, fetched once and checked against a fingerprint), or use Setup → Extras. '
          + 'If you run an engine in a window of its own, switch on Preferences → Control Surfaces → MCPHttp there and press Look again. The demo song is made up: it plays no sound, saves nothing and sends nothing.';
        const add = mkBtn('Add HypnoMix Studio', 'primary', async () => {
          try { await HX.api.post('/api/setup/engine/install', {}); HX.toast('Adding HypnoMix Studio: the progress is in Setup → Extras', 6000); }
          catch (e) { HX.toast(e.message, 6000); }
        });
        btns.replaceChildren(add, again, demo);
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
    /* Load demo song with AI Chat + Devices visible in the bottom bar by default */
    S.ui.bottom = 'devices';
    if (S.ui.view !== 'record' && S.ui.view !== 'dj') {
      app.classList.remove('dock-min', 'bottom-min', 'as-clip-hide', 'as-view-hide');
      HX.prefs.set('dockMin', false);
      HX.prefs.set('bottomMin', false);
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
  /* Connected: the page reads the session and drives the engine through the app (POST /mcp). */
  async function connectNow() {
    setConn('busy', 'Connecting…');
    HX.mcp._starting = false;                      // the app says the engine is up: calls go through again (a poll may have seen "starting")
    await HX.mcp.connect();
    await HX.loadFromEngine();
    HX.userMock = false; HX.dirty = false; dirtyAt = performance.now();
    setMode('engine');
    setConn('on', 'Engine'); HX.startPoll();
    HX.$('#sessionName').textContent = S.session.name;
    if (HX.refreshSnapshots) HX.refreshSnapshots().catch(() => {});
    HX.toast('Connected to ' + S.session.name);
    setTimeout(() => watchEngine(), 300);          // the app's own count of unsaved changes
  }
  HX.connectEngine = connectNow;
  const engLine = (st) => !st ? '' : ({ running: 'Engine running', attached: 'Attached to a HypnoMix Studio window', starting: 'Engine starting…',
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
  /* another DAW's project (.als, .logicx, .ptx, .dawproject, .rpp, .aaf, .mid) -> a NEW session beside it, then open
     it (asked first, like Open). The server runs it as a job (POST /api/daw/import, then GET ?job=); the project is
     only read. `allowOutside`: also copy audio the project points to outside its folder (left out by default).
     Resolves to the new session's path, or null. */
  HX.importProject = async function (path, allowOutside) {
    path = String(path || '').trim();
    if (!path) throw new Error('type or choose the project to import');
    const name = path.replace(/\/+$/, '').split('/').pop();
    const job = await HX.api.post('/api/daw/import', { path, allow_outside: !!allowOutside });
    HX.toast('Importing ' + name + '… (the project is only read)', 6000);
    let st = job;
    for (let i = 0; st.state === 'running' && i < 7200; i++) {
      await new Promise((ok) => setTimeout(ok, 1500));
      st = await HX.api.get('/api/daw/import?job=' + encodeURIComponent(job.job));
    }
    if (st.state !== 'done') throw new Error(st.error || ('the import is ' + st.state));
    HX.log('mcp', 'import · ' + st.summary);
    const open = await HX.dialog({ title: 'Imported ' + name, cancel: false,
      body: [st.summary + '.', 'The new session is ' + st.session + '. What was left out or changed, and what the file type could not carry (plug-ins, instruments, automation…), is listed in IMPORT-REPORT.md beside it.'],
      buttons: [{ label: 'Not now', value: false }, { label: 'Open it', value: true, focus: true }] });
    if (!open) return st.session;
    if (HX.drumKit) HX.drumKit.pending = true;      /* its drum tracks get the default kit once it is open (browser.js) */
    if (HX.api.inApp && HX.menuSession) await HX.menuSession({ op: 'open', path: st.session });
    return st.session;
  };
  /* the Mac app's File → New Session… / Open Session… / Import Project… (Hypnomix.swift calls this with what its file panel chose) */
  HX.menuSession = async function (req) {
    if (req && req.op === 'import') {
      try { await HX.importProject(req.path, req.allow_outside === '1'); } catch (e) { HX.toast('Could not import: ' + e.message, 8000); HX.log('err', 'import · ' + e.message); }
      return;
    }
    if (!HX.api.inApp || !req || (req.op !== 'open' && req.op !== 'new')) return;
    const isNew = req.op === 'new';
    const what = isNew ? 'make the new session ' + req.name : 'open ' + String(req.path || '').split('/').filter(Boolean).pop();
    try {
      const st = await HX.guardedPost(isNew ? '/api/daw/new' : '/api/daw/open', isNew ? { folder: req.folder, name: req.name } : { path: req.path },
        'To ' + what + ', the engine closes ' + S.session.name + '.',
        { before: () => { watchEngine.busy = true; HX.mcp._starting = true; setConn('busy', isNew ? 'Making…' : 'Opening…'); } });
      if (st == null) return;                     // cancelled: nothing was touched
      if (!st.connected) throw new Error(st.error || ('the engine is ' + st.state));
      HX.mcp.disconnect();
      HX.engineLost = false; HX.userMock = false; HX.mcp._starting = false;
      await connectNow();
      watchEngine.pid = st.pid;
      if (st.notice) showEngineNotice(st.notice);
    } catch (e) {
      const now = await HX.api.get('/api/daw/state').catch(() => null);
      if (now && now.connected && HX.mcp.connected) setConn('on', 'Engine');   /* refused before the engine was touched */
      else if (HX.mcp.connected) { HX.mcp.disconnect(); setConn('err', 'Start'); HX.engineLost = true; }
      else setConn(null, idleLabel());
      HX.toast('Could not ' + what + ': ' + e.message, 6000); HX.log('err', 'session · ' + e.message);
    } finally { watchEngine.busy = false; HX.mcp._starting = false; }
  };
  /* from the engine's session to the demo song: asked first (nothing is closed in the engine; the page stops showing it and stops its transport) */
  async function showDemoInstead() {
    closePop();
    const yes = await HX.dialog({ title: 'Show the demo song instead?', cancel: false,
      body: ['This page will stop showing “' + S.session.name + '”. The engine keeps it open, with nothing closed or lost; the page stops the engine’s transport first.', 'The demo song is made up: it plays no sound and saves nothing.'],
      buttons: [{ label: 'Cancel', value: false, focus: true }, { label: 'Show the demo song', value: true }] });
    if (!yes) return;
    try { await HX.mcp.stop(); } catch (e) {}
    leaveEngine(true);
    HX.toast('Showing the demo song: Connect (top right) brings the engine’s session back');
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
    const stEl = h('pre.eng', null, HX.api.inApp ? 'Asking the app…' : 'Opened outside the HypnoMix app: only the demo song.');
    const go = h('button.btn.primary', { type: 'button' }, 'Connect');
    const sess = h('input', { placeholder: '/path/to/Song/Song.ardour (or a project to import)', spellcheck: 'false', 'aria-label': 'Session or project path' });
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
      btn('Start', () => HX.api.post('/api/daw/start', {}).then((st) => { if (st.connected) HX.engineLost = false; else if (st.state === 'stopped' && st.error) throw new Error(st.error); return st; }), 'Start the HypnoMix Studio engine (or use a HypnoMix Studio window that is already running)'),
      btn('Restart', panelGuarded((before) => HX.guardedPost('/api/daw/restart', {}, 'Restarting the engine closes the open session; it opens again from its saved file.', { before }), 'Restarting…'), 'Stop the engine and start it again on the same session'),
      btn('Stop', stopEngine, 'Stop the engine the app started (a HypnoMix Studio window is only let go of)'),
      btn('Open', () => panelGuarded((before) => HX.guardedPost('/api/daw/open', { path: sess.value.trim() }, 'Opening another session closes this one.', { before }), 'Opening…')(), 'Open this session in the engine'),
      btn('New', () => { const f = HX.splitNewPath(sess.value); return panelGuarded((before) => HX.guardedPost('/api/daw/new', f, 'Making a new session closes this one.', { before }), 'Making…')(); }, 'Make a new session: type the folder and the new name, e.g. ~/Music/New Song'),
      btn('Import project…', () => { const ao = outside.checked; closePop(); HX.importProject(sess.value, ao).catch((e) => HX.toast('Could not import: ' + e.message, 8000)); return null; }, 'Import a project from another DAW (.als, .logicx, .dawproject, .rpp, .mid; .ptx and .aaf with the HypnoMix Studio add-on) as a new session beside it, or beside its folder'),
      ...(HX.batchd ? HX.batchd.templateButtons(sess, act, closePop) : [])) : null;
    const startBtn = HX.api.inApp ? ctl.firstChild : null;
    popReturn = document.activeElement || btnC;
    pop = h('div.connect-pop', { role: 'dialog', 'aria-label': 'The HypnoMix Studio engine', style: { top: r.bottom + 6 + 'px', left: Math.min(Math.max(8, r.left), Math.max(8, innerWidth - 328)) + 'px' } },
      h('b', { style: { color: 'var(--tx0)' } }, 'The HypnoMix Studio engine'),
      h('p', null, 'The app runs the engine and passes this page’s calls to it (POST /mcp). Without the engine program, it uses a HypnoMix Studio window that is already open with Preferences → Control Surfaces → MCPHttp on.'),
      stEl, logEl, HX.api.inApp ? sess : null, ctl, outsideRow, err,
      h('div.row', null, viewLogBtn, h('button.btn', { type: 'button', onclick: () => closePop(true) }, 'Close'),
        connected ? h('button.btn', { type: 'button', onclick: showDemoInstead, 'data-info': 'Leave the engine’s session and show the made-up demo song (asks first)' }, 'Show the demo song') : null,
        connected ? null : go));
    document.body.append(pop);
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
      if (st.binary && !(st.session || st.new) && !st.connected) {     /* the engine starts with a session: Start and Connect can only fail */
        for (const b of [startBtn, go]) if (b) { b.disabled = true; b.title = NOSESS; b.dataset.info = NOSESS; }
        err.textContent = NOSESS;
      }
    }).catch((e) => { stEl.textContent = e.message; });
  });
  /* in the app: connect by itself once the engine is up (unless you chose the demo), and say when it goes */
  async function watchEngine() {
    if (!HX.api.inApp) return;
    const t0 = performance.now();
    try {
      const st = await HX.api.get('/api/daw/state');
      HX.engineState = st;
      if (st.addon && (st.addon.installed || st.addon.version)) {
        const v = String(st.addon.installed || st.addon.version).trim();
        if (v && v !== HX.engineVersion) { HX.engineVersion = v; syncVersion(); }
      }
      if (st.addon && st.addon.needs_update && !watchEngine.toldUpdate) {      /* a newer engine is wanted by this version of the app */
        watchEngine.toldUpdate = true;
        HX.toast(st.addon.message + ' Setup → Extras has the button.', 12000);
      }
      if (typeof st.dirty === 'boolean' && t0 > dirtyAt && HX.mcp.connected) { HX.dirty = st.dirty; syncSave(); }   // the app's count, unless an edit was made since this was asked
      if (watchEngine.busy) return;           /* a connect (or File → Open / New Session) is under way */
      if (!st.notice) { watchEngine.said = ''; clearEngineNotice(); }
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
          if (st.notice && watchEngine.said !== st.notice) { watchEngine.said = st.notice; showEngineNotice(st.notice); }
        } catch (e) { HX.mcp.disconnect(); setConn('err', idleLabel()); HX.log('err', 'connect · ' + e.message); }
        watchEngine.busy = false;
      }
      if (st.connected && HX.mcp.connected && watchEngine.pid && st.pid !== watchEngine.pid) {
        /* the engine was started again (after a crash): it reopened the saved session, so read it again */
        try {
          await HX.loadFromEngine();
          HX.dirty = false; dirtyAt = performance.now(); syncSave();
          setConn('on', 'Engine');
          if (st.notice && watchEngine.said !== st.notice) { watchEngine.said = st.notice; showEngineNotice(st.notice); }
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
    } catch (e) { if (HX.mode === 'noengine') renderNoEngine({ state: 'stopped', binary: null, error: 'The HypnoMix app did not answer: ' + e.message }); }
  }
  setInterval(watchEngine, 3000);
  setTimeout(watchEngine, 300);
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
      e.preventDefault();
      if (e.key === '0') {
        if (HX.setScale) HX.setScale('xlarge');
      } else if (HX.setUiScaleValue && HX.getUiScaleValue) {
        const step = (e.key === '-' || e.key === '_') ? -0.10 : 0.10;
        const nv = HX.setUiScaleValue(HX.getUiScaleValue() + step);
        if (HX.toast) HX.toast('UI Zoom: ' + Math.round(nv * 100) + '%', 1400);
      }
      return;
    }
    if (HX.noEngineScreen()) return;
    if (HX.modalOpen()) {
      const openOverlay = (id) => {
        const el = typeof document.querySelector === 'function' ? document.querySelector('#' + id + ':not([hidden])') : HX.$('#' + id);
        return (el && !el.hidden) ? el : null;
      };
      const o = openOverlay('helpOverlay');
      const eo = openOverlay('exportOverlay');
      const so = openOverlay('settingsOverlay');
      const ao = openOverlay('appOverlay');
      if (e.key === 'Tab') {
        if (ao) trapTab(ao, e);
        else if (so) trapTab(so, e);
        else if (eo) trapTab(eo, e);
        else if (o) trapTab(o, e);      // a Tab inside the list stops at shortcuts.js's own handler; this one is for the rest
        else if (pop) trapTab(pop, e);
      } else if (e.key === 'Escape') {
        const crOv = HX.$('.cr-part-ov');
        const devOv = HX.$('.dev-win-ov');
        if (crOv) { e.preventDefault(); if (HX.closeAiPartModal) HX.closeAiPartModal(); else crOv.remove(); }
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
    if (mod && e.key.toLowerCase() === 'k') { e.preventDefault(); return HX.focusAssistant(); }
    if (mod && e.altKey && e.code === 'KeyA' && !e.shiftKey) { e.preventDefault(); return HX.toggleDock(); }
    if (mod && e.altKey && !e.shiftKey && e.key.toLowerCase() === 't') { e.preventDefault(); HX.toggleTopbar(); return; }
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'm' && (!HX.getKeymap || HX.getKeymap() === 'ableton')) {   /* MIDI Map: the Live-style keymap only (FL/Logic-style use ⌘M) */ e.preventDefault(); const b = HX.$('#btnMidiMap'); if (b) b.click(); return; }
    if (mod && !e.altKey && !e.shiftKey && e.key === '7' && HX.getGenerativeMode && HX.getGenerativeMode()) { e.preventDefault(); HX.setView('create'); return; }
    if (mod && !e.altKey && e.key.toLowerCase() === 'f') {
      e.preventDefault();
      if (app.classList.contains('browser-min') && HX.toggleBrowser) HX.toggleBrowser();
      else app.classList.remove('browser-min');
      return HX.browserSearch.focus();
    }
    if (typing()) return;
    if (!mod && !e.shiftKey && e.key === 'Tab') {
      e.preventDefault();
      if (e.repeat) return;
      const prevView = S.ui.view;
      HX.toggleSessionArrange();
      latchStart('tab', () => { if (S.ui.view !== prevView) HX.setView(prevView); });
      return;
    }
    if ((e.key === ' ' || e.key === 'Enter') && keyboardControl()) return;           /* the focused control answers */
    if (act('switchView')) { e.preventDefault(); return HX.toggleSessionArrange(); }
    if (act('rename')) { e.preventDefault(); return HX.renameSelectedTrack && HX.renameSelectedTrack(); }
    if (mod && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'l') { e.preventDefault(); return HX.loopToSelectedClip && HX.loopToSelectedClip(); }
    if (act('addAudioTrack')) { e.preventDefault(); return HX.addTrack && HX.addTrack('audio'); }
    if (act('addMidiTrack')) { e.preventDefault(); return HX.addTrack && HX.addTrack('midi'); }
    if (mod && e.altKey && !e.shiftKey && e.code === 'KeyT') { e.preventDefault(); return HX.addTrack && HX.addTrack('bus'); }
    if (mod && e.altKey && e.code === 'KeyN' && !e.shiftKey) { e.preventDefault(); return HX.openAddTrackMenu && HX.openAddTrackMenu(); }
    if (act('undo')) { e.preventDefault(); return HX.undo(); }
    if (act('redo')) { e.preventDefault(); return HX.redo(); }
    if (mod && e.altKey && e.code === 'KeyP') { e.preventDefault(); return HX.toggleBottom(); }
    if (act('browser')) { e.preventDefault(); HX.toggleBrowser(); return; }
    if (act('play')) { e.preventDefault(); return HX.toggle(); }
    if (act('record')) { e.preventDefault(); return HX.toggleRec(); }
    if (act('loop')) { e.preventDefault(); return HX.toggleLoop(); }
    if (act('metronome')) { e.preventDefault(); return HX.toggleMetro(); }
    if (act('help')) { e.preventDefault(); return HX.showHelp(); }
    if (mod && /^[1-6]$/.test(e.key)) { e.preventDefault(); return HX.setView(['arrange', 'session', 'mixer', 'review', 'record', 'dj'][+e.key - 1]); }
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
      const trackId = sel.id, prevSolo = !!sel.solo, name = sel.name;
      HX.edit({ trackId, param: 'solo' }, !prevSolo, (prevSolo ? 'Unsolo ' : 'Solo ') + name);
      latchStart('s', () => { const cur = HX.track(trackId); if (cur && !!cur.solo !== prevSolo) HX.edit({ trackId, param: 'solo' }, prevSolo, (prevSolo ? 'Unsolo ' : 'Solo ') + cur.name); });
      return;
    }
    switch (true) {
      case k === 'Home' || k === 'Enter': e.preventDefault(); HX.locate(0); break;
      case k === 'End': HX.locate(S.session.lengthBeats - 4); break;
      case k === 'ArrowLeft': e.preventDefault(); HX.locate(Math.max(0, Math.floor(beat / 4 - (e.shiftKey ? 4 : 1) + 0.001) * 4)); HX.scrollToBeat(HX.pos()); break;
      case k === 'ArrowRight': e.preventDefault(); HX.locate((Math.floor(beat / 4 + 0.001) + (e.shiftKey ? 4 : 1)) * 4); HX.scrollToBeat(HX.pos()); break;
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
      case (k === 'a' || k === 'A') && !e.altKey && !e.shiftKey && S.ui.view === 'arrange' && !!(HX.auto && HX.auto.setMode): {
        e.preventDefault();
        if (e.repeat) break;
        const prevMode = !!HX.auto.mode;
        HX.auto.setMode(!prevMode);
        latchStart('a', () => { if (HX.auto && !!HX.auto.mode !== prevMode) HX.auto.setMode(prevMode); });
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
  HX.on('session-light', () => { HX.renderArrangeHeaders(); HX.mountMixer(); });
  HX.on('live', () => { if (HX.mcp.connected) setConn('on', 'Engine'); });
  HX.on('session', () => { HX.$('#sessionName').textContent = S.session.name; HX.$('#tempo').textContent = S.session.tempo.toFixed(2); syncTransport(); HX.emit('select'); syncSave(); syncUndoRedo(); });

  /* ── boot ── */
  /* the theme was set before first paint in index.html */
  HX.loadMock();
  { const b = HX.prefs.get('bottom', 'devices'); if (b === 'devices' || b === 'clip') HX.S.ui.bottom = b; }
  HX.mountArrange(); HX.mountSession(); HX.mountMixer(); HX.mountDevices(); HX.mountBrowser(); HX.mountReview(); HX.mountRecord && HX.mountRecord(); HX.mountCreate && HX.mountCreate(); HX.mountAssistant();
  HX.setGenerativeMode(HX.getGenerativeMode());
  HX.emit('session');
  /* the Devices / Clip panel's top edge: drag to give the lanes or the devices more room (150 px up to the window less
     300 px, so the lanes and the transport always keep their text); double-click puts the default back */
  {
    const app = HX.$('#app'), dev = HX.$('#devices');
    const minDevFit = () => Math.round(Math.max(264, 206 * (HX.getUiScaleValue ? HX.getUiScaleValue() : 1)));
    const clampDev = (v) => {
      const base = Math.round(Math.max(180, Math.min(Math.max(220, window.innerHeight - 260), v)));
      return Math.max(Math.min(minDevFit(), Math.max(220, window.innerHeight - 260)), base);
    };
    const saved = HX.prefs.get('bottomH', null);
    if (saved && saved >= 240 && saved <= 1200) app.style.setProperty('--bottom-h', clampDev(saved) + 'px');
    const hd = HX.h('div.dev-resize', { title: 'Drag up or down to resize the Devices / Clip panel · double-click: default height', role: 'separator', 'aria-orientation': 'horizontal' });
    hd.ondblclick = () => { app.style.removeProperty('--bottom-h'); HX.prefs.set('bottomH', null); HX.arrange.dirty = true; };
    hd.onpointerdown = (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); hd.classList.add('dragging');
      const y0 = e.clientY, h0 = (HX.$('#bottomRow') || dev).getBoundingClientRect().height;
      const mv = (ev) => { app.style.setProperty('--bottom-h', clampDev(h0 + (y0 - ev.clientY)) + 'px'); HX.arrange.dirty = true; };
      const up = () => { hd.classList.remove('dragging'); window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); HX.prefs.set('bottomH', Math.round((HX.$('#bottomRow') || dev).getBoundingClientRect().height)); };
      window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
    };
    dev.style.position = dev.style.position || 'relative';
    dev.append(hd);
  }
  HX.$('#app').classList.remove('top-min');
  if (HX.lowLatency && HX.lowLatency.init) HX.lowLatency.init();
  if (HX.cueMon && HX.cueMon.init) HX.cueMon.init();
  if (HX.midiMap && HX.midiMap.init) HX.midiMap.init();
  if (HX.prefs.get('browserMin', false) === true) HX.$('#app').classList.add('browser-min');
  if (HX.prefs.get('bottomMin', false) === true) HX.$('#app').classList.add('bottom-min');   /* the Devices / Clip panel stays folded if it was */
  if (HX.prefs.get('dockMin', false) === true) HX.$('#app').classList.add('dock-min');   /* the Assistant stays hidden if it was */
  HX.emit('theme');
  let v = 'arrange'; try { v = localStorage.getItem('hx.view') || 'arrange'; } catch (e) {}
  HX.setView(v);
  /* the page starts on nothing: inside the app it looks for the engine (and says so if there is none); opened on its own
     (not served by the app) there is only the demo song, and it is labelled */
  if (HX.api.inApp) { setMode('noengine'); renderNoEngine(null); setConn(null, idleLabel()); }
  else { HX.userMock = true; setMode('demo'); setConn(null, idleLabel()); }
  requestAnimationFrame(() => HX.zoomFit());
})();
