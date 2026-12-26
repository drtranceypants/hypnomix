/* HypnoDAW · DAW Emulator Behaviors, Hotkeys & Pointer Tools (GB-style, Ableton Live, PT-style, Logic-style). */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});

  const DEFAULT_TOOL_STATE = {
    abletonDraw: false,
    abletonAuto: false,
    abletonMidiKeyboard: false,
    abletonFades: true,
    ptMode: 'grid',
    ptTool: 'smart',
    ptKeyboardFocus: true,
    ptInsertionFollowsPlayback: false,
    logicMainTool: 'pointer',
    logicCmdTool: 'marquee',
    logicMusicalTyping: false,
    gbSmartControlsTab: 'track',
    gbQuickHelp: false,
    gbMusicalTyping: false,
  };

  const PT_TOOL_CYCLE = ['zoomer', 'trim', 'selector', 'grabber', 'scrubber', 'pencil', 'smart'];

  const LOGIC_TOOLS = [
    { id: 'pointer',  label: 'Pointer Tool',  key: 'T', cursor: 'default' },
    { id: 'pencil',   label: 'Pencil Tool',   key: 'P', cursor: 'crosshair' },
    { id: 'eraser',   label: 'Eraser Tool',   key: 'E', cursor: 'not-allowed' },
    { id: 'scissors', label: 'Scissors Tool', key: 'I', cursor: 'col-resize' },
    { id: 'marquee',  label: 'Marquee Tool',  key: 'R', cursor: 'crosshair' },
    { id: 'mute',     label: 'Mute Tool',     key: 'M', cursor: 'not-allowed' },
    { id: 'fade',     label: 'Fade Tool',     key: 'A', cursor: 'ew-resize' },
    { id: 'zoom',     label: 'Zoom Tool',     key: 'Z', cursor: 'zoom-in' },
    { id: 'glue',     label: 'Glue Tool',     key: 'G', cursor: 'cell' },
    { id: 'solo',     label: 'Solo Tool',     key: 'S', cursor: 'pointer' },
    { id: 'text',     label: 'Text Tool',     key: 'X', cursor: 'text' },
  ];

  const LOGIC_TOOL_BY_KEY = Object.create(null);
  const LOGIC_TOOL_BY_ID = Object.create(null);
  for (let i = 0; i < LOGIC_TOOLS.length; i++) {
    LOGIC_TOOL_BY_KEY[LOGIC_TOOLS[i].key.toLowerCase()] = LOGIC_TOOLS[i];
    LOGIC_TOOL_BY_ID[LOGIC_TOOLS[i].id] = LOGIC_TOOLS[i];
  }

  const PT_TOOL_CURSORS = {
    zoomer: 'zoom-in',
    trim: 'col-resize',
    selector: 'text',
    grabber: 'grab',
    scrubber: 'ew-resize',
    pencil: 'crosshair',
    smart: 'default',
    fade: 'ew-resize',
  };

  const fallbackToolState = Object.assign({}, DEFAULT_TOOL_STATE);
  let lastPtF6At = 0;
  let lastPtF7At = 0;
  let lastAbletonZoomPrev = null;
  let lastPtZoomTogglePrev = null;
  let lastPointerPos = { x: 240, y: 180 };
  let logicToolMenuOpen = false;
  let gbQuickHelpOpen = false;
  let lastAction = null;
  let emuOpSeq = 0;

  function qs(sel) {
    if (typeof document === 'undefined' || !document.querySelector) return null;
    try { return document.querySelector(sel); } catch (e) { return null; }
  }

  function qsa(sel) {
    if (typeof document === 'undefined' || !document.querySelectorAll) return [];
    try { return Array.from(document.querySelectorAll(sel)); } catch (e) { return []; }
  }

  function activeEmulatorId() {
    if (!HX.emulator) return 'default';
    if (typeof HX.emulator.isDefault === 'function' && HX.emulator.isDefault()) return 'default';
    if (typeof HX.emulator.get === 'function') return HX.emulator.get() || 'default';
    if (typeof HX.emulator.current === 'function') return HX.emulator.current() || 'default';
    if (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset) {
      return document.documentElement.dataset.emulator || 'default';
    }
    return 'default';
  }

  function isEmulatorActive() {
    const id = activeEmulatorId();
    return !!id && id !== 'default';
  }

  function getToolState() {
    if (HX.emulator && typeof HX.emulator.getToolState === 'function') {
      const s = HX.emulator.getToolState();
      if (s && typeof s === 'object') {
        return Object.assign({}, DEFAULT_TOOL_STATE, fallbackToolState, s);
      }
    }
    return Object.assign({}, DEFAULT_TOOL_STATE, fallbackToolState);
  }

  function setToolState(patch) {
    if (!patch || typeof patch !== 'object') return getToolState();
    Object.assign(fallbackToolState, patch);
    if (HX.emulator && typeof HX.emulator.setToolState === 'function') {
      HX.emulator.setToolState(patch);
    }
    const next = getToolState();
    syncCursor(activeEmulatorId(), next);
    syncToolButtons(activeEmulatorId(), next);
    return next;
  }

  function toast(msg, ms) {
    if (typeof HX.toast === 'function') HX.toast(msg, ms || 1300);
    else if (typeof HX.info === 'function') HX.info(msg);
  }

  function zoomStep() {
    return (HX.tv && HX.tv.ZOOM_STEP) ? HX.tv.ZOOM_STEP : 1.25;
  }

  function clickEl(sel) {
    const el = qs(sel);
    if (!el) return false;
    if (typeof el.click === 'function') { el.click(); return true; }
    if (typeof el.dispatch === 'function') { el.dispatch('click', {}); return true; }
    return false;
  }

  function isTyping(e) {
    const target = (e && e.target) || (typeof document !== 'undefined' ? document.activeElement : null);
    if (!target) return false;
    const tag = String(target.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
    if (target.isContentEditable) return true;
    return false;
  }

  function isInteractiveControl(e) {
    const target = (e && e.target && e.target !== document.body && e.target !== document.documentElement)
      ? e.target
      : (typeof document !== 'undefined' ? document.activeElement : null);
    if (!target || target === document.body || target === document.documentElement) return false;
    const sel = 'button, a, select, summary, [role="button"], [role="menuitem"]';
    if (typeof target.closest === 'function' && target.closest(sel)) return true;
    const tag = String(target.tagName || '').toUpperCase();
    if (tag === 'BUTTON' || tag === 'A' || tag === 'SELECT' || tag === 'SUMMARY') return true;
    const role = typeof target.getAttribute === 'function' ? target.getAttribute('role') : null;
    return role === 'button' || role === 'menuitem';
  }

  function isNoEngineScreen() {
    if (typeof HX.noEngineScreen === 'function') {
      try { if (HX.noEngineScreen()) return true; } catch (e) {}
    }
    const ne = qs('#noEngine');
    return !!(ne && !ne.hidden);
  }

  function isModalOpen() {
    if (typeof HX.modalOpen === 'function') {
      try { if (HX.modalOpen()) return true; } catch (e) {}
    }
    const ids = ['#helpOverlay', '#exportOverlay', '#settingsOverlay', '#appOverlay'];
    for (let i = 0; i < ids.length; i++) {
      const el = qs(ids[i]);
      if (el && !el.hidden) return true;
    }
    const extra = qs('.overlay:not([hidden]), .hx-open-ov:not([hidden]), .hx-confirm:not([hidden]), .dev-win-ov:not([hidden]), .cr-part-ov:not([hidden])');
    return !!(extra && !extra.hidden);
  }

  const EXEMPT_EMU_VIEWS = { review: true, modular: true, looper: true, dj: true, controller: true };
  function currentView() {
    return (HX.S && HX.S.ui && HX.S.ui.view) || 'arrange';
  }
  function isExemptView() {
    return !!EXEMPT_EMU_VIEWS[currentView()];
  }
  function hasOpenPopoverOrTour() {
    if (isModalOpen()) return true;
    if (HX.tour && typeof HX.tour.isOpen === 'function') {
      try { if (HX.tour.isOpen()) return true; } catch (e) {}
    }
    const popSel = '.top-pop:not([hidden]), .connect-pop:not([hidden]), .clip-menu:not([hidden]), .hx-more-pop:not([hidden]), .tour-card:not([hidden]), .tour-list:not([hidden]), .tour-offer:not([hidden]), .hx-ctx-menu:not([hidden]), [role="dialog"]:not([hidden]), [role="alertdialog"]:not([hidden]), [aria-modal="true"]:not([hidden])';
    const hit = qs(popSel);
    return !!(hit && !hit.hidden);
  }

  function getSelectedClipInfo() {
    const S = HX.S;
    if (!S || !S.ui || !S.ui.clipId) return null;
    if (typeof HX.findClip === 'function') return HX.findClip(S.ui.clipId);
    const tracks = (S.session && S.session.tracks) || [];
    for (let i = 0; i < tracks.length; i++) {
      const clips = tracks[i].clips || [];
      for (let j = 0; j < clips.length; j++) {
        if (clips[j].id === S.ui.clipId) return { track: tracks[i], clip: clips[j] };
      }
    }
    return null;
  }

  function toggleClipDeactivate(clipOnly) {
    const S = HX.S;
    const info = getSelectedClipInfo();
    if (info && info.clip) {
      const nextMute = !info.clip.muted;
      if (typeof HX.commit === 'function') {
        HX.commit(
          (nextMute ? 'Mute ' : 'Unmute ') + (info.clip.name || 'clip'),
          [{ trackId: info.track.id, param: 'regionMute', key: info.clip.id, before: !!info.clip.muted, after: nextMute }]
        );
      } else {
        info.clip.muted = nextMute;
      }
      if (HX.arrange) HX.arrange.dirty = true;
      toast((nextMute ? 'Deactivated ' : 'Activated ') + (info.clip.name || 'clip'));
      return true;
    }
    if (clipOnly) {
      toast('No region selected');
      return true;
    }
    const tid = S && S.ui && S.ui.trackId;
    const tr = tid && typeof HX.track === 'function' ? HX.track(tid) : null;
    if (tr && !tr.isMaster) {
      const nextMute = !tr.mute;
      if (typeof HX.edit === 'function') {
        HX.edit({ trackId: tr.id, param: 'mute' }, nextMute, (nextMute ? 'Mute ' : 'Unmute ') + tr.name);
      } else {
        tr.mute = nextMute;
      }
      toast((nextMute ? 'Muted ' : 'Unmuted ') + tr.name);
      return true;
    }
    return false;
  }

  function splitSelectedClipAtPlayhead() {
    const info = getSelectedClipInfo();
    const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
    if (info && info.clip) {
      const c = info.clip;
      const start = Number(c.start || 0);
      const len = Number(c.len || 0);
      if (beat > start + 1e-6 && beat < start + len - 1e-6) {
        if (typeof HX.commit === 'function') {
          HX.commit('Split ' + (c.name || 'clip'), [
            { trackId: info.track.id, param: 'regionSplit', key: c.id, before: Object.assign({}, c), after: beat },
          ]);
        }
        if (HX.arrange) HX.arrange.dirty = true;
        return true;
      }
    }
    toast('Split at playhead');
    return true;
  }

  function trimClipToPlayhead(edge) {
    const info = getSelectedClipInfo();
    const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
    if (info && info.clip) {
      const c = info.clip;
      const start = Number(c.start || 0);
      const len = Number(c.len || 0);
      const end = start + len;
      if (edge === 'start' && beat > start + 1e-6 && beat < end - 0.05) {
        const after = { start: beat, len: end - beat };
        if (typeof HX.commit === 'function') {
          HX.commit('Trim ' + (c.name || 'clip'), [
            { trackId: info.track.id, param: 'regionTrim', key: c.id, before: { start, len }, after },
          ]);
        } else {
          c.start = after.start;
          c.len = after.len;
        }
        if (HX.arrange) HX.arrange.dirty = true;
        toast('Trimmed clip start to playhead');
        return true;
      }
      if (edge === 'end' && beat > start + 0.05 && beat < end - 1e-6) {
        const after = { start, len: beat - start };
        if (typeof HX.commit === 'function') {
          HX.commit('Trim ' + (c.name || 'clip'), [
            { trackId: info.track.id, param: 'regionTrim', key: c.id, before: { start, len }, after },
          ]);
        } else {
          c.len = after.len;
        }
        if (HX.arrange) HX.arrange.dirty = true;
        toast('Trimmed clip end to playhead');
        return true;
      }
    }
    toast(edge === 'start' ? 'Trim Start to Playhead' : 'Trim End to Playhead');
    return true;
  }

  function applyClipFade(kind) {
    if (kind === 'cross' && HX.xfade && typeof HX.xfade.shortcut === 'function') {
      HX.xfade.shortcut();
      return true;
    }
    const info = getSelectedClipInfo();
    if (info && info.clip) {
      const c = info.clip;
      const start = Number(c.start || 0);
      const len = Number(c.len || 0);
      const end = start + len;
      const maxFade = len > 0 ? len / 2 : 0.25;
      const beat = typeof HX.pos === 'function' ? HX.pos() : null;
      const before = {
        fin: Number(c.fadeIn || 0),
        fout: Number(c.fadeOut || 0),
        shapeIn: c.fadeInShape,
        shapeOut: c.fadeOutShape,
      };
      let nextFin = before.fin;
      let nextFout = before.fout;
      if (kind === 'in' || kind === 'cross') {
        const target = (typeof beat === 'number' && beat > start + 1e-6 && beat < end - 1e-6)
          ? (beat - start)
          : Math.max(0.25, before.fin);
        nextFin = Math.min(maxFade, Math.max(0.05, target));
      }
      if (kind === 'out' || kind === 'cross') {
        const target = (typeof beat === 'number' && beat > start + 1e-6 && beat < end - 1e-6)
          ? (end - beat)
          : Math.max(0.25, before.fout);
        nextFout = Math.min(maxFade, Math.max(0.05, target));
      }
      const after = {
        fin: nextFin,
        fout: nextFout,
        shapeIn: before.shapeIn,
        shapeOut: before.shapeOut,
      };
      const label = kind === 'in' ? 'Fade in' : kind === 'out' ? 'Fade out' : 'Crossfade';
      if (typeof HX.commit === 'function') {
        HX.commit(label + ' ' + (c.name || 'clip'), [
          { trackId: info.track.id, param: 'regionFades', key: c.id, before, after },
        ]);
      } else {
        c.fadeIn = after.fin;
        c.fadeOut = after.fout;
      }
      if (HX.arrange) HX.arrange.dirty = true;
    }
    const label = kind === 'in' ? 'Fade In' : kind === 'out' ? 'Fade Out' : 'Crossfade';
    toast(label);
    return true;
  }

  function duplicateSelectedClip() {
    if (typeof HX.duplicateClip === 'function') {
      HX.duplicateClip();
      return true;
    }
    const info = getSelectedClipInfo();
    if (info && info.clip && typeof HX.commit === 'function') {
      const c = info.clip;
      const start = Number(c.start || 0);
      const len = Number(c.len || 0);
      const newId = c.id + '.dup' + (++emuOpSeq);
      HX.commit('Duplicate ' + (c.name || 'clip'), [{
        trackId: info.track.id,
        param: 'regionDuplicate',
        key: c.id,
        before: null,
        after: { id: newId, start: start + len, len, clip: Object.assign({}, c) },
      }]);
      if (HX.arrange) HX.arrange.dirty = true;
      return true;
    }
    toast('Repeat Region');
    return true;
  }

  function consolidateSelectedClip() {
    if (typeof HX.consolidateClip === 'function') {
      HX.consolidateClip();
      return true;
    }
    const info = getSelectedClipInfo();
    if (info && info.clip && typeof HX.commit === 'function') {
      const c = info.clip;
      const t = info.track;
      const start = Number(c.start || 0);
      const len = Number(c.len || 0);
      const end = start + len;
      const affected = (t.clips || []).filter((x) => x.start < end - 1e-6 && x.start + Number(x.len || 0) > start + 1e-6);
      const newId = c.id + '.cons' + (++emuOpSeq);
      const name = (c.name || t.name || 'Clip').replace(/\s*\(consolidated\)$/i, '') + ' (consolidated)';
      HX.commit('Consolidate ' + (c.name || 'clip'), [{
        trackId: t.id,
        param: 'regionConsolidate',
        key: c.id,
        before: { clips: affected.map((x) => Object.assign({}, x)), clipId: HX.S && HX.S.ui ? HX.S.ui.clipId : c.id },
        after: { id: newId, start, end, name, kind: t.kind === 'midi' ? 'midi' : 'audio', mode: 'render' },
      }]);
      if (HX.arrange) HX.arrange.dirty = true;
      return true;
    }
    toast('Consolidate requires an active clip selection');
    return true;
  }

  function selectAdjacentTrack(dir) {
    const S = HX.S;
    const list = typeof HX.allTracks === 'function'
      ? HX.allTracks()
      : ((S && S.session && S.session.tracks) || []);
    if (!list.length) return false;
    const curId = S && S.ui ? S.ui.trackId : null;
    const idx = list.findIndex((t) => t && t.id === curId);
    const nextIdx = idx < 0
      ? (dir > 0 ? 0 : list.length - 1)
      : Math.max(0, Math.min(list.length - 1, idx + dir));
    const target = list[nextIdx];
    if (target) {
      if (typeof HX.select === 'function') HX.select(target.id);
      else if (S && S.ui) S.ui.trackId = target.id;
      return true;
    }
    return false;
  }

  function toggleAutomationMode() {
    let next;
    if (typeof HX.toggleAutomation === 'function') {
      HX.toggleAutomation();
      next = HX.auto ? !!HX.auto.mode : !getToolState().abletonAuto;
    } else if (HX.auto && typeof HX.auto.setMode === 'function') {
      next = !HX.auto.mode;
      HX.auto.setMode(next);
    } else {
      clickEl('#btnAutoArm');
      next = !getToolState().abletonAuto;
    }
    setToolState({ abletonAuto: next });
    return next;
  }

  function toggleDrawModeSynced() {
    const prev = typeof HX.drawMode === 'function' ? !!HX.drawMode() : !!getToolState().abletonDraw;
    const btn = qs('#btnDraw');
    if (btn && typeof btn.click === 'function') {
      btn.click();
    } else if (typeof HX.toggleDrawMode === 'function') {
      HX.toggleDrawMode();
    }
    const next = typeof HX.drawMode === 'function' ? !!HX.drawMode() : !prev;
    setToolState({ abletonDraw: next });
    return next;
  }

  function setGridSnap(on) {
    const S = HX.S;
    if (S && S.ui) {
      const want = !!on;
      const changed = !!S.ui.snap !== want;
      if (HX.arrange && typeof HX.arrange.toggleSnap === 'function') {
        if (changed) HX.arrange.toggleSnap();
      } else {
        S.ui.snap = want;
        if (HX.arrange) {
          if (changed && typeof HX.arrange.saveViewState === 'function') HX.arrange.saveViewState();
          HX.arrange.dirty = true;
        }
      }
    }
  }

  function getSelectedTrack() {
    const S = HX.S;
    const tid = S && S.ui && S.ui.trackId;
    if (tid && typeof HX.track === 'function') return HX.track(tid);
    const tracks = (S && S.session && S.session.tracks) || [];
    if (tid) return tracks.find((t) => t && t.id === tid) || tracks[0] || null;
    return tracks[0] || null;
  }

  function snapBeatVal(beat, e) {
    const b = Math.max(0, Number(beat) || 0);
    if (typeof HX.snapBeat === 'function') return Math.max(0, HX.snapBeat(b, e));
    const S = HX.S;
    if (S && S.ui && !S.ui.snap) return b;
    return Math.round(b * 4) / 4;
  }

  function seekToBeat(beat) {
    const b = Math.max(0, Number(beat) || 0);
    if (HX.S && HX.S.ui) HX.S.ui.insertBeat = b;
    if (HX.arrange) {
      HX.arrange.insertBeat = b;
      HX.arrange.dirty = true;
    }
    if (typeof HX.seek === 'function') HX.seek(b);
    else if (typeof HX.locate === 'function') HX.locate(b);
    return b;
  }

  function armSelectedTrack() {
    const tr = getSelectedTrack();
    if (!tr || tr.isMaster) {
      toast('Select a track to record-arm');
      return false;
    }
    const nextArm = !tr.arm;
    if (typeof HX.edit === 'function') {
      HX.edit({ trackId: tr.id, param: 'arm' }, nextArm, (nextArm ? 'Arm ' : 'Disarm ') + (tr.name || 'Track'));
    } else {
      tr.arm = nextArm;
    }
    if (HX.arrange) HX.arrange.dirty = true;
    toast((nextArm ? 'Record Armed: ' : 'Disarmed: ') + (tr.name || 'Track'));
    return true;
  }

  function toggleInputMonitorSelectedTrack() {
    const tr = getSelectedTrack();
    if (!tr || tr.isMaster) {
      toast('Select a track for Input Monitor');
      return false;
    }
    const cur = !!(tr.inputMonitor || tr.monitor === 'in' || tr.monitor === 'input');
    const next = !cur;
    const mode = next ? 'input' : 'auto';
    if (HX.cueMon && typeof HX.cueMon.setTrackMonitor === 'function') {
      Promise.resolve(HX.cueMon.setTrackMonitor(tr, mode)).catch(() => {});
    } else if (HX.mcp && HX.mcp.connected && (!HX.mcp.has || HX.mcp.has('track_set_monitoring'))) {
      Promise.resolve(HX.mcp.call('track_set_monitoring', { track_id: String(tr.id), mode })).catch(() => {});
    }
    tr.inputMonitor = next;
    tr.monitor = mode;
    if (HX.arrange) HX.arrange.dirty = true;
    if (typeof HX.emit === 'function') HX.emit('session-light');
    toast('Input Monitor: ' + (next ? 'On' : 'Auto') + ' (' + (tr.name || 'Track') + ')');
    return true;
  }

  function duplicateSelectedTrack() {
    const tr = getSelectedTrack();
    if (typeof HX.duplicateTrack === 'function' && tr) {
      HX.duplicateTrack(tr.id);
      return true;
    }
    if (typeof HX.addTrack === 'function') {
      HX.addTrack((tr && tr.kind === 'midi') ? 'midi' : 'audio');
      toast('Duplicated Track' + (tr && tr.name ? ': ' + tr.name : ''));
      return true;
    }
    toast('Duplicate Track');
    return true;
  }

  function deleteSelectedTrack() {
    const tr = getSelectedTrack();
    if (!tr || tr.isMaster) {
      toast('No removable track selected');
      return false;
    }
    if (typeof HX.deleteTrack === 'function') {
      HX.deleteTrack(tr);
      return true;
    }
    toast('Delete Track: ' + (tr.name || 'Track'));
    return true;
  }

  function openClipDetailView(track, clip) {
    if (track && clip && typeof HX.select === 'function') {
      HX.select(track.id, clip.id);
    }
    const appEl = qs('#app');
    if (appEl && appEl.classList && appEl.classList.contains('bottom-min')) {
      if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
      else appEl.classList.remove('bottom-min');
    }
    if (!clickEl('#devices .tab[data-tab="clip"]')) {
      const tabs = qsa('#devices .tab');
      for (let i = 0; i < tabs.length; i++) {
        if (/clip|piano|editor/i.test(String(tabs[i].textContent || ''))) {
          if (typeof tabs[i].click === 'function') tabs[i].click();
          break;
        }
      }
    }
    if (HX.arrange) HX.arrange.dirty = true;
  }

  function openBrowserTab(pattern, fallbackLabel) {
    const appEl = qs('#app');
    const wasMin = !!(appEl && appEl.classList && appEl.classList.contains('browser-min'));
    if (wasMin) {
      if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
    } else if (!pattern) {
      if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
      return;
    }
    if (pattern) {
      const tabs = qsa('#browser .tab, #browser [role="tab"], #browser button[data-cat], .br-cats button');
      let matched = false;
      for (let i = 0; i < tabs.length; i++) {
        const txt = String(tabs[i].textContent || '') + ' ' + String(tabs[i].dataset && tabs[i].dataset.cat || '');
        if (pattern.test(txt)) {
          if (typeof tabs[i].click === 'function') tabs[i].click();
          matched = true;
          break;
        }
      }
      if (!matched && !wasMin) {
        if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
      }
    }
    if (fallbackLabel) toast(fallbackLabel);
  }

  function jumpClipBoundary(dir) {
    const S = HX.S;
    const cur = typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0;
    const tr = getSelectedTrack();
    const tracks = (tr && !tr.isMaster && (tr.clips || []).length)
      ? [tr]
      : ((S && S.session && S.session.tracks) || []);
    const pts = [];
    for (let i = 0; i < tracks.length; i++) {
      const clips = (tracks[i] && tracks[i].clips) || [];
      for (let j = 0; j < clips.length; j++) {
        const c = clips[j];
        if (!c) continue;
        const st = Number(c.start || 0);
        const en = st + Number(c.len || 0);
        pts.push(st, en);
      }
    }
    const uniq = Array.from(new Set(pts)).sort((a, b) => a - b);
    let target = null;
    if (dir > 0) {
      for (let i = 0; i < uniq.length; i++) {
        if (uniq[i] > cur + 1e-4) { target = uniq[i]; break; }
      }
    } else {
      for (let i = uniq.length - 1; i >= 0; i--) {
        if (uniq[i] < cur - 1e-4) { target = uniq[i]; break; }
      }
    }
    if (target == null) {
      target = dir > 0 ? cur + 4 : Math.max(0, cur - 4);
    }
    seekToBeat(target);
    if (typeof HX.scrollToBeat === 'function') HX.scrollToBeat(target);
    return target;
  }

  function nudgeSelectedClipBy(dir, fine) {
    if (typeof HX.nudgeClip === 'function') {
      HX.nudgeClip(dir, !!fine);
      return true;
    }
    const info = getSelectedClipInfo();
    if (!info || !info.clip) {
      toast('Select a clip to nudge');
      return false;
    }
    const c = info.clip;
    const step = fine ? 0.0625 : 0.25;
    const before = { trackId: info.track.id, start: Number(c.start || 0) };
    const after = { trackId: info.track.id, start: Math.max(0, before.start + dir * step) };
    if (typeof HX.commit === 'function') {
      HX.commit('Nudge ' + (c.name || 'clip'), [
        { trackId: info.track.id, param: 'regionMove', key: c.id, before, after },
      ]);
    } else {
      c.start = after.start;
    }
    if (HX.arrange) HX.arrange.dirty = true;
    return true;
  }

  function splitClipAtBeat(track, clip, beat) {
    if (!track || !clip) return false;
    const start = Number(clip.start || 0);
    const len = Number(clip.len || 0);
    const cut = Number(beat);
    if (!(cut > start + 1e-4 && cut < start + len - 1e-4)) {
      toast('Click inside a clip to split');
      return false;
    }
    if (typeof HX.commit === 'function') {
      HX.commit('Split ' + (clip.name || 'clip'), [
        { trackId: track.id, param: 'regionSplit', key: clip.id, before: Object.assign({}, clip), after: cut },
      ]);
    } else {
      const rightLen = start + len - cut;
      const rightClip = Object.assign({}, clip, { id: clip.id + '.spl' + (++emuOpSeq), start: cut, len: rightLen });
      clip.len = cut - start;
      if (Array.isArray(track.clips)) track.clips.push(rightClip);
    }
    if (HX.arrange) HX.arrange.dirty = true;
    toast('Split ' + (clip.name || 'clip'));
    return true;
  }

  function deleteSpecificClip(track, clip) {
    if (!track || !clip) return false;
    if (typeof HX.commit === 'function') {
      HX.commit('Delete ' + (clip.name || 'region'), [
        { trackId: track.id, param: 'regionRemove', key: clip.id, before: { clip: Object.assign({}, clip), index: (track.clips || []).indexOf(clip) }, after: null },
      ]);
    } else if (Array.isArray(track.clips)) {
      const idx = track.clips.indexOf(clip);
      if (idx >= 0) track.clips.splice(idx, 1);
    }
    if (HX.arrange) HX.arrange.dirty = true;
    toast('Deleted ' + (clip.name || 'region'));
    return true;
  }

  function toggleMuteSpecificClip(track, clip) {
    if (!track || !clip) return false;
    const nextMute = !clip.muted;
    if (typeof HX.commit === 'function') {
      HX.commit((nextMute ? 'Mute ' : 'Unmute ') + (clip.name || 'region'), [
        { trackId: track.id, param: 'regionMute', key: clip.id, before: !!clip.muted, after: nextMute },
      ]);
    } else {
      clip.muted = nextMute;
    }
    if (HX.arrange) HX.arrange.dirty = true;
    toast((nextMute ? 'Muted ' : 'Unmuted ') + (clip.name || 'region'));
    return true;
  }

  function toggleLoopSpecificClip(track, clip) {
    if (!clip) return false;
    if (typeof HX.toggleClipLoop === 'function') {
      HX.toggleClipLoop(clip.id);
      return true;
    }
    const nextLoop = !clip.loop;
    if (typeof HX.commit === 'function' && track) {
      HX.commit((nextLoop ? 'Loop ' : 'Unloop ') + (clip.name || 'region'), [
        { trackId: track.id, param: 'regionLoop', key: clip.id, before: !!clip.loop, after: nextLoop },
      ]);
    } else {
      clip.loop = nextLoop;
    }
    if (HX.arrange) HX.arrange.dirty = true;
    toast((nextLoop ? 'Looped ' : 'Unlooped ') + (clip.name || 'region'));
    return true;
  }

  function createClipOnTrack(track, startBeat, lengthBeats) {
    if (!track || track.isMaster || track.isReturn) return false;
    const start = Math.max(0, Number(startBeat) || 0);
    const len = Math.max(1, Number(lengthBeats) || 4);
    if (typeof HX.select === 'function') HX.select(track.id);
    if (HX.S && HX.S.ui) HX.S.ui.insertBeat = start;
    if (track.kind === 'midi' && typeof HX.insertEmptyMidiClip === 'function') {
      HX.insertEmptyMidiClip();
      if (HX.arrange) HX.arrange.dirty = true;
      toast('Created MIDI Region');
      return true;
    }
    const newId = 'c_' + track.id + '_emu' + (++emuOpSeq);
    const clip = {
      id: newId,
      name: (track.name || 'Region') + ' ' + emuOpSeq,
      start,
      len,
      kind: track.kind === 'midi' ? 'midi' : 'audio',
      notes: track.kind === 'midi' ? [] : undefined,
      color: track.color,
    };
    if (Array.isArray(track.clips)) track.clips.push(clip);
    if (typeof HX.select === 'function') HX.select(track.id, clip.id);
    if (HX.arrange) HX.arrange.dirty = true;
    toast('Created ' + clip.name);
    return true;
  }

  function duplicateClipToBeat(track, clip, targetStart) {
    if (!track || !clip) return false;
    const start = Math.max(0, Number(targetStart));
    const len = Number(clip.len || 4);
    const newId = clip.id + '.dup' + (++emuOpSeq);
    if (typeof HX.commit === 'function') {
      HX.commit('Duplicate ' + (clip.name || 'clip'), [{
        trackId: track.id,
        param: 'regionDuplicate',
        key: clip.id,
        before: null,
        after: { id: newId, start, len, clip: Object.assign({}, clip) },
      }]);
    } else if (Array.isArray(track.clips)) {
      track.clips.push(Object.assign({}, clip, { id: newId, start, len }));
    }
    if (HX.arrange) HX.arrange.dirty = true;
    toast('Duplicated ' + (clip.name || 'clip'));
    return true;
  }

  /* ── Smart Tool spatial hit-testing (PT-style) ── */
  function resolvePtSmartToolZone(relX, relY, width, height) {
    let nx = Number(relX);
    let ny = Number(relY);
    if (typeof width === 'number' && width > 0) nx = nx / width;
    if (typeof height === 'number' && height > 0) ny = ny / height;
    if (!isFinite(nx)) nx = 0.5;
    if (!isFinite(ny)) ny = 0.5;
    if (ny < 0.28 && (nx < 0.14 || nx > 0.86)) return 'fade';
    if (nx < 0.12 || nx > 0.88) return 'trim';
    if (ny < 0.5) return 'selector';
    return 'grabber';
  }

  /* ── Click/pointer behavior resolution across all emulators ── */
  function resolveClickBehavior(emuId, ctx) {
    const id = emuId || activeEmulatorId();
    const state = getToolState();
    const c = ctx || {};

    if (id === 'ableton') {
      if (state.abletonDraw) {
        return { emulator: 'ableton', tool: 'draw', action: 'draw', cursor: 'crosshair' };
      }
      if (c.onClip) {
        if (c.altKey) {
          return { emulator: 'ableton', tool: 'duplicate', action: 'duplicate-clip', cursor: 'copy' };
        }
        let ny = typeof c.relY === 'number' ? c.relY : 0.5;
        if (typeof c.height === 'number' && c.height > 0) ny = ny / c.height;
        if (ny < 0.28) {
          return { emulator: 'ableton', tool: 'titlebar', action: 'drag-clip', cursor: 'grab' };
        }
        return { emulator: 'ableton', tool: 'insert', action: 'place-insert-marker', cursor: 'text' };
      }
      return { emulator: 'ableton', tool: 'insert', action: 'place-insert-marker', cursor: 'default' };
    }

    if (id === 'pt') {
      const tool = state.ptTool || 'smart';
      if (tool === 'smart') {
        const zone = resolvePtSmartToolZone(c.relX, c.relY, c.width, c.height);
        return {
          emulator: 'pt',
          tool: 'smart',
          zone,
          action: zone,
          cursor: PT_TOOL_CURSORS[zone] || 'default',
        };
      }
      return {
        emulator: 'pt',
        tool,
        zone: tool,
        action: tool,
        cursor: PT_TOOL_CURSORS[tool] || 'default',
      };
    }

    if (id === 'logic') {
      const isCmdTool = !!(c.metaKey || c.ctrlKey);
      const tool = isCmdTool ? (state.logicCmdTool || 'marquee') : (state.logicMainTool || 'pointer');
      const actionMap = {
        pointer: 'select-move',
        pencil: 'draw',
        eraser: 'delete-clip',
        scissors: 'split-clip',
        marquee: 'marquee-select',
        mute: 'mute-clip',
        fade: 'fade',
        zoom: 'zoom',
        glue: 'glue-clips',
        solo: 'solo-clip',
        text: 'rename-clip',
      };
      const meta = LOGIC_TOOL_BY_ID[tool] || LOGIC_TOOLS[0];
      return {
        emulator: 'logic',
        tool: meta.id,
        isCmdTool,
        action: actionMap[meta.id] || 'select-move',
        cursor: meta.cursor,
      };
    }

    if (id === 'gb') {
      if (c.onClip) {
        if (c.altKey) {
          return { emulator: 'gb', tool: 'duplicate', action: 'duplicate-clip', cursor: 'copy' };
        }
        let nx = typeof c.relX === 'number' ? c.relX : 0.5;
        let ny = typeof c.relY === 'number' ? c.relY : 0.5;
        if (typeof c.width === 'number' && c.width > 0) nx = nx / c.width;
        if (typeof c.height === 'number' && c.height > 0) ny = ny / c.height;
        if (nx > 0.85 && ny < 0.5) {
          return { emulator: 'gb', tool: 'loop', action: 'loop-clip', cursor: 'alias' };
        }
        if (nx > 0.85 && ny >= 0.5) {
          return { emulator: 'gb', tool: 'resize', action: 'resize-clip', cursor: 'ew-resize' };
        }
      }
      return { emulator: 'gb', tool: 'pointer', action: 'select-move', cursor: 'default' };
    }

    return { emulator: 'default', tool: 'default', action: 'default', cursor: 'default' };
  }

  /* ── Cursor & toolbar bidirectional sync ── */
  function syncCursor(emuId, state, hoverZone, metaHeld) {
    if (typeof document === 'undefined' || !document.documentElement || !document.documentElement.dataset) return '';
    const id = emuId || activeEmulatorId();
    const st = state || getToolState();
    const ds = document.documentElement.dataset;

    if (!id || id === 'default') {
      delete ds.emuCursor;
      return '';
    }

    let cursor = 'default';
    if (id === 'ableton') {
      cursor = st.abletonDraw ? 'crosshair' : 'default';
    } else if (id === 'pt') {
      if (st.ptTool === 'smart') {
        cursor = hoverZone ? (PT_TOOL_CURSORS[hoverZone] || 'default') : 'default';
      } else {
        cursor = PT_TOOL_CURSORS[st.ptTool] || 'default';
      }
    } else if (id === 'logic') {
      const t = metaHeld ? (st.logicCmdTool || 'marquee') : (st.logicMainTool || 'pointer');
      cursor = (LOGIC_TOOL_BY_ID[t] && LOGIC_TOOL_BY_ID[t].cursor) || 'default';
    } else if (id === 'gb') {
      cursor = 'default';
    }

    ds.emuCursor = cursor;
    return cursor;
  }

  function syncToolButtons(emuId, state) {
    const st = state || getToolState();

    qsa('[data-pt-mode]').forEach((btn) => {
      const on = btn.dataset && btn.dataset.ptMode === st.ptMode;
      if (btn.classList) btn.classList.toggle('on', on);
      if (btn.setAttribute) btn.setAttribute('aria-pressed', String(on));
    });

    qsa('[data-pt-tool]').forEach((btn) => {
      const t = btn.dataset && btn.dataset.ptTool;
      const on = t === st.ptTool
        || (st.ptTool === 'smart' && (t === 'trim' || t === 'selector' || t === 'grabber'));
      if (btn.classList) btn.classList.toggle('on', on);
      if (btn.setAttribute) btn.setAttribute('aria-pressed', String(on));
    });

    const azBtns = qsa('[data-pt-az], #btnPtFocus, #ptBtnAz');
    azBtns.forEach((btn) => {
      const on = !!st.ptKeyboardFocus;
      if (btn.classList) btn.classList.toggle('on', on);
      if (btn.setAttribute) btn.setAttribute('aria-pressed', String(on));
    });

    const followBtn = qs('#btnPtFollow');
    if (followBtn) {
      const on = !!st.ptInsertionFollowsPlayback;
      if (followBtn.classList) followBtn.classList.toggle('on', on);
      if (followBtn.setAttribute) followBtn.setAttribute('aria-pressed', String(on));
    }

    qsa('[data-ableton-draw], #btnAblDraw').forEach((btn) => {
      const on = !!st.abletonDraw;
      if (btn.classList) btn.classList.toggle('on', on);
      if (btn.setAttribute) btn.setAttribute('aria-pressed', String(on));
    });

    qsa('[data-ableton-auto], #btnAblAuto').forEach((btn) => {
      const on = !!st.abletonAuto;
      if (btn.classList) btn.classList.toggle('on', on);
      if (btn.setAttribute) btn.setAttribute('aria-pressed', String(on));
    });

    const mainSel = qs('#logicMainTool') || qs('#logicMainToolSel') || qs('[data-logic-main-tool]');
    if (mainSel && 'value' in mainSel) mainSel.value = st.logicMainTool || 'pointer';

    const cmdSel = qs('#logicCmdTool') || qs('#logicCmdToolSel') || qs('[data-logic-cmd-tool]');
    if (cmdSel && 'value' in cmdSel) cmdSel.value = st.logicCmdTool || 'marquee';

    qsa('[data-logic-tool-item]').forEach((btn) => {
      const on = btn.dataset && btn.dataset.logicToolItem === st.logicMainTool;
      if (btn.classList) btn.classList.toggle('on', on);
      if (btn.setAttribute) btn.setAttribute('aria-pressed', String(on));
    });

    qsa('[data-gb-scope]').forEach((btn) => {
      const on = btn.dataset && btn.dataset.gbScope === (st.gbSmartControlsTab || 'track');
      if (btn.classList) btn.classList.toggle('on', on);
      if (btn.setAttribute) btn.setAttribute('aria-pressed', String(on));
    });

    const gbQh = qs('#btnGbQuickHelp');
    if (gbQh) {
      const on = isGbQuickHelpOpen();
      if (gbQh.classList) gbQh.classList.toggle('on', on);
      if (gbQh.setAttribute) gbQh.setAttribute('aria-pressed', String(on));
    }
  }

  /* ── Floating Logic-style Tool Menu (#logicToolPopover) ── */
  function ensureLogicToolPopover() {
    let pop = qs('#logicToolPopover');
    if (pop) return pop;
    if (typeof document === 'undefined' || !document.createElement || !document.body) return null;

    pop = document.createElement('div');
    pop.id = 'logicToolPopover';
    pop.className = 'emu-logic-tool-pop';
    pop.setAttribute('role', 'menu');
    pop.setAttribute('aria-label', 'Logic-style Tool Menu');
    pop.hidden = true;

    const head = document.createElement('div');
    head.className = 'emu-tool-pop-hdr';
    head.textContent = 'Tools (press key or ⌘+key for ⌘-Click)';
    pop.append(head);

    for (let i = 0; i < LOGIC_TOOLS.length; i++) {
      const t = LOGIC_TOOLS[i];
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'emu-tool-item';
      item.setAttribute('role', 'menuitem');
      item.setAttribute('data-logic-tool-item', t.id);
      const lbl = document.createElement('span');
      lbl.textContent = t.label;
      const kbd = document.createElement('kbd');
      kbd.textContent = t.key;
      item.append(lbl, kbd);
      item.addEventListener('click', (ev) => {
        if (ev && (ev.metaKey || ev.ctrlKey)) {
          setToolState({ logicCmdTool: t.id });
          toast('⌘-Click Tool: ' + t.label);
        } else {
          setToolState({ logicMainTool: t.id });
          toast('Tool: ' + t.label);
        }
        closeLogicToolMenu();
      });
      pop.append(item);
    }

    document.body.append(pop);
    return pop;
  }

  function isLogicToolMenuOpen() {
    const pop = qs('#logicToolPopover');
    if (pop) return !pop.hidden;
    return logicToolMenuOpen;
  }

  function openLogicToolMenu(x, y) {
    const pop = ensureLogicToolPopover();
    logicToolMenuOpen = true;
    if (pop) {
      pop.hidden = false;
      const px = typeof x === 'number' ? x : lastPointerPos.x;
      const py = typeof y === 'number' ? y : lastPointerPos.y;
      if (pop.style) {
        const vw = typeof window !== 'undefined' && typeof window.innerWidth === 'number' ? window.innerWidth : 1440;
        const vh = typeof window !== 'undefined' && typeof window.innerHeight === 'number' ? window.innerHeight : 900;
        const pr = typeof pop.getBoundingClientRect === 'function' ? pop.getBoundingClientRect() : null;
        const pw = Math.min(Math.max(160, vw - 16), Math.max((pr && pr.width > 0) ? pr.width : 0, 220));
        const ph = Math.min(Math.max(120, vh - 16), Math.max((pr && pr.height > 0) ? pr.height : 0, 250));
        const left = Math.max(8, Math.min(Math.max(8, vw - pw - 8), Math.round(px)));
        const top = Math.max(8, Math.min(Math.max(8, vh - ph - 8), Math.round(py)));
        pop.style.left = left + 'px';
        pop.style.top = top + 'px';
      }
      syncToolButtons('logic', getToolState());
    }
    return pop;
  }

  function closeLogicToolMenu() {
    logicToolMenuOpen = false;
    const pop = qs('#logicToolPopover');
    if (pop) pop.hidden = true;
  }

  /* ── Floating GB-style Quick Help Guide (#gbQuickHelpPop) ── */
  const GB_QUICK_HELP_TIPS = [
    { label: 'Play / Stop', keys: 'Space' },
    { label: 'Record / Return to Bar 1', keys: 'R / ↩' },
    { label: 'Cycle Loop / Metronome / Count-In', keys: 'C / K / ⇧K' },
    { label: 'Smart Controls (Track / Master)', keys: 'B' },
    { label: 'Sound Library / Editor / Automation', keys: 'Y / E / A' },
    { label: 'Split / Repeat / Join Region', keys: '⌘T / ⌘R / ⌘J' },
    { label: 'Rewind / Forward 1 Bar (⇧ = 8 Bars)', keys: ', / .' },
    { label: 'Duplicate Region on Drag', keys: '⌥-Click' },
  ];

  function ensureGbQuickHelpPopover() {
    let pop = qs('#gbQuickHelpPop');
    if (pop) return pop;
    if (typeof document === 'undefined' || !document.createElement || !document.body) return null;

    pop = document.createElement('div');
    pop.id = 'gbQuickHelpPop';
    pop.className = 'emu-gb-quickhelp-pop';
    pop.setAttribute('role', 'region');
    pop.setAttribute('aria-label', 'GB-style Quick Help');
    pop.hidden = true;

    const head = document.createElement('div');
    head.className = 'gb-qh-head';
    const title = document.createElement('span');
    title.className = 'gb-qh-title';
    title.textContent = 'Home Studio Quick Help';
    const closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'gb-qh-close';
    closeBtn.setAttribute('aria-label', 'Close Quick Help');
    closeBtn.textContent = '×';
    closeBtn.addEventListener('click', (ev) => {
      if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
      closeGbQuickHelp();
    });
    head.append(title, closeBtn);
    pop.append(head);

    for (let i = 0; i < GB_QUICK_HELP_TIPS.length; i++) {
      const tip = GB_QUICK_HELP_TIPS[i];
      const row = document.createElement('div');
      row.className = 'gb-qh-row';
      const lbl = document.createElement('span');
      lbl.textContent = tip.label;
      const kbd = document.createElement('kbd');
      kbd.textContent = tip.keys;
      row.append(lbl, kbd);
      pop.append(row);
    }

    document.body.append(pop);
    return pop;
  }

  function isGbQuickHelpOpen() {
    const pop = qs('#gbQuickHelpPop');
    if (pop) return !pop.hidden;
    return gbQuickHelpOpen;
  }

  function openGbQuickHelp(x, y) {
    const pop = ensureGbQuickHelpPopover();
    gbQuickHelpOpen = true;
    const appEl = qs('#app');
    if (appEl && appEl.classList) appEl.classList.add('gb-quick-help-open');
    if (pop) {
      pop.hidden = false;
      const btn = qs('#btnGbQuickHelp');
      const br = (typeof x !== 'number' && btn && typeof btn.getBoundingClientRect === 'function')
        ? btn.getBoundingClientRect()
        : null;
      const px = typeof x === 'number' ? x : (br && (br.width || br.height) ? br.left : 140);
      const py = typeof y === 'number' ? y : (br && (br.width || br.height) ? br.bottom + 6 : 120);
      if (pop.style) {
        const vw = typeof window !== 'undefined' && typeof window.innerWidth === 'number' ? window.innerWidth : 1440;
        const vh = typeof window !== 'undefined' && typeof window.innerHeight === 'number' ? window.innerHeight : 900;
        const pr = typeof pop.getBoundingClientRect === 'function' ? pop.getBoundingClientRect() : null;
        const pw = Math.min(Math.max(180, vw - 16), Math.max((pr && pr.width > 0) ? pr.width : 0, 352));
        const ph = Math.min(Math.max(120, vh - 16), Math.max((pr && pr.height > 0) ? pr.height : 0, 260));
        const left = Math.max(8, Math.min(Math.max(8, vw - pw - 8), Math.round(px)));
        const top = Math.max(8, Math.min(Math.max(8, vh - ph - 8), Math.round(py)));
        pop.style.left = left + 'px';
        pop.style.top = top + 'px';
      }
    }
    setToolState({ gbQuickHelp: true });
    return pop;
  }

  function closeGbQuickHelp() {
    const wasOpen = gbQuickHelpOpen;
    gbQuickHelpOpen = false;
    const pop = qs('#gbQuickHelpPop');
    if (pop) pop.hidden = true;
    const appEl = qs('#app');
    if (appEl && appEl.classList) appEl.classList.remove('gb-quick-help-open');
    if (wasOpen || getToolState().gbQuickHelp) {
      setToolState({ gbQuickHelp: false });
    }
  }

  function toggleGbQuickHelp(x, y) {
    if (isGbQuickHelpOpen()) {
      closeGbQuickHelp();
      return false;
    }
    openGbQuickHelp(x, y);
    return true;
  }

  /* ── Ableton Live Key Handler ── */
  function handleAbletonKey(e) {
    const mod = !!(e.metaKey || e.ctrlKey);
    const alt = !!e.altKey;
    const shift = !!e.shiftKey;
    const key = String(e.key || '');
    const low = key.toLowerCase();

    /* ⌘⌥L: Toggle Detail View (bottom clip/device bar) */
    if (mod && alt && !shift && (low === 'l' || e.code === 'KeyL')) {
      if (!clickEl('#togDevices') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
      toast('Toggled Detail View');
      return 'ableton:toggle-detail-view';
    }

    /* ⌥U: Unfold / Fold all tracks */
    if (!mod && alt && !shift && (low === 'u' || e.code === 'KeyU')) {
      if (typeof HX.toggleFoldTracks === 'function') HX.toggleFoldTracks();
      toast('Toggled Fold All Tracks');
      return 'ableton:unfold-all';
    }

    if (!mod && !alt && !shift && key === 'Tab') {
      const curV = (HX.S && HX.S.ui && HX.S.ui.view) || 'arrange';
      const nextV = curV === 'session' ? 'arrange' : 'session';
      if (typeof HX.setView === 'function') HX.setView(nextV);
      else if (HX.S && HX.S.ui) HX.S.ui.view = nextV;
      toast(nextV === 'session' ? 'Session View' : 'Arrangement View');
      return 'ableton:tab-session-arrange';
    }

    if (!mod && !alt && shift && key === 'Tab') {
      if (typeof HX.toggleClipDeviceView === 'function') {
        HX.toggleClipDeviceView();
      } else {
        const appEl = qs('#app');
        const closed = !!(appEl && appEl.classList && appEl.classList.contains('bottom-min'));
        const curTab = (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices';
        const nextTab = curTab === 'clip' ? 'devices' : 'clip';
        if (HX.S && HX.S.ui) HX.S.ui.bottom = nextTab;
        if (closed && typeof HX.toggleBottom === 'function') HX.toggleBottom();
        clickEl('#bottom [data-b="' + nextTab + '"]');
        if (typeof HX.emit === 'function') HX.emit('bottom');
      }
      toast('Toggled Clip / Device View');
      return 'ableton:clip-device-toggle';
    }

    if (!mod && !alt && shift && (key === ' ' || e.code === 'Space')) {
      if (typeof HX.continuePlayback === 'function') HX.continuePlayback();
      else if (typeof HX.play === 'function') HX.play();
      else if (typeof HX.toggle === 'function') HX.toggle();
      return 'ableton:continue-playback';
    }

    if (mod && !alt && !shift) {
      if (!isExemptView()) {
        if (key === '1' || e.code === 'Digit1') {
          if (HX.arrange && typeof HX.arrange.stepGrid === 'function') HX.arrange.stepGrid(1);
          else toast('Narrow Grid');
          return 'ableton:grid-narrow';
        }
        if (key === '2' || e.code === 'Digit2') {
          if (HX.arrange && typeof HX.arrange.stepGrid === 'function') HX.arrange.stepGrid(-1);
          else toast('Widen Grid');
          return 'ableton:grid-widen';
        }
        if (key === '3' || e.code === 'Digit3') {
          if (HX.arrange && typeof HX.arrange.toggleTriplet === 'function') HX.arrange.toggleTriplet();
          else toast('Triplet Grid');
          return 'ableton:grid-triplet';
        }
        if (key === '4' || e.code === 'Digit4') {
          if (HX.arrange && typeof HX.arrange.toggleSnap === 'function') HX.arrange.toggleSnap();
          else setGridSnap(!(HX.S && HX.S.ui && HX.S.ui.snap));
          return 'ableton:grid-snap-toggle';
        }
      }
      if (low === 'l') {
        if (typeof HX.loopSelectedClips === 'function') HX.loopSelectedClips();
        else if (typeof HX.loopToSelectedClip === 'function') HX.loopToSelectedClip();
        else if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
        return 'ableton:loop-selection';
      }
      if (low === 'e') {
        splitSelectedClipAtPlayhead();
        return 'ableton:split';
      }
      if (low === 'j') {
        consolidateSelectedClip();
        return 'ableton:consolidate';
      }
      if (low === 'd') {
        duplicateSelectedClip();
        return 'ableton:duplicate';
      }
    }

    if (!mod && !alt && !shift) {
      if (key === 'F10') {
        if (typeof HX.backToArrangement === 'function') HX.backToArrangement();
        toast('Back to Arrangement');
        return 'ableton:back-to-arrangement';
      }
      if (low === 'b') {
        toggleDrawModeSynced();
        return 'ableton:draw-toggle';
      }
      if (low === 'a') {
        toggleAutomationMode();
        return 'ableton:auto-toggle';
      }
      if (key === '0') {
        toggleClipDeactivate(false);
        return 'ableton:deactivate';
      }
      if (low === 'm') {
        clickEl('#btnMidiKbd');
        const kbdBtn = qs('#btnMidiKbd');
        const next = (kbdBtn && kbdBtn.classList) ? kbdBtn.classList.contains('on') : !getToolState().abletonMidiKeyboard;
        setToolState({ abletonMidiKeyboard: next });
        if (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset) {
          document.documentElement.dataset.midiKeyboard = next ? '1' : '0';
        }
        toast('Computer MIDI Keyboard: ' + (next ? 'On' : 'Off'));
        return 'ableton:computer-midi-keyboard';
      }
      if (low === 'c') {
        armSelectedTrack();
        return 'ableton:arm-track';
      }
      if (low === 'u') {
        const tr = getSelectedTrack();
        if (tr && HX.groups && typeof HX.groups.toggleFold === 'function' && tr.isGroup) {
          HX.groups.toggleFold(tr.id);
        } else if (typeof HX.toggleFoldTracks === 'function') {
          HX.toggleFoldTracks();
        }
        toast('Toggled Track Fold');
        return 'ableton:fold-toggle';
      }
      if (low === 'f') {
        const next = !getToolState().abletonFades;
        setToolState({ abletonFades: next });
        if (typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset) {
          document.documentElement.dataset.abletonFades = next ? '1' : '0';
        }
        if (HX.arrange) HX.arrange.dirty = true;
        toast('Show Fades: ' + (next ? 'On' : 'Off'));
        return 'ableton:toggle-fades';
      }
      /* Block non-Live plain T (tap), K (metronome), and 1–8 (scene launch) */
      if (low === 't') return 'ableton:blocked-tap';
      if (low === 'k') return 'ableton:blocked-k';
      if (/^[1-8]$/.test(key)) return 'ableton:blocked-scene-num';
      if (low === 'z') {
        const S = HX.S;
        if (S && S.ui && typeof S.ui.zoom === 'number') lastAbletonZoomPrev = S.ui.zoom;
        if (typeof HX.zoomToSelection === 'function') HX.zoomToSelection();
        else if (typeof HX.zoomBy === 'function') HX.zoomBy(zoomStep() * 1.4);
        return 'ableton:zoom-in-selection';
      }
      if (low === 'x') {
        const S = HX.S;
        if (lastAbletonZoomPrev != null && S && S.ui && typeof S.ui.zoom === 'number' && typeof HX.zoomBy === 'function') {
          const factor = lastAbletonZoomPrev / Math.max(0.01, S.ui.zoom);
          lastAbletonZoomPrev = null;
          HX.zoomBy(factor);
        } else if (typeof HX.zoomBy === 'function') {
          HX.zoomBy(1 / (zoomStep() * 1.4));
        }
        return 'ableton:zoom-out-selection';
      }
      if (key === '+' || key === '=') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(zoomStep());
        return 'ableton:zoom-in';
      }
      if (key === '-' || key === '_') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(1 / zoomStep());
        return 'ableton:zoom-out';
      }
      if (low === 'h') {
        if (typeof HX.zoomFit === 'function') HX.zoomFit({ vertical: true });
        else if (typeof HX.trackHeights === 'function') HX.trackHeights(0);
        return 'ableton:optimize-height';
      }
      if (low === 'w') {
        if (typeof HX.zoomFit === 'function') HX.zoomFit({ horizontal: true });
        return 'ableton:fit-width';
      }
    }

    return null;
  }

  /* ── PT-style Key Handler ── */
  function handlePtKey(e) {
    const mod = !!(e.metaKey || e.ctrlKey);
    const alt = !!e.altKey;
    const shift = !!e.shiftKey;
    const key = String(e.key || '');
    const code = String(e.code || '');
    const low = key.toLowerCase();
    const state = getToolState();

    /* Full PT-style Numpad transport & marker shortcuts via e.code */
    if (!mod && !alt && !shift && code.indexOf('Numpad') === 0) {
      if (code === 'Numpad0') {
        if (typeof HX.toggle === 'function') HX.toggle();
        else if (typeof HX.play === 'function') HX.play();
        return 'pt:numpad-play-stop';
      }
      if (code === 'Numpad1') {
        const pos = typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0;
        seekToBeat(Math.max(0, pos - 4));
        return 'pt:numpad-rewind';
      }
      if (code === 'Numpad2') {
        const pos = typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0;
        seekToBeat(pos + 4);
        return 'pt:numpad-ffwd';
      }
      if (code === 'Numpad3') {
        if (typeof HX.toggleRec === 'function') HX.toggleRec();
        else clickEl('#btnRec');
        return 'pt:numpad-record';
      }
      if (code === 'Numpad4') {
        if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
        else clickEl('#btnLoop');
        return 'pt:numpad-loop';
      }
      if (code === 'Numpad7') {
        if (typeof HX.toggleMetro === 'function') HX.toggleMetro();
        else clickEl('#btnMetro');
        return 'pt:numpad-metronome';
      }
      if (code === 'NumpadEnter') {
        const pos = typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0;
        if (HX.locators && typeof HX.locators.add === 'function') {
          HX.locators.add(pos, 'Marker ' + (++emuOpSeq));
        }
        toast('Added Memory Location / Marker');
        return 'pt:numpad-add-marker';
      }
    }

    /* ⌘= toggles Edit (arrange) ↔ Mix (mixer) */
    if (mod && !alt && !shift && (key === '=' || key === '+' || code === 'Equal')) {
      const cur = HX.S && HX.S.ui ? HX.S.ui.view : 'arrange';
      const next = cur === 'mixer' ? 'arrange' : 'mixer';
      if (typeof HX.setView === 'function') HX.setView(next);
      else if (HX.S && HX.S.ui) HX.S.ui.view = next;
      return 'pt:toggle-edit-mix';
    }

    /* ⇧⌘N Insert Audio Track, ⇧⌥⌘N Insert MIDI Track */
    if (mod && shift && !alt && low === 'n') {
      if (typeof HX.addTrack === 'function') HX.addTrack('audio');
      return 'pt:add-audio-track';
    }
    if (mod && shift && alt && (low === 'n' || code === 'KeyN')) {
      if (typeof HX.addTrack === 'function') HX.addTrack('midi');
      return 'pt:add-midi-track';
    }

    /* ⌥⌘G: Group Clips */
    if (mod && alt && !shift && (low === 'g' || code === 'KeyG')) {
      if (HX.groups && typeof HX.groups.groupSelected === 'function') HX.groups.groupSelected();
      else toast('Grouped Clips');
      return 'pt:group-clips';
    }

    /* ⌘F Create Fade, ⌘D Duplicate, ⌘M Mute Clip, ⌘[ / ⌘] Zoom Out/In */
    if (mod && !alt && !shift) {
      if (low === 'f') {
        applyClipFade('cross');
        return 'pt:create-fade';
      }
      if (low === 'd') {
        duplicateSelectedClip();
        return 'pt:duplicate';
      }
      if (low === 'm') {
        toggleClipDeactivate(true);
        return 'pt:mute-clip';
      }
      if (key === '[' || code === 'BracketLeft') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(1 / zoomStep());
        return 'pt:zoom-out';
      }
      if (key === ']' || code === 'BracketRight') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(zoomStep());
        return 'pt:zoom-in';
      }
    }

    /* ⇧R Record Arm, ⇧I Input Monitor */
    if (!mod && !alt && shift) {
      if (low === 'r') {
        armSelectedTrack();
        return 'pt:record-arm';
      }
      if (low === 'i') {
        toggleInputMonitorSelectedTrack();
        return 'pt:input-monitor';
      }
    }

    /* Tab / Alt+Tab: Jump to next / previous clip boundary or transient */
    if (!mod && !shift && key === 'Tab') {
      jumpClipBoundary(alt ? -1 : 1);
      if (state.ptTabToTransient) {
        toast(alt ? 'Prev Transient' : 'Tab to Transient');
      }
      return alt ? 'pt:tab-prev-boundary' : 'pt:tab-next-boundary';
    }

    /* Return (non-numpad): Return to Zero */
    if (!mod && !alt && !shift && (key === 'Enter' || key === 'Return') && code !== 'NumpadEnter') {
      seekToBeat(0);
      return 'pt:return-to-zero';
    }

    /* Function keys (Edit Modes F1-F4, Edit Tools F5-F10, Record F12) */
    if (!mod && !alt && !shift) {
      if (key === 'F1') {
        setToolState({ ptMode: 'shuffle' });
        toast('Edit Mode: Shuffle');
        return 'pt:mode-shuffle';
      }
      if (key === 'F2') {
        setGridSnap(false);
        setToolState({ ptMode: 'slip' });
        toast('Edit Mode: Slip (Snap Off)');
        return 'pt:mode-slip';
      }
      if (key === 'F3') {
        setToolState({ ptMode: 'spot' });
        toast('Edit Mode: Spot');
        return 'pt:mode-spot';
      }
      if (key === 'F4') {
        setGridSnap(true);
        setToolState({ ptMode: 'grid' });
        toast('Edit Mode: Grid (Snap On)');
        return 'pt:mode-grid';
      }
      if (key === 'F5') {
        setToolState({ ptTool: 'zoomer' });
        toast('Tool: Zoomer');
        return 'pt:tool-zoomer';
      }
      if (key === 'F6') {
        const now = Date.now();
        const tool = (now - lastPtF7At <= 450) ? 'smart' : 'trim';
        setToolState({ ptTool: tool });
        toast(tool === 'smart' ? 'Tool: Smart Tool' : 'Tool: Trim');
        lastPtF6At = Date.now();
        return 'pt:tool-' + tool;
      }
      if (key === 'F7') {
        const now = Date.now();
        const tool = (now - lastPtF6At <= 450) ? 'smart' : 'selector';
        setToolState({ ptTool: tool });
        toast(tool === 'smart' ? 'Tool: Smart Tool' : 'Tool: Selector');
        lastPtF7At = Date.now();
        return 'pt:tool-' + tool;
      }
      if (key === 'F8') {
        setToolState({ ptTool: 'grabber' });
        toast('Tool: Grabber');
        return 'pt:tool-grabber';
      }
      if (key === 'F9') {
        setToolState({ ptTool: 'scrubber' });
        toast('Tool: Scrubber');
        return 'pt:tool-scrubber';
      }
      if (key === 'F10') {
        setToolState({ ptTool: 'pencil' });
        toast('Tool: Pencil');
        return 'pt:tool-pencil';
      }
      if (key === 'F12') {
        if (typeof HX.toggleRec === 'function') HX.toggleRec();
        else clickEl('#btnRec');
        return 'pt:record';
      }
      if (key === 'Escape') {
        if (isExemptView() || hasOpenPopoverOrTour()) return null;
        const idx = PT_TOOL_CYCLE.indexOf(state.ptTool);
        const nextTool = PT_TOOL_CYCLE[(idx + 1) % PT_TOOL_CYCLE.length];
        setToolState({ ptTool: nextTool });
        toast('Tool: ' + nextTool.charAt(0).toUpperCase() + nextTool.slice(1));
        return 'pt:tool-cycle';
      }
    }

    /* Commands Keyboard Focus (a..z) */
    if (state.ptKeyboardFocus && !mod && !alt && !shift) {
      if (low === 'r') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(1 / zoomStep());
        return 'pt:az-zoom-out';
      }
      if (low === 't') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(zoomStep());
        return 'pt:az-zoom-in';
      }
      if (low === 'e') {
        const S = HX.S;
        if (lastPtZoomTogglePrev != null && S && S.ui && typeof S.ui.zoom === 'number' && typeof HX.zoomBy === 'function') {
          const factor = lastPtZoomTogglePrev / Math.max(0.01, S.ui.zoom);
          lastPtZoomTogglePrev = null;
          HX.zoomBy(factor);
        } else {
          if (S && S.ui && typeof S.ui.zoom === 'number') lastPtZoomTogglePrev = S.ui.zoom;
          if (typeof HX.zoomToSelection === 'function') HX.zoomToSelection();
          else if (typeof HX.zoomBy === 'function') HX.zoomBy(zoomStep() * 2);
        }
        toast('Zoom Toggle');
        return 'pt:az-zoom-toggle';
      }
      if (low === 'l') {
        jumpClipBoundary(-1);
        return 'pt:az-prev-clip';
      }
      if (key === '\'') {
        jumpClipBoundary(1);
        return 'pt:az-next-clip';
      }
      if (key === ',') {
        nudgeSelectedClipBy(-1, false);
        return 'pt:az-nudge-left';
      }
      if (key === '.') {
        nudgeSelectedClipBy(1, false);
        return 'pt:az-nudge-right';
      }
      if (low === 'a') {
        trimClipToPlayhead('start');
        return 'pt:az-trim-start';
      }
      if (low === 's') {
        trimClipToPlayhead('end');
        return 'pt:az-trim-end';
      }
      if (low === 'b') {
        splitSelectedClipAtPlayhead();
        return 'pt:az-separate';
      }
      if (low === 'd') {
        applyClipFade('in');
        return 'pt:az-fade-in';
      }
      if (low === 'g') {
        applyClipFade('out');
        return 'pt:az-fade-out';
      }
      if (low === 'f') {
        applyClipFade('cross');
        return 'pt:az-crossfade';
      }
      if (low === 'z') {
        if (typeof HX.undo === 'function') HX.undo();
        return 'pt:az-undo';
      }
      if (low === 'x') {
        if (currentView() === 'session') {
          if (typeof HX.cutSessionSlots === 'function') HX.cutSessionSlots();
        } else if (typeof HX.cutClip === 'function') {
          HX.cutClip();
        }
        return 'pt:az-cut';
      }
      if (low === 'c') {
        if (currentView() === 'session') {
          if (typeof HX.copySessionSlots === 'function') HX.copySessionSlots();
        } else if (typeof HX.copyClip === 'function') {
          HX.copyClip();
        }
        return 'pt:az-copy';
      }
      if (low === 'v') {
        if (currentView() === 'session') {
          if (typeof HX.pasteToSession === 'function') HX.pasteToSession();
        } else if (typeof HX.pasteClip === 'function') {
          HX.pasteClip();
        }
        return 'pt:az-paste';
      }
      if (low === 'n') {
        const next = !state.ptInsertionFollowsPlayback;
        setToolState({ ptInsertionFollowsPlayback: next });
        toast('Insertion Follows Playback: ' + (next ? 'On' : 'Off'));
        return 'pt:az-insertion-follows';
      }
      if (low === 'p') {
        selectAdjacentTrack(-1);
        return 'pt:az-prev-track';
      }
      if (key === ';') {
        selectAdjacentTrack(1);
        return 'pt:az-next-track';
      }
    }

    return null;
  }

  /* ── Logic-style Key Handler ── */
  function handleLogicKey(e) {
    const mod = !!(e.metaKey || e.ctrlKey);
    const alt = !!e.altKey;
    const shift = !!e.shiftKey;
    const key = String(e.key || '');
    const low = key.toLowerCase();

    /* Floating Logic Tool Menu second-key handling */
    if (isLogicToolMenuOpen()) {
      if (key === 'Escape') {
        closeLogicToolMenu();
        return 'logic:tool-menu-close';
      }
      if (!alt && !shift && LOGIC_TOOL_BY_KEY[low]) {
        const picked = LOGIC_TOOL_BY_KEY[low];
        if (mod) {
          setToolState({ logicCmdTool: picked.id });
          toast('⌘-Click Tool: ' + picked.label);
        } else {
          setToolState({ logicMainTool: picked.id });
          toast('Tool: ' + picked.label);
        }
        closeLogicToolMenu();
        return 'logic:tool-pick-' + picked.id;
      }
      closeLogicToolMenu();
      return 'logic:tool-menu-close';
    }

    /* Control+M: Mute/unmute selected region */
    if (e.ctrlKey && !e.metaKey && !alt && !shift && low === 'm') {
      toggleClipDeactivate(true);
      return 'logic:region-mute';
    }

    /* Shift+N: Rename selected region */
    if (!mod && !alt && shift && low === 'n') {
      const info = getSelectedClipInfo();
      if (info && info.clip && typeof HX.renameClip === 'function') {
        HX.renameClip(info.clip.id);
      } else {
        toast('Select a region to rename');
      }
      return 'logic:rename-region';
    }

    /* Shift+Space: Play from Selection */
    if (!mod && !alt && shift && (key === ' ' || e.code === 'Space')) {
      const ts = HX.S && HX.S.ui && HX.S.ui.timeSel;
      const info = getSelectedClipInfo();
      if (ts && typeof ts.start === 'number') seekToBeat(ts.start);
      else if (info && info.clip) seekToBeat(Number(info.clip.start || 0));
      if (typeof HX.play === 'function') HX.play();
      else if (typeof HX.toggle === 'function') HX.toggle();
      return 'logic:play-from-selection';
    }

    /* ⌥⌘N: New Track */
    if (mod && alt && !shift && (low === 'n' || e.code === 'KeyN')) {
      if (typeof HX.openAddTrackMenu === 'function') HX.openAddTrackMenu();
      else if (typeof HX.addTrack === 'function') HX.addTrack('audio');
      return 'logic:new-track';
    }

    /* Modifier shortcuts (⌘T, ⌘R, ⌘J, ⌘U, ⌘D, ⌘K, ⌘←, ⌘→) */
    if (mod && !alt && !shift) {
      if (low === 't') {
        splitSelectedClipAtPlayhead();
        return 'logic:split-region';
      }
      if (low === 'r') {
        duplicateSelectedClip();
        return 'logic:repeat-region';
      }
      if (low === 'j') {
        consolidateSelectedClip();
        return 'logic:join-regions';
      }
      if (low === 'd') {
        duplicateSelectedTrack();
        return 'logic:duplicate-track';
      }
      if (low === 'k') {
        clickEl('#btnMidiKbd');
        const kbdBtn = qs('#btnMidiKbd');
        const next = (kbdBtn && kbdBtn.classList) ? kbdBtn.classList.contains('on') : !getToolState().logicMusicalTyping;
        setToolState({ logicMusicalTyping: next });
        toast('Musical Typing: ' + (next ? 'On' : 'Off'));
        return 'logic:musical-typing';
      }
      if (low === 'u') {
        if (typeof HX.loopSelectedClips === 'function') HX.loopSelectedClips();
        else if (typeof HX.loopToSelectedClip === 'function') HX.loopToSelectedClip();
        const S = HX.S;
        if (S && S.transport && !S.transport.loop) {
          if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
          else clickEl('#btnLoop');
        } else if (!S || !S.transport) {
          if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
          else clickEl('#btnLoop');
        }
        return 'logic:cycle-by-selection';
      }
      if (key === 'ArrowLeft') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(1 / zoomStep());
        return 'logic:zoom-out';
      }
      if (key === 'ArrowRight') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(zoomStep());
        return 'logic:zoom-in';
      }
    }

    /* Rewind / Forward 1 bar (,/.) or 8 bars (Shift+,/.) */
    if (!mod && !alt) {
      if (key === ',' || key === '<') {
        const bars = (shift || key === '<') ? 8 : 1;
        const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
        const nextBeat = Math.max(0, pos - bars * 4);
        if (typeof HX.locate === 'function') HX.locate(nextBeat);
        return bars === 8 ? 'logic:rewind-8' : 'logic:rewind-1';
      }
      if (key === '.' || key === '>') {
        const bars = (shift || key === '>') ? 8 : 1;
        const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
        const nextBeat = pos + bars * 4;
        if (typeof HX.locate === 'function') HX.locate(nextBeat);
        return bars === 8 ? 'logic:forward-8' : 'logic:forward-1';
      }
    }

    /* Single-key Logic-style shortcuts */
    if (!mod && !alt && !shift) {
      if (low === 't') {
        openLogicToolMenu();
        return 'logic:tool-menu-open';
      }
      if (low === 'r') {
        if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec();
        return 'logic:record';
      }
      if (low === 'c') {
        if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
        return 'logic:cycle';
      }
      if (low === 'k') {
        if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro();
        return 'logic:metronome';
      }
      if (low === 'x') {
        const cur = HX.S && HX.S.ui ? HX.S.ui.view : 'arrange';
        const next = cur === 'mixer' ? 'arrange' : 'mixer';
        if (typeof HX.setView === 'function') HX.setView(next);
        else if (HX.S && HX.S.ui) HX.S.ui.view = next;
        return 'logic:toggle-mixer';
      }
      if (low === 'p') {
        if (typeof HX.togglePianoRoll === 'function') HX.togglePianoRoll();
        else openClipDetailView(null, null);
        return 'logic:toggle-piano-roll';
      }
      if (low === 'o') {
        openBrowserTab(/loop|sample|audio/i, 'Loop Browser');
        return 'logic:toggle-loops';
      }
      if (low === 'f') {
        openBrowserTab(/file|project|media/i, 'All Files Browser');
        return 'logic:toggle-files-browser';
      }
      if (low === 'z') {
        if (typeof HX.zoomToSelection === 'function') HX.zoomToSelection();
        else if (typeof HX.zoomFit === 'function') HX.zoomFit();
        return 'logic:zoom-fit';
      }
      if (key === '/') {
        const here = typeof HX.pos === 'function' ? Number(HX.pos()) || 0 : 0;
        const curBar = Math.floor(HX.barOf ? HX.barOf(here) : here / 4 + 1);
        if (typeof HX.promptDialog === 'function') {
          HX.promptDialog({ title: 'Go to Position', label: 'Bar number:', defaultValue: String(curBar), okLabel: 'Jump' }).then((val) => {
            const barNum = val != null ? parseFloat(val) : NaN;
            if (isFinite(barNum) && barNum >= 1) {
              const to = HX.barStart ? HX.barStart(barNum) : (barNum - 1) * 4;
              seekToBeat(to);
              if (typeof HX.scrollToBeat === 'function') HX.scrollToBeat(to);
            }
          });
        } else {
          toast('Go to Position');
        }
        return 'logic:go-to-position';
      }
      if (low === 'e') {
        if (typeof HX.togglePianoRoll === 'function') {
          HX.togglePianoRoll();
        } else {
          const appEl = qs('#app');
          const closed = !!(appEl && appEl.classList && appEl.classList.contains('bottom-min'));
          const curTab = (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices';
          if (!closed && curTab === 'clip') {
            if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
          } else {
            if (HX.S && HX.S.ui) HX.S.ui.bottom = 'clip';
            if (closed && typeof HX.toggleBottom === 'function') HX.toggleBottom();
            clickEl('#bottom [data-b="clip"]');
            if (typeof HX.emit === 'function') HX.emit('bottom');
          }
        }
        return 'logic:toggle-editor';
      }
      if (low === 'b') {
        if (!clickEl('#togDevices') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
        return 'logic:toggle-smart-controls';
      }
      if (low === 'y') {
        if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
        return 'logic:toggle-library';
      }
      if (low === 'i') {
        if (HX.emulator && typeof HX.emulator.toggleLogicInspector === 'function') {
          HX.emulator.toggleLogicInspector();
        } else if (typeof HX.toggleInspector === 'function') {
          HX.toggleInspector();
        } else {
          const appEl = qs('#app');
          if (appEl && appEl.classList) appEl.classList.toggle('logic-inspector-open');
        }
        return 'logic:toggle-inspector';
      }
      if (low === 'a') {
        toggleAutomationMode();
        return 'logic:toggle-automation';
      }
      if (key === 'Enter' || key === 'Return') {
        if (!clickEl('#btnStart') && typeof HX.locate === 'function') HX.locate(0);
        return 'logic:return-bar-1';
      }
    }

    return null;
  }

  /* ── GB-style (.band Home Studio) Key Handler ── */
  function handleGbKey(e) {
    const mod = !!(e.metaKey || e.ctrlKey);
    const alt = !!e.altKey;
    const shift = !!e.shiftKey;
    const key = String(e.key || '');
    const low = key.toLowerCase();

    /* Control+M: Mute/unmute selected region */
    if (e.ctrlKey && !e.metaKey && !alt && !shift && low === 'm') {
      toggleClipDeactivate(true);
      return 'gb:region-mute';
    }

    /* Shift+K: Toggle Count-In */
    if (!mod && !alt && shift && low === 'k') {
      if (HX.emulator && typeof HX.emulator.toggleGbCountIn === 'function') {
        HX.emulator.toggleGbCountIn();
      }
      return 'gb:toggle-count-in';
    }

    /* ⌥⌘N: New Track */
    if (mod && alt && !shift && (low === 'n' || e.code === 'KeyN')) {
      if (typeof HX.openAddTrackMenu === 'function') HX.openAddTrackMenu();
      else if (typeof HX.addTrack === 'function') HX.addTrack('audio');
      return 'gb:new-track';
    }

    /* Modifier shortcuts (⌘T, ⌘R, ⌘J, ⌘U, ⌘D, ⌘K, ⌘⌫, ⌘←, ⌘→) */
    if (mod && !alt && !shift) {
      if (low === 't') {
        splitSelectedClipAtPlayhead();
        return 'gb:split-region';
      }
      if (low === 'r') {
        duplicateSelectedClip();
        return 'gb:repeat-region';
      }
      if (low === 'j') {
        consolidateSelectedClip();
        return 'gb:join-regions';
      }
      if (low === 'd') {
        duplicateSelectedTrack();
        return 'gb:duplicate-track';
      }
      if (low === 'k') {
        clickEl('#btnMidiKbd');
        const kbdBtn = qs('#btnMidiKbd');
        const next = (kbdBtn && kbdBtn.classList) ? kbdBtn.classList.contains('on') : !getToolState().gbMusicalTyping;
        setToolState({ gbMusicalTyping: next });
        toast('Musical Typing: ' + (next ? 'On' : 'Off'));
        return 'gb:musical-typing';
      }
      if (key === 'Backspace' || key === 'Delete') {
        deleteSelectedTrack();
        return 'gb:delete-track';
      }
      if (low === 'u') {
        if (typeof HX.loopSelectedClips === 'function') HX.loopSelectedClips();
        else if (typeof HX.loopToSelectedClip === 'function') HX.loopToSelectedClip();
        const S = HX.S;
        if (S && S.transport && !S.transport.loop) {
          if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
          else clickEl('#btnLoop');
        } else if (!S || !S.transport) {
          if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
          else clickEl('#btnLoop');
        }
        return 'gb:cycle-by-selection';
      }
      if (key === 'ArrowLeft') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(1 / zoomStep());
        return 'gb:zoom-out';
      }
      if (key === 'ArrowRight') {
        if (typeof HX.zoomBy === 'function') HX.zoomBy(zoomStep());
        return 'gb:zoom-in';
      }
    }

    /* Rewind / Forward 1 bar (,/.) or 8 bars (Shift+,/.) */
    if (!mod && !alt) {
      if (key === ',' || key === '<') {
        const bars = (shift || key === '<') ? 8 : 1;
        const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
        const nextBeat = Math.max(0, pos - bars * 4);
        if (typeof HX.locate === 'function') HX.locate(nextBeat);
        return bars === 8 ? 'gb:rewind-8' : 'gb:rewind-1';
      }
      if (key === '.' || key === '>') {
        const bars = (shift || key === '>') ? 8 : 1;
        const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
        const nextBeat = pos + bars * 4;
        if (typeof HX.locate === 'function') HX.locate(nextBeat);
        return bars === 8 ? 'gb:forward-8' : 'gb:forward-1';
      }
    }

    /* Single-key GB-style Home Studio shortcuts */
    if (!mod && !alt && !shift) {
      /* Block X — GB-style has no Mixer! */
      if (low === 'x') {
        toast('GB-style has no Mixer view');
        return 'gb:blocked-mixer';
      }
      if (low === 'r') {
        if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec();
        return 'gb:record';
      }
      if (low === 'c') {
        if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
        return 'gb:cycle';
      }
      if (low === 'k') {
        if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro();
        return 'gb:metronome';
      }
      if (low === 'b') {
        if (!clickEl('#togDevices') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
        return 'gb:toggle-smart-controls';
      }
      if (low === 'y') {
        if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
        return 'gb:toggle-library';
      }
      if (low === 'o') {
        openBrowserTab(/loop|sample|audio/i, 'Loop Browser');
        return 'gb:toggle-loops';
      }
      if (low === 'f') {
        openBrowserTab(/media|file|audio/i, 'Media Browser');
        return 'gb:toggle-media';
      }
      if (low === 'p') {
        if (typeof HX.togglePianoRoll === 'function') HX.togglePianoRoll();
        else openClipDetailView(null, null);
        return 'gb:toggle-piano-roll';
      }
      if (low === 'l') {
        const info = getSelectedClipInfo();
        if (info && info.clip) toggleLoopSpecificClip(info.track, info.clip);
        else toast('Select a region to loop');
        return 'gb:loop-region';
      }
      if (low === 'e') {
        if (typeof HX.togglePianoRoll === 'function') {
          HX.togglePianoRoll();
        } else {
          const appEl = qs('#app');
          const closed = !!(appEl && appEl.classList && appEl.classList.contains('bottom-min'));
          const curTab = (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices';
          if (!closed && curTab === 'clip') {
            if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
          } else {
            if (HX.S && HX.S.ui) HX.S.ui.bottom = 'clip';
            if (closed && typeof HX.toggleBottom === 'function') HX.toggleBottom();
            clickEl('#bottom [data-b="clip"]');
            if (typeof HX.emit === 'function') HX.emit('bottom');
          }
        }
        return 'gb:toggle-editor';
      }
      if (low === 'i') {
        toggleGbQuickHelp();
        return 'gb:toggle-quick-help';
      }
      if (low === 'a') {
        toggleAutomationMode();
        return 'gb:toggle-automation';
      }
      if (key === 'Enter' || key === 'Return') {
        if (!clickEl('#btnStart') && typeof HX.locate === 'function') HX.locate(0);
        return 'gb:return-bar-1';
      }
    }

    return null;
  }

  /* ── FL-style Key Handler ── */
  function handleFlKey(e) {
    const mod = !!(e.metaKey || e.ctrlKey);
    const alt = !!e.altKey;
    const shift = !!e.shiftKey;
    const key = String(e.key || '');
    const low = key.toLowerCase();

    if (!mod && !alt && !shift) {
      if (key === 'F5') {
        if (typeof HX.setView === 'function') HX.setView('arrange');
        return 'fl:view-playlist';
      }
      if (key === 'F6') {
        if (typeof HX.setView === 'function') HX.setView('session');
        return 'fl:view-channel-rack';
      }
      if (key === 'F7') {
        if (typeof HX.togglePianoRoll === 'function') HX.togglePianoRoll();
        else openClipDetailView(null, null);
        return 'fl:view-piano-roll';
      }
      if (key === 'F9') {
        const nextView = HX.S && HX.S.ui && HX.S.ui.view === 'mixer' ? 'arrange' : 'mixer';
        if (typeof HX.setView === 'function') HX.setView(nextView);
        return 'fl:view-mixer';
      }
      if (low === 'l') {
        const st = getToolState();
        const nextMode = st.flMode === 'pat' ? 'song' : 'pat';
        setToolState({ flMode: nextMode });
        if (typeof HX.setView === 'function') HX.setView(nextMode === 'pat' ? 'session' : 'arrange');
        toast('FL Mode: ' + (nextMode === 'pat' ? 'PAT' : 'SONG'));
        return 'fl:toggle-pat-song';
      }
      const flToolMap = { p: 'draw', b: 'paint', d: 'delete', t: 'mute', c: 'slice', e: 'select', z: 'zoom' };
      if (flToolMap[low]) {
        const tool = flToolMap[low];
        setToolState({ flTool: tool });
        const hintEl = qs('#flHintText');
        if (hintEl) hintEl.textContent = 'Tool: ' + tool.charAt(0).toUpperCase() + tool.slice(1);
        toast('Playlist Tool: ' + tool.charAt(0).toUpperCase() + tool.slice(1));
        return 'fl:tool-' + tool;
      }
      if (low === 'r') {
        if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec();
        return 'fl:record';
      }
    }
    if (!mod && alt && !shift && key === 'F8') {
      if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
      return 'fl:toggle-browser';
    }
    if (mod && !alt && !shift && low === 'm') {
      if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro();
      return 'fl:metronome';
    }
    return null;
  }

  /* ── REAPER Key Handler ── */
  function handleReaperKey(e) {
    const mod = !!(e.metaKey || e.ctrlKey);
    const alt = !!e.altKey;
    const shift = !!e.shiftKey;
    const key = String(e.key || '');
    const low = key.toLowerCase();

    if (!mod && !alt && !shift) {
      if (low === 's') {
        if (getToolState().reaperLock) { toast('Item Locking is On (press L to unlock)'); return 'reaper:locked'; }
        splitSelectedClipAtPlayhead();
        return 'reaper:split-item';
      }
      if (low === 'l') {
        const nextLock = !getToolState().reaperLock;
        setToolState({ reaperLock: nextLock });
        toast('Item Locking: ' + (nextLock ? 'On' : 'Off'));
        return 'reaper:toggle-lock';
      }
      if (low === 'f') {
        const appEl = qs('#app');
        const closed = !!(appEl && appEl.classList && appEl.classList.contains('bottom-min'));
        const curTab = (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices';
        if (!closed && curTab === 'devices') {
          if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
        } else {
          if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
          if (closed && typeof HX.toggleBottom === 'function') HX.toggleBottom();
          clickEl('#bottom [data-b="devices"]');
          if (typeof HX.emit === 'function') HX.emit('bottom');
        }
        toast('FX Chain toggled');
        return 'reaper:toggle-fx';
      }
      if (low === 'r') {
        if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
        return 'reaper:toggle-repeat';
      }
      if (key === 'Home') {
        if (!clickEl('#btnStart') && typeof HX.locate === 'function') HX.locate(0);
        return 'reaper:go-start';
      }
    }
    if (!mod && alt && !shift) {
      if (low === 'p') {
        const modes = ['Off', 'Track', 'All'];
        const cur = getToolState().reaperRipple || 'Off';
        const next = modes[(modes.indexOf(cur) + 1) % modes.length];
        setToolState({ reaperRipple: next });
        toast('Ripple Edit: ' + next);
        return 'reaper:cycle-ripple';
      }
      if (low === 's') {
        if (!clickEl('#gridSnapBtn') && HX.arrange && typeof HX.arrange.toggleSnap === 'function') HX.arrange.toggleSnap();
        toast('Snap to Grid toggled');
        return 'reaper:toggle-snap';
      }
      if (low === 'x') {
        const next = !getToolState().reaperAutoXfade;
        setToolState({ reaperAutoXfade: next });
        toast('Auto-Crossfade: ' + (next ? 'On' : 'Off'));
        return 'reaper:toggle-xfade';
      }
    }
    if (mod && !alt && !shift) {
      if (low === 'm') {
        const nextView = HX.S && HX.S.ui && HX.S.ui.view === 'mixer' ? 'arrange' : 'mixer';
        if (typeof HX.setView === 'function') HX.setView(nextView);
        return 'reaper:toggle-mixer';
      }
      if (low === 'r') {
        if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec();
        return 'reaper:record';
      }
    }
    if (mod && alt && !shift && low === 'x') {
      if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
      return 'reaper:toggle-media-explorer';
    }
    return null;
  }

  /* ── Top-level keydown dispatcher ── */
  function handleKey(e) {
    if (!e) return false;
    if (!isEmulatorActive()) return false;
    if (isNoEngineScreen()) return false;

    const emu = activeEmulatorId();

    /* Always allow Escape to close floating emulator popovers even if modal/focus check would skip */
    if (e.key === 'Escape' && isLogicToolMenuOpen()) {
      closeLogicToolMenu();
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
      lastAction = 'logic:tool-menu-close';
      return true;
    }
    if (e.key === 'Escape' && isGbQuickHelpOpen()) {
      closeGbQuickHelp();
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
      lastAction = 'gb:quick-help-close';
      return true;
    }

    if (isTyping(e)) return false;
    if (isModalOpen()) return false;

    const isSpaceOrEnter = e.key === ' ' || e.code === 'Space' || e.key === 'Enter' || e.key === 'Return';
    if (isSpaceOrEnter && isInteractiveControl(e)) return false;

    const keyStr = String(e.key || '');
    if (isExemptView() && !e.metaKey && !e.ctrlKey && !e.altKey && keyStr.length === 1) {
      return false;
    }

    let action = null;
    if (emu === 'ableton') action = handleAbletonKey(e);
    else if (emu === 'pt') action = handlePtKey(e);
    else if (emu === 'logic') action = handleLogicKey(e);
    else if (emu === 'gb') action = handleGbKey(e);
    else if (emu === 'fl') action = handleFlKey(e);
    else if (emu === 'reaper') action = handleReaperKey(e);

    if (action) {
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
      lastAction = action;
      return true;
    }
    return false;
  }

  /* ── Timeline & clip pointer hit-testing and real tool gestures on #viewArrange ── */
  function getClipRelativeCoords(e) {
    const target = e && e.target;
    const S = HX.S;

    /* 1. Canvas-based Arrangement hit-testing on .arr-lanes */
    const lanesWrap = (target && typeof target.closest === 'function' && target.closest('.arr-lanes'))
      || qs('#viewArrange .arr-lanes');
    if (lanesWrap && typeof lanesWrap.getBoundingClientRect === 'function' && S && S.session && S.ui) {
      const rect = lanesWrap.getBoundingClientRect();
      if (rect && rect.width > 0 && rect.height > 0 &&
          typeof e.clientX === 'number' && typeof e.clientY === 'number' &&
          e.clientX >= rect.left && e.clientX <= rect.right &&
          e.clientY >= rect.top && e.clientY <= rect.bottom) {
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        const zoom = Math.max(1, Number(S.ui.zoom) || 24);
        const scrollX = Number(S.ui.scrollX) || 0;
        const beat = Math.max(0, x / zoom + scrollX);
        const tracks = S.session.tracks || [];
        let curY = 0;
        if (HX.auto && typeof HX.auto.tempoRows === 'function') {
          const tRows = HX.auto.tempoRows() || [];
          for (let i = 0; i < tRows.length; i++) curY += Number(tRows[i].hgt || 0);
        }
        let hitTrack = null;
        let rowY = 0;
        let rowH = 62;
        for (let i = 0; i < tracks.length; i++) {
          const t = tracks[i];
          if (!t) continue;
          if (HX.groups && typeof HX.groups.hidden === 'function' && HX.groups.hidden(t)) continue;
          if (typeof HX.trackMatchesFilter === 'function' && !HX.trackMatchesFilter(t)) continue;
          const th = (HX.tv && typeof HX.tv.get === 'function') ? Number(HX.tv.get(t) || 62) : Number(t.h || 62);
          if (y >= curY && y < curY + th) {
            hitTrack = t;
            rowY = curY;
            rowH = th;
            break;
          }
          curY += th;
          if (HX.takes && typeof HX.takes.rows === 'function') {
            const takeRows = HX.takes.rows(t, curY) || [];
            for (let k = 0; k < takeRows.length; k++) curY += Number(takeRows[k].hgt || 0);
          }
          if (HX.auto && typeof HX.auto.rows === 'function') {
            const autoRows = HX.auto.rows(t, curY) || [];
            for (let k = 0; k < autoRows.length; k++) curY += Number(autoRows[k].hgt || 0);
          }
        }
        if (hitTrack) {
          const clips = hitTrack.clips || [];
          let hitClip = null;
          for (let j = clips.length - 1; j >= 0; j--) {
            const c = clips[j];
            if (!c) continue;
            const cs = Number(c.start || 0);
            const ce = cs + Number(c.len || 0);
            if (beat >= cs && beat <= ce) {
              hitClip = c;
              break;
            }
          }
          if (hitClip) {
            const cx0 = (Number(hitClip.start || 0) - scrollX) * zoom;
            const cx1 = (Number(hitClip.start || 0) + Number(hitClip.len || 0) - scrollX) * zoom;
            const w = Math.max(1, cx1 - cx0);
            const h = Math.max(1, rowH - 2);
            return {
              onClip: true,
              onLane: true,
              clipEl: null,
              track: hitTrack,
              clip: hitClip,
              beat,
              x,
              y,
              relX: x - cx0,
              relY: y - (rowY + 1),
              width: w,
              height: h,
              rowY,
              rowH,
              lanesWrap,
              rect,
              zoom,
              scrollX,
            };
          }
          return {
            onClip: false,
            onLane: true,
            clipEl: null,
            track: hitTrack,
            clip: null,
            beat,
            x,
            y,
            relX: 0.5,
            relY: 0.5,
            width: 0,
            height: rowH,
            rowY,
            rowH,
            lanesWrap,
            rect,
            zoom,
            scrollX,
          };
        }
      }
    }

    /* 2. Fallback: DOM .clip / [data-clip-id] hit-testing */
    const clipEl = target && typeof target.closest === 'function' ? target.closest('.clip, [data-clip-id]') : null;
    if (!clipEl || typeof clipEl.getBoundingClientRect !== 'function') {
      return { onClip: false, onLane: false, clipEl: null, track: null, clip: null, beat: null, x: 0, y: 0, relX: 0.5, relY: 0.5, width: 0, height: 0 };
    }
    const r = clipEl.getBoundingClientRect();
    const w = r.width || 1;
    const h = r.height || 1;
    const relX = (e.clientX || 0) - r.left;
    const relY = (e.clientY || 0) - r.top;
    const clipId = (clipEl.dataset && clipEl.dataset.clipId) || (typeof clipEl.getAttribute === 'function' && clipEl.getAttribute('data-clip-id')) || null;
    let found = clipId && typeof HX.findClip === 'function' ? HX.findClip(clipId) : null;
    if (!found) found = getSelectedClipInfo();
    const clip = found && found.clip ? found.clip : null;
    const track = found && found.track ? found.track : null;
    const beat = clip ? (Number(clip.start || 0) + Math.max(0, Math.min(1, relX / w)) * Number(clip.len || 0)) : (typeof HX.pos === 'function' ? HX.pos() : 0);
    return {
      onClip: true,
      onLane: true,
      clipEl,
      track,
      clip,
      beat,
      x: relX,
      y: relY,
      relX,
      relY,
      width: w,
      height: h,
    };
  }

  function clientXToBeat(clientX, hit) {
    const S = HX.S;
    const rect = hit && hit.rect;
    const zoom = (hit && hit.zoom) || (S && S.ui && Number(S.ui.zoom)) || 24;
    const scrollX = (hit && typeof hit.scrollX === 'number') ? hit.scrollX : ((S && S.ui && Number(S.ui.scrollX)) || 0);
    if (rect) return Math.max(0, (clientX - rect.left) / Math.max(1, zoom) + scrollX);
    return Math.max(0, Number(hit && hit.beat) || 0);
  }

  function startPointerDrag(onMove, onUp) {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const moveFn = (ev) => { if (onMove) onMove(ev); };
    const upFn = (ev) => {
      window.removeEventListener('pointermove', moveFn, true);
      window.removeEventListener('pointerup', upFn, true);
      window.removeEventListener('pointercancel', upFn, true);
      if (onUp) onUp(ev);
    };
    window.addEventListener('pointermove', moveFn, true);
    window.addEventListener('pointerup', upFn, true);
    window.addEventListener('pointercancel', upFn, true);
  }

  function startTimeSelDrag(e, hit) {
    const S = HX.S;
    const startX = e.clientX || 0;
    const startY = e.clientY || 0;
    const anchorBeat = snapBeatVal(hit.beat != null ? hit.beat : 0, e);
    let dragged = false;
    startPointerDrag(
      (mv) => {
        if (Math.hypot((mv.clientX || 0) - startX, (mv.clientY || 0) - startY) < 4) return;
        dragged = true;
        const curBeat = snapBeatVal(clientXToBeat(mv.clientX || 0, hit), mv);
        const b0 = Math.min(anchorBeat, curBeat);
        const b1 = Math.max(anchorBeat, curBeat);
        if (S && S.ui) {
          S.ui.timeSel = b1 > b0 + 1e-4 ? { start: b0, end: b1, trackIds: hit.track ? [hit.track.id] : [] } : null;
        }
        if (HX.arrange) HX.arrange.dirty = true;
      },
      (up) => {
        if (!dragged) {
          if (S && S.ui) S.ui.timeSel = null;
          seekToBeat(anchorBeat);
        } else {
          const curBeat = snapBeatVal(clientXToBeat(up.clientX || 0, hit), up);
          const b0 = Math.min(anchorBeat, curBeat);
          const b1 = Math.max(anchorBeat, curBeat);
          if (S && S.ui) {
            S.ui.timeSel = b1 > b0 + 1e-4 ? { start: b0, end: b1, trackIds: hit.track ? [hit.track.id] : [] } : null;
          }
          if (HX.arrange) HX.arrange.dirty = true;
        }
      }
    );
  }

  function startFadeDrag(e, hit, forcedSide) {
    const clip = hit.clip;
    const track = hit.track;
    if (!clip || !track) return;
    const start = Number(clip.start || 0);
    const len = Math.max(0.25, Number(clip.len || 0));
    const end = start + len;
    const maxFade = len / 2;
    const nx = hit.width > 0 ? hit.relX / hit.width : 0.5;
    const side = forcedSide || (nx <= 0.5 ? 'in' : 'out');
    const before = {
      fin: Number(clip.fadeIn || 0),
      fout: Number(clip.fadeOut || 0),
      shapeIn: clip.fadeInShape,
      shapeOut: clip.fadeOutShape,
    };
    const applyAt = (beat) => {
      let nextFin = before.fin;
      let nextFout = before.fout;
      if (side === 'in') nextFin = Math.max(0.05, Math.min(maxFade, beat - start));
      else nextFout = Math.max(0.05, Math.min(maxFade, end - beat));
      clip.fadeIn = nextFin;
      clip.fadeOut = nextFout;
      if (HX.arrange) HX.arrange.dirty = true;
      return { fin: nextFin, fout: nextFout, shapeIn: before.shapeIn, shapeOut: before.shapeOut };
    };
    let latest = applyAt(hit.beat != null ? hit.beat : (side === 'in' ? start + 0.5 : end - 0.5));
    startPointerDrag(
      (mv) => { latest = applyAt(clientXToBeat(mv.clientX || 0, hit)); },
      () => {
        if (typeof HX.commit === 'function') {
          HX.commit((side === 'in' ? 'Fade In ' : 'Fade Out ') + (clip.name || 'clip'), [
            { trackId: track.id, param: 'regionFades', key: clip.id, before, after: latest },
          ]);
        }
        if (HX.arrange) HX.arrange.dirty = true;
      }
    );
  }

  function startTrimDrag(e, hit, forcedEdge) {
    const clip = hit.clip;
    const track = hit.track;
    if (!clip || !track) return;
    const origStart = Number(clip.start || 0);
    const origLen = Math.max(0.25, Number(clip.len || 0));
    const origEnd = origStart + origLen;
    const nx = hit.width > 0 ? hit.relX / hit.width : 0.5;
    const edge = forcedEdge || (nx <= 0.5 ? 'start' : 'end');
    let nextStart = origStart;
    let nextLen = origLen;
    let moved = false;
    startPointerDrag(
      (mv) => {
        moved = true;
        const b = snapBeatVal(clientXToBeat(mv.clientX || 0, hit), mv);
        if (edge === 'start') {
          nextStart = Math.max(0, Math.min(origEnd - 0.25, b));
          nextLen = origEnd - nextStart;
        } else {
          const ne = Math.max(origStart + 0.25, b);
          nextLen = ne - origStart;
        }
        clip.start = nextStart;
        clip.len = nextLen;
        if (HX.arrange) HX.arrange.dirty = true;
      },
      () => {
        if (!moved) return;
        if (typeof HX.commit === 'function') {
          HX.commit('Trim ' + (clip.name || 'clip'), [
            { trackId: track.id, param: 'regionTrim', key: clip.id, before: { start: origStart, len: origLen }, after: { start: nextStart, len: nextLen } },
          ]);
        }
        if (HX.arrange) HX.arrange.dirty = true;
      }
    );
  }

  function startAltDuplicateDrag(e, hit) {
    const clip = hit.clip;
    const track = hit.track;
    if (!clip || !track) return;
    const startX = e.clientX || 0;
    const startY = e.clientY || 0;
    const origStart = Number(clip.start || 0);
    const grabOffset = (hit.beat != null ? hit.beat : origStart) - origStart;
    let dragged = false;
    startPointerDrag(
      (mv) => {
        if (Math.hypot((mv.clientX || 0) - startX, (mv.clientY || 0) - startY) >= 5) {
          dragged = true;
        }
      },
      (up) => {
        if (!dragged) return;
        const dropBeat = snapBeatVal(Math.max(0, clientXToBeat(up.clientX || 0, hit) - grabOffset), up);
        duplicateClipToBeat(track, clip, dropBeat);
      }
    );
  }

  function snapShuffleStart(track, clip, proposedStart) {
    const others = (track.clips || []).filter((c) => c && c.id !== clip.id)
      .sort((a, b) => Number(a.start || 0) - Number(b.start || 0));
    if (!others.length) return 0;
    let best = 0;
    let bestDist = Math.abs(proposedStart - 0);
    for (let i = 0; i < others.length; i++) {
      const end = Number(others[i].start || 0) + Number(others[i].len || 0);
      const d = Math.abs(proposedStart - end);
      if (d < bestDist) { bestDist = d; best = end; }
    }
    return Math.max(0, best);
  }

  function startPtGrabberDrag(e, hit, ptMode) {
    const clip = hit.clip;
    const track = hit.track;
    if (!clip || !track) return;
    if (typeof HX.select === 'function') HX.select(track.id, clip.id);
    if (ptMode === 'spot') {
      const curBar = Math.floor(HX.barOf ? HX.barOf(clip.start) : Number(clip.start || 0) / 4 + 1);
      const applySpot = (targetBar) => {
        const targetStart = HX.barStart ? HX.barStart(targetBar) : Math.max(0, (targetBar - 1) * 4);
        const before = { trackId: track.id, start: Number(clip.start || 0) };
        if (typeof HX.commit === 'function') {
          HX.commit('Spot ' + (clip.name || 'clip'), [
            { trackId: track.id, param: 'regionMove', key: clip.id, before, after: { trackId: track.id, start: targetStart } },
          ]);
        } else {
          clip.start = targetStart;
        }
        if (HX.arrange) HX.arrange.dirty = true;
        toast('Spotted to Bar ' + targetBar);
      };
      if (typeof HX.promptDialog === 'function') {
        HX.promptDialog({ title: 'Spot Clip', label: 'Move "' + (clip.name || 'Clip') + '" to bar:', defaultValue: String(curBar), okLabel: 'Spot' }).then((val) => {
          const parsed = val != null ? parseFloat(val) : NaN;
          if (isFinite(parsed) && parsed >= 1) applySpot(parsed);
        });
      } else {
        applySpot(curBar);
      }
      return;
    }

    const startX = e.clientX || 0;
    const origStart = Number(clip.start || 0);
    const grabOffset = (hit.beat != null ? hit.beat : origStart) - origStart;
    let nextStart = origStart;
    let moved = false;
    startPointerDrag(
      (mv) => {
        if (Math.abs((mv.clientX || 0) - startX) < 3 && !moved) return;
        moved = true;
        const raw = Math.max(0, clientXToBeat(mv.clientX || 0, hit) - grabOffset);
        if (ptMode === 'shuffle') nextStart = snapShuffleStart(track, clip, raw);
        else if (ptMode === 'slip') nextStart = raw;
        else nextStart = snapBeatVal(raw, mv);
        clip.start = nextStart;
        if (HX.arrange) HX.arrange.dirty = true;
      },
      () => {
        if (!moved) return;
        if (ptMode === 'shuffle') {
          /* Ensure seamless non-overlapping layout after shuffle snap */
          const sorted = (track.clips || []).slice().sort((a, b) => Number(a.start || 0) - Number(b.start || 0));
          let cursor = 0;
          for (let i = 0; i < sorted.length; i++) {
            if (sorted[i].start < cursor) sorted[i].start = cursor;
            cursor = Number(sorted[i].start || 0) + Number(sorted[i].len || 0);
          }
          nextStart = Number(clip.start || 0);
        }
        if (typeof HX.commit === 'function') {
          HX.commit('Move ' + (clip.name || 'clip'), [
            { trackId: track.id, param: 'regionMove', key: clip.id, before: { trackId: track.id, start: origStart }, after: { trackId: track.id, start: nextStart } },
          ]);
        }
        if (HX.arrange) HX.arrange.dirty = true;
      }
    );
  }

  function bindArrangePointers() {
    const viewArrange = qs('#viewArrange');
    if (!viewArrange || typeof viewArrange.addEventListener !== 'function') return;

    viewArrange.addEventListener('pointermove', (e) => {
      if (typeof e.clientX === 'number' && typeof e.clientY === 'number') {
        lastPointerPos = { x: e.clientX, y: e.clientY };
      }
      if (!isEmulatorActive() || isNoEngineScreen() || isModalOpen()) return;
      const emu = activeEmulatorId();
      const st = getToolState();
      const info = getClipRelativeCoords(e);
      if (emu === 'pt' && st.ptTool === 'smart') {
        const zone = info.onClip ? resolvePtSmartToolZone(info.relX, info.relY, info.width, info.height) : 'selector';
        syncCursor('pt', st, zone, false);
      } else if (emu === 'logic') {
        syncCursor('logic', st, null, !!(e.metaKey || e.ctrlKey));
      } else if (emu === 'ableton') {
        const res = resolveClickBehavior('ableton', Object.assign({}, info, { altKey: !!e.altKey }));
        if (document.documentElement && document.documentElement.dataset) {
          document.documentElement.dataset.emuCursor = res.cursor;
        }
      } else if (emu === 'gb') {
        const res = resolveClickBehavior('gb', Object.assign({}, info, { altKey: !!e.altKey }));
        if (document.documentElement && document.documentElement.dataset) {
          document.documentElement.dataset.emuCursor = res.cursor;
        }
      }
    });

    /* Capture phase so emulator pointer tools intercept before default arrange.js handlers */
    viewArrange.addEventListener('pointerdown', (e) => {
      if (!isEmulatorActive() || isNoEngineScreen() || isModalOpen()) return;
      if (typeof e.button === 'number' && e.button !== 0) return;
      if (isLogicToolMenuOpen()) closeLogicToolMenu();
      if (isGbQuickHelpOpen()) closeGbQuickHelp();
      const emu = activeEmulatorId();
      const st = getToolState();
      const info = getClipRelativeCoords(e);
      if (!info.onLane && !info.onClip) return;

      const res = resolveClickBehavior(emu, Object.assign({}, info, {
        metaKey: !!e.metaKey,
        ctrlKey: !!e.ctrlKey,
        altKey: !!e.altKey,
        shiftKey: !!e.shiftKey,
      }));

      /* ── Ableton Live 12 pointer behaviors ── */
      if (emu === 'ableton') {
        if (info.onClip && e.altKey) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startAltDuplicateDrag(e, info);
          lastAction = 'ableton:pointer-alt-drag-duplicate';
          return;
        }
        if (info.beat != null && (!info.onClip || res.action === 'place-insert-marker')) {
          const snapped = snapBeatVal(info.beat, e);
          seekToBeat(snapped);
          lastAction = 'ableton:pointer-insert-marker';
        }
        return;
      }

      /* ── Logic-style pointer tools ── */
      if (emu === 'logic') {
        if (res.action === 'split-clip' && info.onClip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const cutBeat = snapBeatVal(info.beat != null ? info.beat : (typeof HX.pos === 'function' ? HX.pos() : 0), e);
          if (info.track && info.clip) splitClipAtBeat(info.track, info.clip, cutBeat);
          else splitSelectedClipAtPlayhead();
          lastAction = 'logic:pointer-scissors';
          return;
        }
        if (res.action === 'delete-clip' && info.onClip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const target = (info.track && info.clip) ? info : getSelectedClipInfo();
          if (target && target.track && target.clip) deleteSpecificClip(target.track, target.clip);
          lastAction = 'logic:pointer-eraser';
          return;
        }
        if (res.action === 'marquee-select') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startTimeSelDrag(e, info);
          lastAction = 'logic:pointer-marquee';
          return;
        }
        if (res.action === 'mute-clip' && info.onClip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const target = (info.track && info.clip) ? info : getSelectedClipInfo();
          if (target && target.track && target.clip) toggleMuteSpecificClip(target.track, target.clip);
          lastAction = 'logic:pointer-mute';
          return;
        }
        if (res.action === 'fade' && info.onClip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          if (info.track && info.clip) startFadeDrag(e, info);
          else applyClipFade('in');
          lastAction = 'logic:pointer-fade';
          return;
        }
        if (res.action === 'zoom') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const factor = e.altKey ? (1 / zoomStep()) : zoomStep();
          if (typeof HX.zoomBy === 'function') HX.zoomBy(factor, info.x);
          lastAction = e.altKey ? 'logic:pointer-zoom-out' : 'logic:pointer-zoom-in';
          return;
        }
        if (res.action === 'draw' && !info.onClip && info.track) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const startBeat = snapBeatVal(info.beat != null ? info.beat : 0, e);
          createClipOnTrack(info.track, startBeat, 4);
          lastAction = 'logic:pointer-pencil-create';
          return;
        }
        if (res.action === 'glue-clips' && info.onClip && info.track && info.clip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          if (typeof HX.select === 'function') HX.select(info.track.id, info.clip.id);
          consolidateSelectedClip();
          lastAction = 'logic:pointer-glue';
          return;
        }
        if (res.action === 'solo-clip' && info.track && !info.track.isMaster) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const nextSolo = !info.track.solo;
          if (typeof HX.edit === 'function') HX.edit({ trackId: info.track.id, param: 'solo' }, nextSolo, (nextSolo ? 'Solo ' : 'Unsolo ') + info.track.name);
          else info.track.solo = nextSolo;
          lastAction = 'logic:pointer-solo';
          return;
        }
        if (res.action === 'rename-clip' && info.onClip && info.clip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          if (typeof HX.renameClip === 'function') HX.renameClip(info.clip.id);
          lastAction = 'logic:pointer-text-rename';
          return;
        }
        return;
      }

      /* ── PT-style pointer tools (Selector, Grabber, Trim, Smart Tool, Zoomer, Pencil) ── */
      if (emu === 'pt') {
        const effAction = (st.ptTool === 'smart')
          ? (info.onClip ? resolvePtSmartToolZone(info.relX, info.relY, info.width, info.height) : 'selector')
          : res.action;
        if (effAction === 'zoomer') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const factor = e.altKey ? (1 / zoomStep()) : zoomStep();
          if (typeof HX.zoomBy === 'function') HX.zoomBy(factor, info.x);
          lastAction = e.altKey ? 'pt:pointer-zoom-out' : 'pt:pointer-zoom-in';
          return;
        }
        if (effAction === 'selector') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startTimeSelDrag(e, info);
          lastAction = 'pt:pointer-selector';
          return;
        }
        if (effAction === 'grabber' && info.onClip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startPtGrabberDrag(e, info, st.ptMode || 'grid');
          lastAction = 'pt:pointer-grabber';
          return;
        }
        if (effAction === 'trim' && info.onClip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startTrimDrag(e, info);
          lastAction = 'pt:pointer-trim';
          return;
        }
        if (effAction === 'fade' && info.onClip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startFadeDrag(e, info);
          lastAction = 'pt:pointer-fade';
          return;
        }
        if (effAction === 'pencil' && !info.onClip && info.track) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const startBeat = snapBeatVal(info.beat != null ? info.beat : 0, e);
          createClipOnTrack(info.track, startBeat, 4);
          lastAction = 'pt:pointer-pencil';
          return;
        }
        if (effAction === 'scrubber') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const scrubAt = (clientX) => {
            const b = Math.max(0, clientXToBeat(clientX, info));
            seekToBeat(b);
          };
          scrubAt(e.clientX || 0);
          startPointerDrag(
            (mv) => scrubAt(mv.clientX || 0),
            (up) => scrubAt(up.clientX || 0)
          );
          lastAction = 'pt:pointer-scrubber';
          return;
        }
        return;
      }

      /* ── GB-style pointer behaviors ── */
      if (emu === 'gb' && info.onClip) {
        if (e.altKey || res.action === 'duplicate-clip') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startAltDuplicateDrag(e, info);
          lastAction = 'gb:pointer-alt-drag-duplicate';
          return;
        }
        if (res.action === 'loop-clip') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          toggleLoopSpecificClip(info.track, info.clip);
          lastAction = 'gb:pointer-loop-corner';
          return;
        }
        if (res.action === 'resize-clip') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startTrimDrag(e, info, 'end');
          lastAction = 'gb:pointer-resize-corner';
          return;
        }
      }

      /* ── FL-style Playlist pointer tools ── */
      if (emu === 'fl') {
        const tool = st.flTool || 'draw';
        if (tool === 'slice' && info.onClip && info.track && info.clip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const cutBeat = snapBeatVal(info.beat != null ? info.beat : 0, e);
          splitClipAtBeat(info.track, info.clip, cutBeat);
          lastAction = 'fl:pointer-slice';
          return;
        }
        if (tool === 'delete' && info.onClip && info.track && info.clip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          deleteSpecificClip(info.track, info.clip);
          lastAction = 'fl:pointer-delete';
          return;
        }
        if (tool === 'mute' && info.onClip && info.track && info.clip) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          toggleMuteSpecificClip(info.track, info.clip);
          lastAction = 'fl:pointer-mute';
          return;
        }
        if (tool === 'select') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          startTimeSelDrag(e, info);
          lastAction = 'fl:pointer-select';
          return;
        }
        if (tool === 'zoom') {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const factor = e.altKey ? (1 / zoomStep()) : zoomStep();
          if (typeof HX.zoomBy === 'function') HX.zoomBy(factor, info.x);
          lastAction = 'fl:pointer-zoom';
          return;
        }
        if ((tool === 'draw' || tool === 'paint') && !info.onClip && info.track) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          const startBeat = snapBeatVal(info.beat != null ? info.beat : 0, e);
          createClipOnTrack(info.track, startBeat, 4);
          lastAction = 'fl:pointer-draw';
          return;
        }
      }

      /* ── REAPER pointer behaviors (Item Locking + Auto-Crossfade/Ripple awareness) ── */
      if (emu === 'reaper' && info.onClip) {
        if (st.reaperLock) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          if (info.track && info.clip && typeof HX.select === 'function') HX.select(info.track.id, info.clip.id);
          toast('Items Locked (press L to unlock)');
          lastAction = 'reaper:pointer-locked';
          return;
        }
        if (st.reaperRipple && st.reaperRipple !== 'Off' && info.track && info.clip) {
          /* Select clip and allow Ripple mode indicator; delete/move follow Ripple state */
          lastAction = 'reaper:pointer-ripple-' + st.reaperRipple.toLowerCase();
        }
      }
    }, true);

    /* Double-click clip in Ableton Live opens Clip Detail View (#devices in Clip tab) */
    viewArrange.addEventListener('dblclick', (e) => {
      if (!isEmulatorActive() || isNoEngineScreen() || isModalOpen()) return;
      if (activeEmulatorId() !== 'ableton') return;
      const info = getClipRelativeCoords(e);
      if (info.onClip) {
        openClipDetailView(info.track, info.clip);
        lastAction = 'ableton:dblclick-clip-detail';
      }
    });
  }

  /* ── Emulator shortcut catalog for help / reference UI ── */
  const EMULATOR_SHORTCUTS = {
    ableton: [
      { group: 'Editing', label: 'Toggle Draw Mode', keys: 'B' },
      { group: 'Automation', label: 'Toggle Automation Mode', keys: 'A' },
      { group: 'Editing', label: 'Deactivate / Mute Clip or Track', keys: '0' },
      { group: 'Editing', label: 'Computer MIDI Keyboard', keys: 'M' },
      { group: 'Tracks', label: 'Arm Selected Track', keys: 'C' },
      { group: 'Tracks', label: 'Fold / Unfold Track (All Tracks)', keys: 'U / ⌥U' },
      { group: 'Editing', label: 'Show / Hide Fades', keys: 'F' },
      { group: 'Views', label: 'Toggle Detail View / Clip-Device', keys: '⌥⌘L / ⇧Tab' },
      { group: 'Transport', label: 'Back to Arrangement', keys: 'F10' },
      { group: 'Views', label: 'Zoom In / Back Out', keys: 'Z / X' },
      { group: 'Views', label: 'Horizontal Zoom In / Out', keys: '+ / −' },
      { group: 'Views', label: 'Optimize Height / Fit Width', keys: 'H / W' },
      { group: 'Grid', label: 'Narrow / Widen / Triplet / Snap Grid', keys: '⌘1 ⌘2 ⌘3 ⌘4' },
      { group: 'Transport', label: 'Loop Selection / Continue Playback', keys: '⌘L / ⇧Space' },
      { group: 'Editing', label: 'Split / Duplicate / Consolidate', keys: '⌘E / ⌘D / ⌘J' },
    ],
    pt: [
      { group: 'Edit Modes', label: 'Shuffle / Slip / Spot / Grid', keys: 'F1 F2 F3 F4' },
      { group: 'Edit Tools', label: 'Zoomer / Trim / Selector / Grabber / Scrubber / Pencil', keys: 'F5–F10' },
      { group: 'Edit Tools', label: 'Smart Tool / Cycle Tools', keys: 'F6+F7 / Esc' },
      { group: 'Numpad Transport', label: 'Play / Rewind / FFwd / Record / Loop / Click', keys: 'Num 0 1 2 3 4 7' },
      { group: 'Numpad Transport', label: 'Add Marker (Memory Location)', keys: 'Num ↩' },
      { group: 'Navigation', label: 'Next / Prev Clip Boundary · Return to Zero', keys: 'Tab / ⌥Tab · ↩' },
      { group: 'Commands Focus (a..z)', label: 'Zoom Out / In / Toggle', keys: 'R / T / E' },
      { group: 'Commands Focus (a..z)', label: 'Prev / Next Clip · Nudge Left / Right', keys: 'L / \' · , / .' },
      { group: 'Commands Focus (a..z)', label: 'Trim Start / Trim End to Playhead', keys: 'A / S' },
      { group: 'Commands Focus (a..z)', label: 'Separate Clip at Playhead', keys: 'B' },
      { group: 'Commands Focus (a..z)', label: 'Fade In / Fade Out / Crossfade', keys: 'D / G / F' },
      { group: 'Commands Focus (a..z)', label: 'Undo / Cut / Copy / Paste', keys: 'Z / X / C / V' },
      { group: 'Commands Focus (a..z)', label: 'Insertion Follows Playback · Prev / Next Track', keys: 'N · P / ;' },
      { group: 'Editing', label: 'Create Fade / Duplicate / Mute Clip / Group Clips', keys: '⌘F / ⌘D / ⌘M / ⌥⌘G' },
      { group: 'Views', label: 'Toggle Edit ↔ Mix Window · Zoom Out / In', keys: '⌘= · ⌘[ / ⌘]' },
      { group: 'Tracks', label: 'New Audio / MIDI Track · Arm / Input Monitor', keys: '⇧⌘N / ⇧⌥⌘N · ⇧R / ⇧I' },
      { group: 'Transport', label: 'Record', keys: 'F12' },
    ],
    logic: [
      { group: 'Transport', label: 'Record / Cycle / Metronome / Play from Selection', keys: 'R / C / K / ⇧Space' },
      { group: 'Transport', label: 'Return to Bar 1 / Rewind / Forward / Go to Position', keys: '↩ / , / . / /' },
      { group: 'Views', label: 'Mixer / Editor / Piano Roll / Smart Controls', keys: 'X / E / P / B' },
      { group: 'Views', label: 'Library / Inspector / Loops / All Files', keys: 'Y / I / O / F' },
      { group: 'Views', label: 'Zoom to Fit / Horizontal Zoom Out / In', keys: 'Z / ⌘← / ⌘→' },
      { group: 'Automation', label: 'Toggle Automation', keys: 'A' },
      { group: 'Tools', label: 'Floating Tool Menu (T/P/E/I/R/M/A/Z/G/S/X)', keys: 'T' },
      { group: 'Editing', label: 'Split / Repeat / Join / Cycle by Selection', keys: '⌘T / ⌘R / ⌘J / ⌘U' },
      { group: 'Editing', label: 'Mute Region / Rename Region / Musical Typing', keys: '⌃M / ⇧N / ⌘K' },
      { group: 'Tracks', label: 'New Track / Duplicate Track', keys: '⌥⌘N / ⌘D' },
    ],
    gb: [
      { group: 'Transport', label: 'Play / Stop', keys: 'Space' },
      { group: 'Transport', label: 'Record / Cycle / Metronome / Count-In', keys: 'R / C / K / ⇧K' },
      { group: 'Transport', label: 'Return to Bar 1 / Rewind / Forward', keys: '↩ / , / .' },
      { group: 'Views', label: 'Library / Smart Controls / Editors / Piano Roll', keys: 'Y / B / E / P' },
      { group: 'Views', label: 'Loop Browser / Media Browser / Quick Help', keys: 'O / F / I' },
      { group: 'Automation', label: 'Toggle Automation', keys: 'A' },
      { group: 'Editing', label: 'Split / Repeat / Join / Loop Region', keys: '⌘T / ⌘R / ⌘J / L' },
      { group: 'Editing', label: 'Mute Region / Cycle by Selection / Musical Typing', keys: '⌃M / ⌘U / ⌘K' },
      { group: 'Tracks', label: 'New Track / Duplicate Track / Delete Track', keys: '⌥⌘N / ⌘D / ⌘⌫' },
      { group: 'Views', label: 'Horizontal Zoom Out / In', keys: '⌘← / ⌘→' },
    ],
    fl: [
      { group: 'Transport', label: 'Play / Pause · Record · Pattern/Song Mode', keys: 'Space · R · L' },
      { group: 'Transport', label: 'Toggle Metronome', keys: '⌘M' },
      { group: 'Windows', label: 'Playlist / Channel Rack / Piano Roll / Mixer', keys: 'F5 / F6 / F7 / F9' },
      { group: 'Windows', label: 'Toggle Browser', keys: '⌥F8' },
      { group: 'Playlist Tools', label: 'Draw / Paint / Delete / Mute / Slice / Select / Zoom', keys: 'P / B / D / T / C / E / Z' },
    ],
    reaper: [
      { group: 'Transport', label: 'Play / Stop · Record · Repeat · Go to Start', keys: 'Space · ⌘R · R · Home' },
      { group: 'Editing', label: 'Split Item at Cursor · Auto-Crossfade · Snap', keys: 'S · ⌥X · ⌥S' },
      { group: 'Editing', label: 'Cycle Ripple Editing (Off / Track / All)', keys: '⌥P' },
      { group: 'Views', label: 'Toggle Mixer · Media Explorer', keys: '⌘M · ⌘⌥X' },
    ],
  };

  function getShortcutsForEmulator(emuId) {
    const id = emuId || activeEmulatorId();
    return EMULATOR_SHORTCUTS[id] ? EMULATOR_SHORTCUTS[id].slice() : [];
  }

  /* ── Event subscriptions & listener registration ── */
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('keydown', handleKey, true);
    document.addEventListener('keyup', (e) => {
      if (!isEmulatorActive() || isNoEngineScreen() || isModalOpen()) return;
      if (activeEmulatorId() === 'logic' && (e.key === 'Meta' || e.key === 'Control')) {
        syncCursor('logic', getToolState(), null, false);
      }
    }, true);
    document.addEventListener('click', (e) => {
      const t = e && e.target;
      if (!t || typeof t.closest !== 'function') return;
      if (isLogicToolMenuOpen() && !t.closest('#logicToolPopover') && !t.closest('#btnLogicToolMenu')) {
        closeLogicToolMenu();
      }
      if (isGbQuickHelpOpen() && !t.closest('#gbQuickHelpPop') && !t.closest('#btnGbQuickHelp')) {
        closeGbQuickHelp();
      }
    });
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('resize', () => {
        if (isLogicToolMenuOpen()) closeLogicToolMenu();
        if (isGbQuickHelpOpen()) closeGbQuickHelp();
      });
    }
    bindArrangePointers();
  }

  if (typeof HX.on === 'function') {
    HX.on('emulator:tool', (st) => {
      if (st && typeof st === 'object') Object.assign(fallbackToolState, st);
      const cur = getToolState();
      syncCursor(activeEmulatorId(), cur);
      syncToolButtons(activeEmulatorId(), cur);
    });
    const onEmuChange = (emuId) => {
      const next = emuId || activeEmulatorId();
      closeLogicToolMenu();
      closeGbQuickHelp();
      const appEl = qs('#app');
      if (appEl && appEl.classList) {
        if (next !== 'logic') appEl.classList.remove('logic-inspector-open');
        if (next !== 'gb') appEl.classList.remove('gb-quick-help-open');
      }
      const cur = getToolState();
      syncCursor(next, cur);
      syncToolButtons(next, cur);
    };
    HX.on('emulator', onEmuChange);
    HX.on('emulator:change', onEmuChange);
    HX.on('mode', () => {
      if (isNoEngineScreen()) {
        closeLogicToolMenu();
        closeGbQuickHelp();
      }
    });
  }

  HX.emulatorBehaviors = {
    handleKey,
    resolvePtSmartToolZone,
    resolveClickBehavior,
    openLogicToolMenu,
    closeLogicToolMenu,
    isLogicToolMenuOpen,
    openGbQuickHelp,
    closeGbQuickHelp,
    toggleGbQuickHelp,
    isGbQuickHelpOpen,
    getShortcutsForEmulator,
    syncCursor,
    syncToolButtons,
    getLastAction: () => lastAction,
  };
})();
