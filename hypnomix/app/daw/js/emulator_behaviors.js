/* HypnoMix Studio · DAW Emulator Behaviors, Hotkeys & Pointer Tools (GB-style, Ableton Live, PT-style, Logic-style). */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});

  const DEFAULT_TOOL_STATE = {
    abletonDraw: false,
    abletonAuto: false,
    ptMode: 'grid',
    ptTool: 'smart',
    ptKeyboardFocus: true,
    ptInsertionFollowsPlayback: false,
    logicMainTool: 'pointer',
    logicCmdTool: 'marquee',
    gbSmartControlsTab: 'track',
    gbQuickHelp: false,
  };

  const PT_TOOL_CYCLE = ['zoomer', 'trim', 'selector', 'grabber', 'scrubber', 'pencil', 'smart'];

  const LOGIC_TOOLS = [
    { id: 'pointer',  label: 'Pointer Tool',  key: 'T', cursor: 'default' },
    { id: 'pencil',   label: 'Pencil Tool',   key: 'P', cursor: 'crosshair' },
    { id: 'eraser',   label: 'Eraser Tool',   key: 'E', cursor: 'not-allowed' },
    { id: 'scissors', label: 'Scissors Tool', key: 'I', cursor: 'col-resize' },
    { id: 'marquee',  label: 'Marquee Tool',  key: 'M', cursor: 'crosshair' },
    { id: 'fade',     label: 'Fade Tool',     key: 'A', cursor: 'ew-resize' },
    { id: 'zoom',     label: 'Zoom Tool',     key: 'Z', cursor: 'zoom-in' },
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
        fade: 'fade',
        zoom: 'zoom',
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
      if (c.onClip && c.altKey) {
        return { emulator: 'gb', tool: 'duplicate', action: 'duplicate-clip', cursor: 'copy' };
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
      const on = btn.dataset && btn.dataset.ptTool === st.ptTool;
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

    if (!mod && !alt && shift && key === 'Tab') {
      if (typeof HX.toggleClipDeviceView === 'function') HX.toggleClipDeviceView();
      else if (!clickEl('#devices .tab:not(.on)')) {
        if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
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
      if (low === 'j') {
        consolidateSelectedClip();
        return 'ableton:consolidate';
      }
    }

    if (!mod && !alt && !shift) {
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
    const low = key.toLowerCase();
    const state = getToolState();

    /* ⌘= toggles Edit (arrange) ↔ Mix (mixer) */
    if (mod && !alt && !shift && (key === '=' || key === '+' || e.code === 'Equal')) {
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
    if (mod && shift && alt && (low === 'n' || e.code === 'KeyN')) {
      if (typeof HX.addTrack === 'function') HX.addTrack('midi');
      return 'pt:add-midi-track';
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
        lastPtF6At = now;
        const tool = (now - lastPtF7At <= 220) ? 'smart' : 'trim';
        setToolState({ ptTool: tool });
        toast(tool === 'smart' ? 'Tool: Smart Tool' : 'Tool: Trim');
        return 'pt:tool-' + tool;
      }
      if (key === 'F7') {
        const now = Date.now();
        lastPtF7At = now;
        const tool = (now - lastPtF6At <= 220) ? 'smart' : 'selector';
        setToolState({ ptTool: tool });
        toast(tool === 'smart' ? 'Tool: Smart Tool' : 'Tool: Selector');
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

    /* Modifier shortcuts (⌘T, ⌘R, ⌘J, ⌘U, ⌘←, ⌘→) */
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
      if (low === 'e') {
        if (typeof HX.togglePianoRoll === 'function') HX.togglePianoRoll();
        else if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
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
        if (typeof HX.toggleInspector === 'function') HX.toggleInspector();
        else {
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

    /* Modifier shortcuts (⌘T, ⌘R, ⌘J, ⌘U, ⌘←, ⌘→) */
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
      if (low === 'e') {
        if (typeof HX.togglePianoRoll === 'function') HX.togglePianoRoll();
        else if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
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

    if (action) {
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
      lastAction = action;
      return true;
    }
    return false;
  }

  /* ── Timeline & clip pointer listeners on #viewArrange ── */
  function getClipRelativeCoords(e) {
    const target = e && e.target;
    const clipEl = target && typeof target.closest === 'function' ? target.closest('.clip, [data-clip-id]') : null;
    if (!clipEl || typeof clipEl.getBoundingClientRect !== 'function') {
      return { onClip: false, clipEl: null, relX: 0.5, relY: 0.5, width: 0, height: 0 };
    }
    const r = clipEl.getBoundingClientRect();
    const w = r.width || 1;
    const h = r.height || 1;
    return {
      onClip: true,
      clipEl,
      relX: (e.clientX || 0) - r.left,
      relY: (e.clientY || 0) - r.top,
      width: w,
      height: h,
    };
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
        const zone = info.onClip ? resolvePtSmartToolZone(info.relX, info.relY, info.width, info.height) : null;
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

    viewArrange.addEventListener('pointerdown', (e) => {
      if (!isEmulatorActive() || isNoEngineScreen() || isModalOpen()) return;
      if (isLogicToolMenuOpen()) closeLogicToolMenu();
      if (isGbQuickHelpOpen()) closeGbQuickHelp();
      const emu = activeEmulatorId();
      const info = getClipRelativeCoords(e);
      const res = resolveClickBehavior(emu, Object.assign({}, info, {
        metaKey: !!e.metaKey,
        ctrlKey: !!e.ctrlKey,
        altKey: !!e.altKey,
        shiftKey: !!e.shiftKey,
      }));
      if (emu === 'logic' && info.onClip) {
        if (res.action === 'split-clip') {
          splitSelectedClipAtPlayhead();
        } else if (res.action === 'delete-clip') {
          const clipInfo = getSelectedClipInfo();
          if (clipInfo && clipInfo.clip && typeof HX.commit === 'function') {
            HX.commit('Delete ' + (clipInfo.clip.name || 'region'), [
              { trackId: clipInfo.track.id, param: 'regionRemove', key: clipInfo.clip.id, before: { clip: Object.assign({}, clipInfo.clip) }, after: null },
            ]);
          }
        }
      } else if ((emu === 'ableton' || emu === 'gb') && info.onClip && res.action === 'duplicate-clip') {
        duplicateSelectedClip();
      }
    });
  }

  /* ── Emulator shortcut catalog for help / reference UI ── */
  const EMULATOR_SHORTCUTS = {
    ableton: [
      { group: 'Editing', label: 'Toggle Draw Mode', keys: 'B' },
      { group: 'Automation', label: 'Toggle Automation Mode', keys: 'A' },
      { group: 'Editing', label: 'Deactivate / Mute Clip or Track', keys: '0' },
      { group: 'Views', label: 'Toggle Clip / Device View', keys: '⇧Tab' },
      { group: 'Views', label: 'Zoom In / Back Out', keys: 'Z / X' },
      { group: 'Views', label: 'Horizontal Zoom In / Out', keys: '+ / −' },
      { group: 'Views', label: 'Optimize Height / Fit Width', keys: 'H / W' },
      { group: 'Grid', label: 'Narrow / Widen / Triplet / Snap Grid', keys: '⌘1 ⌘2 ⌘3 ⌘4' },
      { group: 'Transport', label: 'Loop Selection', keys: '⌘L' },
      { group: 'Editing', label: 'Consolidate Selection', keys: '⌘J' },
      { group: 'Transport', label: 'Continue Playback from Stop', keys: '⇧Space' },
    ],
    pt: [
      { group: 'Edit Modes', label: 'Shuffle / Slip / Spot / Grid', keys: 'F1 F2 F3 F4' },
      { group: 'Edit Tools', label: 'Zoomer / Trim / Selector / Grabber / Scrubber / Pencil', keys: 'F5–F10' },
      { group: 'Edit Tools', label: 'Smart Tool / Cycle Tools', keys: 'F6+F7 / Esc' },
      { group: 'Commands Focus (a..z)', label: 'Zoom Out / Zoom In', keys: 'R / T' },
      { group: 'Commands Focus (a..z)', label: 'Trim Start / Trim End to Playhead', keys: 'A / S' },
      { group: 'Commands Focus (a..z)', label: 'Separate Clip at Playhead', keys: 'B' },
      { group: 'Commands Focus (a..z)', label: 'Fade In / Fade Out / Crossfade', keys: 'D / G / F' },
      { group: 'Commands Focus (a..z)', label: 'Undo / Cut / Copy / Paste', keys: 'Z / X / C / V' },
      { group: 'Commands Focus (a..z)', label: 'Insertion Follows Playback', keys: 'N' },
      { group: 'Commands Focus (a..z)', label: 'Previous / Next Track', keys: 'P / ;' },
      { group: 'Views', label: 'Toggle Edit ↔ Mix Window', keys: '⌘=' },
      { group: 'Tracks', label: 'New Audio / MIDI Track', keys: '⇧⌘N / ⇧⌥⌘N' },
      { group: 'Transport', label: 'Record', keys: 'F12' },
    ],
    logic: [
      { group: 'Transport', label: 'Record / Cycle / Metronome', keys: 'R / C / K' },
      { group: 'Transport', label: 'Return to Bar 1 / Rewind / Forward', keys: '↩ / , / .' },
      { group: 'Views', label: 'Mixer / Editor / Smart Controls / Library / Inspector', keys: 'X / E / B / Y / I' },
      { group: 'Automation', label: 'Toggle Automation', keys: 'A' },
      { group: 'Tools', label: 'Floating Tool Menu (then T/P/E/I/M/A/Z)', keys: 'T' },
      { group: 'Editing', label: 'Split / Repeat / Join / Cycle by Selection', keys: '⌘T / ⌘R / ⌘J / ⌘U' },
      { group: 'Editing', label: 'Mute / Unmute Region', keys: '⌃M' },
      { group: 'Views', label: 'Horizontal Zoom Out / In', keys: '⌘← / ⌘→' },
    ],
    gb: [
      { group: 'Transport', label: 'Play / Stop', keys: 'Space' },
      { group: 'Transport', label: 'Record / Cycle / Metronome / Count-In', keys: 'R / C / K / ⇧K' },
      { group: 'Transport', label: 'Return to Bar 1 / Rewind / Forward', keys: '↩ / , / .' },
      { group: 'Views', label: 'Smart Controls / Library / Editor / Quick Help', keys: 'B / Y / E / I' },
      { group: 'Automation', label: 'Toggle Automation', keys: 'A' },
      { group: 'Editing', label: 'Split / Repeat / Join / Cycle by Selection', keys: '⌘T / ⌘R / ⌘J / ⌘U' },
      { group: 'Editing', label: 'Mute / Unmute Region', keys: '⌃M' },
      { group: 'Views', label: 'Horizontal Zoom Out / In', keys: '⌘← / ⌘→' },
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
