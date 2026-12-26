/* HypnoDAW · Unified Chat Floating & Docking Manager (HX.chatDock).
   Modes: 'left' | 'right' | 'bottom' | 'float'.
   - Drag header off any docked edge (>7 px) -> detaches to floating without timeline flicker.
   - Drag floating header to left, right, or bottom edge -> highlights drop zone before snapping in.
   - Double-click header switches between floating and last docked edge.
   - Dock menu & keyboard shortcuts provide every action without dragging.
   - Resizable in every mode; stays inside the viewport and reclamps when the window shrinks.
   - Remembered per view kind ('review' vs 'daw') and across restarts via HX.prefs / localStorage. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const MODES = ['left', 'right', 'bottom', 'float'];
  const EDGE_PX = 76;
  const BOTTOM_EDGE_PX = 92;
  const DEFAULT_SIDE_W = 310;
  const MIN_SIDE_W = 260;
  const MAX_SIDE_W = 540;

  let bound = null; /* { app, root, col, headEl, floatBtn, onModeChange, getBottomRow, setBottomDock, getFloatRect, setFloatRect, applyFloatRect, saveFloatRect } */
  let currentMode = 'bottom';
  let lastDockMode = 'bottom';
  let sideWidth = DEFAULT_SIDE_W;
  let dropZoneEl = null;
  let activeZone = '';
  let sideResizer = null;

  function prefGet(k, d) {
    if (HX.prefs && typeof HX.prefs.get === 'function') return HX.prefs.get(k, d);
    try {
      const v = localStorage.getItem('hx.pref.' + k);
      return v == null ? d : JSON.parse(v);
    } catch (_) {
      return d;
    }
  }

  function prefSet(k, v) {
    if (HX.prefs && typeof HX.prefs.set === 'function') return HX.prefs.set(k, v);
    try { localStorage.setItem('hx.pref.' + k, JSON.stringify(v)); } catch (_) {}
  }

  function viewKind(view) {
    const v = String(view || (HX.S && HX.S.ui && HX.S.ui.view) || (bound && bound.app && bound.app.dataset && bound.app.dataset.view) || 'arrange').toLowerCase();
    if (v === 'review') return 'review';
    if (v === 'mixer') return 'mixer';
    return 'daw';
  }

  function savedModesMap() {
    const m = prefGet('asDockByKind', null);
    return (m && typeof m === 'object') ? Object.assign({}, m) : {};
  }

  function clampSideW(w) {
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
    const maxAllowed = Math.max(MIN_SIDE_W, Math.min(MAX_SIDE_W, Math.floor(vw * 0.42)));
    const n = Number(w);
    return Math.round(Math.max(MIN_SIDE_W, Math.min(maxAllowed, Number.isFinite(n) ? n : DEFAULT_SIDE_W)));
  }

  function applySideW(w) {
    sideWidth = clampSideW(w);
    if (bound && bound.app && bound.app.style && typeof bound.app.style.setProperty === 'function') {
      bound.app.style.setProperty('--as-side-w', sideWidth + 'px');
    }
    return sideWidth;
  }

  function ensureDropZone() {
    if (dropZoneEl && dropZoneEl.isConnected) return dropZoneEl;
    if (typeof document === 'undefined' || !document.body) return null;
    dropZoneEl = document.createElement('div');
    dropZoneEl.id = 'hxDockDropZone';
    dropZoneEl.className = 'hx-dock-zone';
    dropZoneEl.setAttribute('aria-hidden', 'true');
    const lbl = document.createElement('span');
    lbl.className = 'hx-dock-zone-lbl';
    dropZoneEl.appendChild(lbl);
    document.body.appendChild(dropZoneEl);
    return dropZoneEl;
  }

  function showDropZone(zone) {
    activeZone = zone || '';
    const el = ensureDropZone();
    if (!el) return;
    el.className = 'hx-dock-zone' + (activeZone ? ' show zone-' + activeZone : '');
    const lbl = el.querySelector('.hx-dock-zone-lbl');
    if (lbl) {
      lbl.textContent = activeZone === 'left'
        ? 'Dock to left sidebar'
        : activeZone === 'right'
          ? 'Dock to right sidebar'
          : activeZone === 'bottom'
            ? 'Dock to bottom bar'
            : '';
    }
  }

  function hitEdgeZone(clientX, clientY) {
    const vw = (typeof window !== 'undefined' && window.innerWidth) || 1280;
    const vh = (typeof window !== 'undefined' && window.innerHeight) || 800;
    const x = Number(clientX) || 0;
    const y = Number(clientY) || 0;
    if (y < 28) return '';
    if (x <= EDGE_PX) return 'left';
    if (x >= vw - EDGE_PX) return 'right';
    if (y >= vh - BOTTOM_EDGE_PX) return 'bottom';
    return '';
  }

  function syncDockClasses(mode) {
    if (!bound || !bound.app) return;
    const app = bound.app;
    app.classList.toggle('as-left-dock', mode === 'left');
    app.classList.toggle('as-right-dock', mode === 'right');
    app.dataset.asDock = mode;
    if (bound.root) bound.root.dataset.dockMode = mode;
    if (sideResizer) {
      sideResizer.hidden = !(mode === 'left' || mode === 'right');
      sideResizer.classList.toggle('edge-right', mode === 'left');
      sideResizer.classList.toggle('edge-left', mode === 'right');
    }
    const dockBtn = bound.root && bound.root.querySelector ? bound.root.querySelector('#asDockBtn') : null;
    if (dockBtn) {
      const labelMap = { left: 'Left', right: 'Right', bottom: 'Bottom', float: 'Float' };
      dockBtn.setAttribute('aria-label', 'Chat position: ' + (labelMap[mode] || mode) + '. Click to move or float');
      dockBtn.title = 'Chat dock: ' + (labelMap[mode] || mode) + ' (click to move left, right, bottom, or float)';
    }
  }

  function ensureSideResizer() {
    if (!bound || !bound.root || sideResizer) return;
    const r = document.createElement('div');
    r.className = 'as-side-resize';
    r.setAttribute('role', 'separator');
    r.setAttribute('aria-orientation', 'vertical');
    r.setAttribute('aria-label', 'Resize chat sidebar width');
    r.title = 'Drag to resize chat sidebar · double-click: default width';
    r.hidden = true;
    r.ondblclick = () => {
      applySideW(DEFAULT_SIDE_W);
      prefSet('asSideW', sideWidth);
      if (HX.arrange) HX.arrange.dirty = true;
    };
    r.onpointerdown = (e) => {
      if (e.button !== 0 || (currentMode !== 'left' && currentMode !== 'right')) return;
      e.preventDefault();
      e.stopPropagation();
      r.classList.add('dragging');
      const startX = e.clientX;
      const startW = (bound.root.getBoundingClientRect && bound.root.getBoundingClientRect().width) || sideWidth;
      const isLeft = currentMode === 'left';
      if (document.body && document.body.style) {
        document.body.style.userSelect = 'none';
        document.body.style.cursor = 'col-resize';
      }
      const move = (ev) => {
        const dx = ev.clientX - startX;
        applySideW(isLeft ? startW + dx : startW - dx);
      };
      const up = () => {
        r.classList.remove('dragging');
        if (document.body && document.body.style) {
          document.body.style.userSelect = '';
          document.body.style.cursor = '';
        }
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        window.removeEventListener('pointercancel', up);
        prefSet('asSideW', sideWidth);
        if (HX.arrange) HX.arrange.dirty = true;
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
      window.addEventListener('pointercancel', up);
    };
    bound.root.appendChild(r);
    sideResizer = r;
  }

  function setMode(mode, opts) {
    const o = opts || {};
    const next = MODES.includes(mode) ? mode : 'bottom';
    if (!bound) {
      currentMode = next;
      if (next !== 'float') lastDockMode = next;
      return next;
    }
    const { app, root, col } = bound;
    const at = document.activeElement;
    const hadFocus = at && root.contains && root.contains(at) ? at : null;
    const prev = currentMode;
    currentMode = next;
    if (next !== 'float') lastDockMode = next;

    if (next === 'float') {
      app.classList.remove('as-left-dock', 'as-right-dock');
      if (bound.setFloating) bound.setFloating(true, { rect: o.rect, skipSave: true });
    } else if (next === 'bottom') {
      app.classList.remove('as-left-dock', 'as-right-dock');
      if (app.classList.contains('as-floating') && bound.setFloating) bound.setFloating(false, { skipSave: true });
      if (bound.setBottomDock) bound.setBottomDock(true, true);
    } else if (next === 'left') {
      app.classList.remove('as-right-dock');
      if (app.classList.contains('as-floating') && bound.setFloating) bound.setFloating(false, { skipSave: true });
      if (app.classList.contains('as-bottom-dock') && bound.setBottomDock) bound.setBottomDock(false, true);
      if (col && root.parentElement !== col) col.appendChild(root);
      app.classList.remove('dock-min', 'as-clip-hide', 'as-view-hide');
      applySideW(sideWidth);
    } else if (next === 'right') {
      app.classList.remove('as-left-dock');
      if (app.classList.contains('as-floating') && bound.setFloating) bound.setFloating(false, { skipSave: true });
      if (app.classList.contains('as-bottom-dock') && bound.setBottomDock) bound.setBottomDock(false, true);
      if (root.parentElement !== app) app.appendChild(root);
      app.classList.remove('dock-min', 'as-clip-hide', 'as-view-hide');
      applySideW(sideWidth);
    }

    /* moving the panel to another side takes it out of the page for a moment: whoever was typing keeps the cursor */
    if (hadFocus && document.activeElement !== hadFocus && hadFocus.isConnected) {
      try { hadFocus.focus({ preventScroll: true }); } catch (_) {}
    }
    syncDockClasses(next);
    if (!o.skipSave) {
      const map = savedModesMap();
      map[viewKind()] = next;
      prefSet('asDockByKind', map);
      prefSet('asFloating', next === 'float');
      prefSet('asBottomDock', next === 'bottom');
      prefSet('asLastDock', lastDockMode);
    }
    if (HX.syncPanelToggles) HX.syncPanelToggles();
    if (prev !== next && bound.onModeChange) bound.onModeChange(next, prev);
    if (HX.emit) HX.emit('chat-dock', { mode: next, prev });
    if (!o.deferLayout && HX.arrange) HX.arrange.dirty = true;
    return next;
  }

  function toggleFloat(force, opts) {
    const want = typeof force === 'boolean' ? force : (currentMode !== 'float');
    if (want) return setMode('float', opts);
    return setMode(lastDockMode || 'bottom', opts);
  }

  function cycle() {
    const order = ['bottom', 'right', 'left', 'float'];
    const i = order.indexOf(currentMode);
    return setMode(order[(i + 1) % order.length]);
  }

  function menuItems() {
    return [
      { header: 'Chat position' },
      { label: 'Dock Left sidebar', checked: currentMode === 'left', run: () => setMode('left') },
      { label: 'Dock Right sidebar', checked: currentMode === 'right', run: () => setMode('right') },
      { label: 'Dock Bottom bar', checked: currentMode === 'bottom', run: () => setMode('bottom') },
      { label: 'Float window', checked: currentMode === 'float', run: () => setMode('float') },
    ];
  }

  function openMenu(anchor) {
    if (!HX.openContextMenu) return;
    const r = anchor && anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: 200, bottom: 80 };
    HX.openContextMenu(r.left, r.bottom + 4, menuItems(), 'Chat position menu');
  }

  function onDragMove(clientX, clientY) {
    const zone = hitEdgeZone(clientX, clientY);
    if (zone !== activeZone) showDropZone(zone);
    return zone;
  }

  function onDragEnd(clientX, clientY) {
    const zone = activeZone || hitEdgeZone(clientX, clientY);
    showDropZone('');
    if (zone && (zone === 'left' || zone === 'right' || zone === 'bottom')) {
      setMode(zone);
      if (HX.toast) HX.toast('Chat docked ' + zone, 1400);
      return zone;
    }
    return '';
  }

  function restoreForView(view) {
    if (!bound) return;
    const map = savedModesMap();
    const kind = viewKind(view);
    const saved = map[kind];
    if (saved && MODES.includes(saved) && saved !== currentMode) {
      setMode(saved, { skipSave: true });
    }
  }

  function attach(cfg) {
    bound = cfg;
    const savedW = prefGet('asSideW', DEFAULT_SIDE_W);
    applySideW(savedW);
    const savedLast = prefGet('asLastDock', 'bottom');
    if (savedLast === 'left' || savedLast === 'right' || savedLast === 'bottom') lastDockMode = savedLast;
    ensureSideResizer();

    const map = savedModesMap();
    const kind = viewKind();
    let initial = map[kind];
    if (!initial || !MODES.includes(initial)) {
      if (prefGet('asFloating', false) === true) initial = 'float';
      else if (prefGet('asBottomDock', true) === false) initial = 'left';
      else initial = 'bottom';
    }
    currentMode = initial;
    if (initial !== 'float') lastDockMode = initial;
    syncDockClasses(initial);

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function' && !HX._chatDockResizeBound) {
      HX._chatDockResizeBound = true;
      window.addEventListener('resize', () => {
        if (currentMode === 'left' || currentMode === 'right') applySideW(sideWidth);
      });
      window.addEventListener('keydown', (e) => {
        if (!e.altKey || !e.shiftKey || e.metaKey || e.ctrlKey) return;
        const k = String(e.key || '');
        if (e.code === 'KeyF' || k.toLowerCase() === 'f') {
          e.preventDefault();
          toggleFloat();
        } else if (bound && bound.root && bound.root.contains && bound.root.contains(document.activeElement)) {
          if (k === 'ArrowLeft') { e.preventDefault(); setMode('left'); }
          else if (k === 'ArrowRight') { e.preventDefault(); setMode('right'); }
          else if (k === 'ArrowDown') { e.preventDefault(); setMode('bottom'); }
        }
      });
    }
    if (typeof HX.on === 'function' && !HX._chatDockViewBound) {
      HX._chatDockViewBound = true;
      HX.on('view', (v) => restoreForView(v));
    }
    return initial;
  }

  HX.chatDock = {
    attach,
    setMode,
    getMode: () => currentMode,
    getLastDockMode: () => lastDockMode,
    toggleFloat,
    cycle,
    menuItems,
    openMenu,
    onDragMove,
    onDragEnd,
    hitEdgeZone,
    showDropZone,
    restoreForView,
    applySideW,
    getSideW: () => sideWidth,
    viewKind,
    MODES,
  };
})();
