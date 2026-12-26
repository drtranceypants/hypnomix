/* HypnoDAW · Simple / Advanced Layout Mode & Complete Tools Menu
   - Fresh launch defaults to Simple Mode (data-layout-mode="simple", persisted in hx_layout_mode).
   - Simple Mode collapses Library Browser and Bottom Device Rack on boot / switch to 'simple'
     while keeping the Voice-Mode AI Assistant front-and-center, without fighting explicit
     user or AI requests to open any panel or view afterwards.
   - Advanced Mode restores full Studio controls, Library Browser, and Bottom Device Rack
     (respecting any panels the user manually minimized in HX.prefs).
   - Wires the top-bar Simple / Advanced toggle (#btnSimpleMode), the unified Layout ▾ menu
     (#emulatorPop [data-layout-mode]), and the complete Tools ▾ menu (#toolsPop). */
(function () {
  'use strict';

  const rootWin = typeof window !== 'undefined' ? window : globalThis;
  const HX = rootWin.HX || (rootWin.HX = {});

  const STORAGE_KEY = 'hx_layout_mode';
  const WORKSPACES_KEY = 'hx_custom_workspaces';
  const HDR_FIELDS_KEY = 'hx_hdr_fields';
  const DEFAULT_HDR_FIELDS = { number: true, pan: true, meter: true, auto: true };
  const EMULATOR_SHORT_LABELS = {
    default: 'Native',
    gb: 'GB-style',
    logic: 'Logic',
    pt: 'PT',
    ableton: 'Live 12',
    fl: 'FL',
    reaper: 'REAPER',
  };

  let initialized = false;

  function readStorage(key) {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        return localStorage.getItem(key);
      }
    } catch (_) {}
    return null;
  }

  function writeStorage(key, val) {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        localStorage.setItem(key, String(val));
      }
    } catch (_) {}
  }

  function getDocEl() {
    return typeof document !== 'undefined' && document && document.documentElement
      ? document.documentElement
      : null;
  }

  function query(sel) {
    if (typeof document === 'undefined' || !document || typeof document.querySelector !== 'function') {
      return null;
    }
    try { return document.querySelector(sel); } catch (_) { return null; }
  }

  function queryAll(sel, root) {
    const scope = root || (typeof document !== 'undefined' ? document : null);
    if (!scope || typeof scope.querySelectorAll !== 'function') return [];
    try { return Array.prototype.slice.call(scope.querySelectorAll(sel)); } catch (_) { return []; }
  }

  function normalize(mode) {
    return mode === 'advanced' ? 'advanced' : 'simple';
  }

  function get() {
    const docEl = getDocEl();
    if (docEl && docEl.dataset && (docEl.dataset.layoutMode === 'simple' || docEl.dataset.layoutMode === 'advanced')) {
      return docEl.dataset.layoutMode;
    }
    const saved = readStorage(STORAGE_KEY);
    if (saved === 'simple' || saved === 'advanced') return saved;
    return 'simple';
  }

  function isSimple() {
    return get() === 'simple';
  }

  function getCurrentView() {
    const app = query('#app');
    if (HX.S && HX.S.ui && HX.S.ui.view) return HX.S.ui.view;
    if (app && app.dataset && app.dataset.view) return app.dataset.view;
    return 'arrange';
  }

  function applyPanelsForMode(mode) {
    const app = query('#app');
    if (!app || !app.classList) return;
    const curView = getCurrentView();
    const isFullScreenView = curView === 'modular' || curView === 'controller';

    if (mode === 'simple') {
      app.classList.add('browser-min', 'bottom-min');
      if (!isFullScreenView) {
        app.classList.remove('dock-min');
      }
      if (HX.browserPopout && typeof HX.browserPopout.close === 'function') {
        HX.browserPopout.close();
      }
    } else {
      /* With a DAW layout preset on, Advanced Mode opens that preset's panels, the same ones a reload with the
         preset saved opens (HX.emulator.workspaceFor); HypnoDAW Native keeps the panels the user left. */
      const emu = HX.emulator && typeof HX.emulator.get === 'function' ? HX.emulator.get() : 'default';
      const emuWs = emu !== 'default' && typeof HX.emulator.workspaceFor === 'function'
        ? HX.emulator.workspaceFor(emu, 'advanced')
        : null;
      const prefBrowserMin = emuWs ? !emuWs.browserOpen : !!(HX.prefs && typeof HX.prefs.get === 'function' && HX.prefs.get('browserMin', false) === true);
      const prefBottomMin = emuWs ? !emuWs.bottomOpen : !!(HX.prefs && typeof HX.prefs.get === 'function' && HX.prefs.get('bottomMin', false) === true);
      const prefDockMin = emuWs ? !emuWs.dockOpen : !!(HX.prefs && typeof HX.prefs.get === 'function' && HX.prefs.get('dockMin', false) === true);
      if (!isFullScreenView) {
        app.classList.toggle('browser-min', prefBrowserMin);
        if (curView !== 'review' && curView !== 'looper' && curView !== 'dj' && curView !== 'record') {
          app.classList.toggle('bottom-min', prefBottomMin);
        }
        app.classList.toggle('dock-min', prefDockMin);
      }
    }
    if (typeof HX.flushDevicesIfVisible === 'function') {
      HX.flushDevicesIfVisible();
    }

    if (typeof HX.syncPanelToggles === 'function') HX.syncPanelToggles();
    if (typeof HX._syncAssistantCompact === 'function') HX._syncAssistantCompact();
    if (HX.arrange) HX.arrange.dirty = true;
    if (typeof HX.clampBottomHeight === 'function') HX.clampBottomHeight();
    if (typeof HX.reflowToolbars === 'function') HX.reflowToolbars();
    if (typeof HX.autoFitActiveView === 'function') HX.autoFitActiveView();
  }

  function closeOtherTopMenus(exceptPop) {
    queryAll('.top-pop').forEach((p) => {
      if (p === exceptPop || p.hidden) return;
      p.hidden = true;
      const wrap = p.closest ? p.closest('.top-menu') : null;
      const btn = wrap && typeof wrap.querySelector === 'function' ? wrap.querySelector('.top-menu-btn') : null;
      if (btn) btn.setAttribute('aria-expanded', 'false');
    });
  }

  function positionMenu(pop, anchor) {
    if (!pop || !anchor || typeof anchor.getBoundingClientRect !== 'function') return;
    if (typeof rootWin.innerWidth !== 'number') return;
    const r = anchor.getBoundingClientRect();
    const vw = rootWin.innerWidth || 1280;
    const vh = rootWin.innerHeight || 800;
    pop.style.position = 'fixed';
    pop.style.right = 'auto';
    pop.style.bottom = 'auto';
    const pr = typeof pop.getBoundingClientRect === 'function' ? pop.getBoundingClientRect() : { width: 268, height: 320 };
    const pw = pr.width || 268;
    const ph = pr.height || 320;
    let left = Math.round(r.left);
    if (left + pw > vw - 12) left = Math.max(12, Math.round(r.right - pw));
    if (left < 12) left = 12;
    let top = Math.round(r.bottom + 4);
    if (top + ph > vh - 12) {
      top = Math.max(12, Math.round(r.top - ph - 4));
    }
    pop.style.left = left + 'px';
    pop.style.top = top + 'px';
  }

  function closeLayoutMenu(refocus) {
    if (HX.emulator && typeof HX.emulator.closeMenu === 'function') {
      HX.emulator.closeMenu(refocus);
      return;
    }
    const pop = query('#emulatorPop');
    const btn = query('#btnEmulatorMenu');
    if (pop) {
      pop.hidden = true;
      pop.style.position = '';
      pop.style.left = '';
      pop.style.top = '';
      pop.style.right = '';
      pop.style.bottom = '';
    }
    if (btn) {
      btn.setAttribute('aria-expanded', 'false');
      if (refocus && typeof btn.focus === 'function') btn.focus();
    }
  }

  function openMenu(anchor) {
    const pop = query('#emulatorPop');
    const btn = query('#btnEmulatorMenu');
    if (!pop) return;
    closeToolsMenu(false);
    if (HX.emulator && typeof HX.emulator.openMenu === 'function') {
      HX.emulator.openMenu(anchor || btn);
      sync();
      return;
    }
    closeOtherTopMenus(pop);
    sync();
    pop.hidden = false;
    if (btn) btn.setAttribute('aria-expanded', 'true');
    positionMenu(pop, anchor || btn);
  }

  function closeToolsMenu(refocus) {
    const pop = query('#toolsPop');
    const btn = query('#btnToolsMenu');
    if (pop) {
      pop.hidden = true;
      pop.style.position = '';
      pop.style.left = '';
      pop.style.top = '';
      pop.style.right = '';
      pop.style.bottom = '';
    }
    if (btn) {
      btn.setAttribute('aria-expanded', 'false');
      if (refocus && typeof btn.focus === 'function') btn.focus();
    }
  }

  function syncToolsMenuState() {
    const pop = query('#toolsPop');
    if (!pop) return;
    const curView = getCurrentView();
    const voiceOn = !!(rootWin.HXVoice && typeof rootWin.HXVoice.isListening === 'function' && rootWin.HXVoice.isListening());
    queryAll('[data-tool-action]', pop).forEach((item) => {
      const act = item.dataset ? item.dataset.toolAction : '';
      let active = false;
      if (act === 'review' || act === 'modular' || act === 'looper' || act === 'dj' || act === 'controller') {
        active = curView === act;
      } else if (act === 'voice-mode') {
        active = voiceOn;
      }
      item.classList.toggle('checked', active);
      item.classList.toggle('on', active);
    });
  }

  function openToolsMenu(anchor) {
    const pop = query('#toolsPop');
    const btn = query('#btnToolsMenu');
    if (!pop) return;
    closeOtherTopMenus(pop);
    syncToolsMenuState();
    pop.hidden = false;
    if (btn) btn.setAttribute('aria-expanded', 'true');
    positionMenu(pop, anchor || btn);
  }

  function sync() {
    const mode = get();
    const simple = mode === 'simple';
    const docEl = getDocEl();

    if (docEl && docEl.dataset && docEl.dataset.layoutMode !== mode) {
      docEl.dataset.layoutMode = mode;
    }
    if (HX.S && HX.S.ui) {
      HX.S.ui.layoutMode = mode;
    }

    const toggleBtn = query('#btnSimpleMode');
    if (toggleBtn) {
      toggleBtn.classList.toggle('on', simple);
      toggleBtn.setAttribute('aria-pressed', String(simple));
      toggleBtn.setAttribute(
        'aria-label',
        simple ? 'Simple Mode active — switch to Advanced Mode' : 'Advanced Mode active — switch to Simple Mode'
      );
      if (toggleBtn.dataset) {
        toggleBtn.dataset.layoutMode = mode;
        toggleBtn.dataset.info = simple
          ? 'Simple Mode active — click for Advanced Mode (Library, Devices & full pro toolbar) · ⌥⇧S'
          : 'Advanced Mode active — click for Simple Mode (calm workspace + Voice AI) · ⌥⇧S';
      }
      const lbl = query('#simpleModeLabel');
      if (lbl) lbl.textContent = simple ? 'Simple' : 'Advanced';
      else toggleBtn.textContent = simple ? 'Simple' : 'Advanced';
    }

    const pop = query('#emulatorPop');
    if (pop) {
      queryAll('[data-layout-mode]', pop).forEach((item) => {
        const on = item.dataset && item.dataset.layoutMode === mode;
        item.classList.toggle('on', on);
        item.setAttribute('aria-checked', String(on));
      });
    }

    const emuBtn = query('#btnEmulatorMenu');
    if (emuBtn) {
      const emu = (HX.emulator && typeof HX.emulator.get === 'function')
        ? HX.emulator.get()
        : ((docEl && docEl.dataset && docEl.dataset.emulator) || 'default');
      if (emu === 'default') {
        emuBtn.textContent = 'Layout ▾';
      } else {
        const def = HX.emulator && typeof HX.emulator.getDef === 'function' ? HX.emulator.getDef(emu) : null;
        const shortName = (def && def.shortName) || EMULATOR_SHORT_LABELS[emu] || emu;
        emuBtn.textContent = 'Layout: ' + shortName + ' ▾';
      }
      emuBtn.classList.toggle('on', emu !== 'default');
      if (emuBtn.dataset) emuBtn.dataset.emulator = emu;
    }
  }

  function set(mode, opts) {
    const o = opts || {};
    const prev = get();
    const next = normalize(mode);
    const docEl = getDocEl();

    if (docEl && docEl.dataset) {
      docEl.dataset.layoutMode = next;
    }
    if (HX.S && HX.S.ui) {
      HX.S.ui.layoutMode = next;
    }
    if (o.persist !== false) {
      writeStorage(STORAGE_KEY, next);
    }

    if (o.applyPanels !== false && (o.forcePanels || prev !== next)) {
      applyPanelsForMode(next);
    }

    sync();

    if (typeof HX.emit === 'function') {
      HX.emit('layoutMode', next);
    }

    if (o.silent !== true && prev !== next && typeof HX.toast === 'function') {
      HX.toast(
        next === 'simple'
          ? 'HypnoMix Simple Mode — clean studio + Voice AI'
          : 'HypnoMix Advanced Mode — full studio controls',
        2400
      );
    }

    return next;
  }

  function toggle(opts) {
    return set(isSimple() ? 'advanced' : 'simple', opts);
  }

  function findTargetAudioClip() {
    const ui = HX.S && HX.S.ui;
    if (ui && ui.clipId && typeof HX.findClip === 'function') {
      const sel = HX.findClip(ui.clipId);
      if (sel && sel.clip && sel.clip.kind === 'audio') return sel;
    }
    const tracks = (HX.S && HX.S.session && Array.isArray(HX.S.session.tracks)) ? HX.S.session.tracks : [];
    if (ui && ui.trackId) {
      const tr = tracks.find((t) => t && t.id === ui.trackId);
      if (tr && Array.isArray(tr.clips)) {
        const clip = tr.clips.find((c) => c && c.kind === 'audio');
        if (clip) return { track: tr, clip };
      }
    }
    for (let i = 0; i < tracks.length; i++) {
      const tr = tracks[i];
      if (!tr || tr.isMaster || tr.isReturn || !Array.isArray(tr.clips)) continue;
      const clip = tr.clips.find((c) => c && c.kind === 'audio');
      if (clip) return { track: tr, clip };
    }
    return null;
  }

  if (typeof HX.openArranger !== 'function') {
    HX.openArranger = function () {
      const curView = getCurrentView();
      if (curView !== 'arrange' && curView !== 'session' && typeof HX.setView === 'function') {
        HX.setView('arrange');
      }
      if (HX.arranger && typeof HX.arranger.open === 'function') {
        return HX.arranger.open();
      }
      if (typeof HX.toast === 'function') HX.toast('Arranger is available in Arrange view', 2600);
      return false;
    };
  }

  if (typeof HX.openStemSeparate !== 'function') {
    HX.openStemSeparate = function (mode) {
      if (!mode && HX.stemBatch && HX.stemBatch.count() > 1) return HX.stemBatch.open();
      const target = findTargetAudioClip();
      if (!target) {
        if (typeof HX.toast === 'function') HX.toast('Select or add an audio clip first to run AI Stem Separation', 3400);
        return false;
      }
      if (HX.stemSeparate && typeof HX.stemSeparate.separateClip === 'function') {
        return HX.stemSeparate.separateClip(target.track, target.clip, mode || '4stem');
      }
      if (typeof HX.toast === 'function') HX.toast('AI Stem Separation module is not loaded', 3000);
      return false;
    };
  }

  if (typeof HX.openSliceMidi !== 'function') {
    HX.openSliceMidi = function (mode) {
      if (HX.noEngineScreen && HX.noEngineScreen()) {
        if (typeof HX.toast === 'function') HX.toast('Open a song and select an audio clip first to turn audio into notes.', 4000);
        return false;
      }
      const target = findTargetAudioClip();
      if (!target) {
        if (typeof HX.toast === 'function') HX.toast('Select or add an audio clip first to run Audio-to-MIDI', 3400);
        return false;
      }
      if (HX.sliceMidi && typeof HX.sliceMidi.convertClip === 'function') {
        return HX.sliceMidi.convertClip(target.track, target.clip, mode || 'melody');
      }
      if (HX.sliceMidi && typeof HX.sliceMidi.sliceClip === 'function') {
        return HX.sliceMidi.sliceClip(target.track, target.clip, 'transients');
      }
      if (typeof HX.toast === 'function') HX.toast('Audio-to-MIDI module is not loaded', 3000);
      return false;
    };
  }

  if (typeof HX.openHypnoJam !== 'function') {
    HX.openHypnoJam = function () {
      if (HX.hypnoJam && typeof HX.hypnoJam.open === 'function') {
        return HX.hypnoJam.open();
      }
      if (typeof HX.toast === 'function') HX.toast('HypnoJam AI accompaniment is not loaded', 3000);
      return false;
    };
  }

  function runToolAction(action) {
    switch (action) {
      case 'review':
        if (typeof HX.setView === 'function') HX.setView('review');
        break;
      case 'arranger':
        if (typeof HX.openArranger === 'function') HX.openArranger();
        break;
      case 'auto-scenes':
        if (typeof HX.autoScenesRun === 'function') HX.autoScenesRun();
        else if (typeof HX.toast === 'function') HX.toast('Auto Scenes requires a session with clips', 2800);
        break;
      case 'groove-drummer':
        if (typeof HX.openGrooveDrummer === 'function') HX.openGrooveDrummer();
        else if (HX.grooveDrummer && typeof HX.grooveDrummer.open === 'function') HX.grooveDrummer.open();
        break;
      case 'stem-separate':
        if (typeof HX.openStemSeparate === 'function') HX.openStemSeparate();
        break;
      case 'ai-arranger':
        if (typeof HX.openAiArranger === 'function') HX.openAiArranger();
        break;
      case 'slice-midi':
        if (typeof HX.openSliceMidi === 'function') HX.openSliceMidi();
        break;
      case 'hypnojam':
        if (typeof HX.openHypnoJam === 'function') HX.openHypnoJam();
        break;
      case 'modular':
        if (typeof HX.setView === 'function') HX.setView('modular');
        break;
      case 'looper':
        if (typeof HX.openLooperView === 'function') HX.openLooperView();
        else if (typeof HX.setView === 'function') HX.setView('looper');
        break;
      case 'dj':
        if (typeof HX.setView === 'function') HX.setView('dj');
        break;
      case 'controller':
        if (typeof HX.setView === 'function') HX.setView('controller');
        else if (HX.push3 && typeof HX.push3.toggle === 'function') HX.push3.toggle();
        break;
      case 'voice-mode': {
        const app = query('#app');
        if (app && app.classList && app.classList.contains('dock-min')) {
          if (typeof HX.toggleDock === 'function') HX.toggleDock();
          else app.classList.remove('dock-min');
        }
        if (typeof HX.toggleAssistantVoice === 'function') {
          HX.toggleAssistantVoice();
        } else if (rootWin.HXVoice && typeof rootWin.HXVoice.toggle === 'function') {
          rootWin.HXVoice.toggle();
        } else if (typeof HX.toast === 'function') {
          HX.toast('Voice Mode is ready in the AI Assistant', 2600);
        }
        break;
      }
      case 'workshop':
        if (typeof HX.openAppOverlay === 'function') HX.openAppOverlay('create');      // over the song, like the Workshop tab in the top bar
        else if (typeof HX.leavePage === 'function') HX.leavePage('/#create');
        else if (typeof rootWin.location !== 'undefined') rootWin.location.href = '/#create';
        break;
      case 'store':
        if (typeof HX.openAppOverlay === 'function') HX.openAppOverlay('store');
        else if (typeof HX.leavePage === 'function') HX.leavePage('/#store');
        else if (typeof rootWin.location !== 'undefined') rootWin.location.href = '/#store';
        break;
      default:
        break;
    }
  }

  function isEditableTarget(target) {
    if (!target) return false;
    const tag = (target.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return true;
    return !!target.isContentEditable;
  }

  function bindEvents() {
    if (initialized || typeof document === 'undefined' || !document) return;
    initialized = true;

    const toggleBtn = query('#btnSimpleMode');
    if (toggleBtn) {
      toggleBtn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        toggle();
      });
    }

    const emuBtn = query('#btnEmulatorMenu');
    const emuPop = query('#emulatorPop');
    if (emuBtn && emuPop) {
      emuBtn.addEventListener('click', (ev) => {
        if (HX.emulator && typeof HX.emulator.openMenu === 'function') {
          if (typeof Promise !== 'undefined' && Promise.resolve) {
            Promise.resolve().then(sync);
          } else {
            sync();
          }
          return;
        }
        ev.stopPropagation();
        if (emuPop.hidden) openMenu(emuBtn);
        else closeLayoutMenu(false);
      });
    }

    if (emuPop) {
      emuPop.addEventListener('click', (ev) => {
        const opt = ev.target && ev.target.closest ? ev.target.closest('[data-layout-mode]') : null;
        if (!opt) return;
        ev.stopPropagation();
        const nextMode = opt.dataset ? opt.dataset.layoutMode : 'simple';
        set(nextMode);
        closeLayoutMenu(false);
      });
    }

    ['#btnViewEmulator', '#emuStatusPill'].forEach((sel) => {
      const trigger = query(sel);
      if (!trigger) return;
      trigger.addEventListener('click', () => {
        if (typeof Promise !== 'undefined' && Promise.resolve) {
          Promise.resolve().then(sync);
        } else {
          sync();
        }
      });
    });

    const toolsBtn = query('#btnToolsMenu');
    const toolsPop = query('#toolsPop');
    if (toolsBtn && toolsPop) {
      toolsBtn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        if (toolsPop.hidden) openToolsMenu(toolsBtn);
        else closeToolsMenu(false);
      });
    }

    if (toolsPop) {
      toolsPop.addEventListener('click', (ev) => {
        const item = ev.target && ev.target.closest ? ev.target.closest('[data-tool-action]') : null;
        if (!item) return;
        ev.stopPropagation();
        const act = item.dataset ? item.dataset.toolAction : '';
        closeToolsMenu(false);
        runToolAction(act);
      });
    }

    document.addEventListener('click', (ev) => {
      const t = ev.target;
      const otherMenuBtn = t && t.closest ? t.closest('.top-menu-btn') : null;
      if (toolsPop && !toolsPop.hidden && otherMenuBtn && otherMenuBtn !== toolsBtn) {
        closeToolsMenu(false);
      }
      if (emuPop && !emuPop.hidden && !(HX.emulator && typeof HX.emulator.closeMenu === 'function')) {
        if (otherMenuBtn && otherMenuBtn !== emuBtn) {
          closeLayoutMenu(false);
        }
      }
    }, true);

    document.addEventListener('click', (ev) => {
      const t = ev.target;
      if (toolsPop && !toolsPop.hidden) {
        if (!t || !t.closest || !t.closest('#toolsMenuWrap')) {
          closeToolsMenu(false);
        }
      }
      if (emuPop && !emuPop.hidden && !(HX.emulator && typeof HX.emulator.closeMenu === 'function')) {
        if (!t || !t.closest || !t.closest('#emulatorMenuWrap')) {
          closeLayoutMenu(false);
        }
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        if (toolsPop && !toolsPop.hidden) {
          e.preventDefault();
          closeToolsMenu(true);
          return;
        }
        if (emuPop && !emuPop.hidden && !(HX.emulator && typeof HX.emulator.closeMenu === 'function')) {
          e.preventDefault();
          closeLayoutMenu(true);
          return;
        }
      }
      const mod = e.metaKey || e.ctrlKey;
      if (!mod && e.altKey && e.shiftKey && (e.code === 'KeyS' || e.key === 's' || e.key === 'S')) {
        if (isEditableTarget(e.target)) return;
        if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
        e.preventDefault();
        toggle();
      }
    });

    if (typeof HX.on === 'function') {
      HX.on('emulator', () => sync());
      HX.on('view', () => {
        if (toolsPop && !toolsPop.hidden) syncToolsMenuState();
      });
    }
  }

  function getHeaderFields() {
    try {
      const raw = readStorage(HDR_FIELDS_KEY);
      if (!raw) return Object.assign({}, DEFAULT_HDR_FIELDS);
      return Object.assign({}, DEFAULT_HDR_FIELDS, JSON.parse(raw));
    } catch (_) { return Object.assign({}, DEFAULT_HDR_FIELDS); }
  }

  function applyHeaderFields(fields, persist) {
    const f = Object.assign({}, DEFAULT_HDR_FIELDS, fields || {});
    const app = query('#app');
    if (app && app.dataset) {
      Object.keys(DEFAULT_HDR_FIELDS).forEach((k) => {
        const attr = 'hideHdr' + k.charAt(0).toUpperCase() + k.slice(1);
        if (f[k] === false) app.dataset[attr] = '1';
        else delete app.dataset[attr];
      });
    }
    if (persist !== false) writeStorage(HDR_FIELDS_KEY, JSON.stringify(f));
    return f;
  }

  function setHeaderField(field, visible) {
    if (!Object.prototype.hasOwnProperty.call(DEFAULT_HDR_FIELDS, field)) return getHeaderFields();
    const cur = getHeaderFields();
    cur[field] = !!visible;
    return applyHeaderFields(cur, true);
  }

  function listWorkspaces() {
    try {
      const raw = readStorage(WORKSPACES_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr : [];
    } catch (_) { return []; }
  }

  function saveWorkspace(name) {
    const cleanName = String(name || '').trim();
    if (!cleanName) return null;
    const app = query('#app');
    const snap = {
      name: cleanName,
      view: getCurrentView(),
      layoutMode: get(),
      emulator: (HX.emulator && typeof HX.emulator.get === 'function') ? HX.emulator.get() : 'default',
      browserMin: !!(app && app.classList && app.classList.contains('browser-min')),
      bottomMin: !!(app && app.classList && app.classList.contains('bottom-min')),
      dockMin: !!(app && app.classList && app.classList.contains('dock-min')),
      density: (HX.themes && typeof HX.themes.getDensity === 'function') ? HX.themes.getDensity() : 'default',
      hdrFields: getHeaderFields(),
    };
    const list = listWorkspaces().filter((w) => w && w.name !== cleanName);
    list.push(snap);
    writeStorage(WORKSPACES_KEY, JSON.stringify(list.slice(-12)));
    renderCustomWorkspaceMenu();
    if (typeof HX.toast === 'function') HX.toast('Saved workspace "' + cleanName + '"');
    return snap;
  }

  function loadWorkspace(name) {
    const snap = listWorkspaces().find((w) => w && w.name === name);
    if (!snap) return false;
    if (snap.emulator && HX.emulator && typeof HX.emulator.set === 'function') HX.emulator.set(snap.emulator, { silent: true });
    if (snap.layoutMode) set(snap.layoutMode, { silent: true });
    if (snap.view && typeof HX.setView === 'function') HX.setView(snap.view);
    if (snap.density && HX.themes && typeof HX.themes.setDensity === 'function') HX.themes.setDensity(snap.density, true);
    if (snap.hdrFields) applyHeaderFields(snap.hdrFields, true);
    const app = query('#app');
    if (app && app.classList) {
      app.classList.toggle('browser-min', !!snap.browserMin);
      app.classList.toggle('bottom-min', !!snap.bottomMin);
      app.classList.toggle('dock-min', !!snap.dockMin);
    }
    if (typeof HX.syncPanelToggles === 'function') HX.syncPanelToggles();
    if (typeof HX.reflowToolbars === 'function') HX.reflowToolbars();
    if (typeof HX.toast === 'function') HX.toast('Loaded workspace "' + snap.name + '"');
    return true;
  }

  function deleteWorkspace(name) {
    const next = listWorkspaces().filter((w) => w && w.name !== name);
    writeStorage(WORKSPACES_KEY, JSON.stringify(next));
    renderCustomWorkspaceMenu();
  }

  function renderCustomWorkspaceMenu() {
    const pop = query('#emulatorPop');
    if (!pop || typeof pop.appendChild !== 'function' || typeof document === 'undefined' || typeof document.createElement !== 'function') return;
    let host = pop.querySelector('#customWorkspaceMenuGroup');
    if (!host) {
      host = document.createElement('div');
      host.id = 'customWorkspaceMenuGroup';
      pop.appendChild(host);
    }
    while (host.firstChild) host.removeChild(host.firstChild);

    const sep = document.createElement('div');
    sep.className = 'top-pop-sep';
    sep.setAttribute('role', 'separator');
    host.appendChild(sep);

    const hdr = document.createElement('div');
    hdr.className = 'top-pop-h';
    hdr.textContent = 'Custom Workspaces';
    host.appendChild(hdr);

    listWorkspaces().forEach((w) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'top-pop-item custom-ws-item';
      btn.setAttribute('role', 'menuitem');
      const sp = document.createElement('span');
      sp.textContent = w.name;
      const del = document.createElement('kbd');
      del.textContent = '×';
      del.title = 'Delete workspace ' + w.name;
      del.addEventListener('click', (ev) => {
        ev.stopPropagation();
        deleteWorkspace(w.name);
      });
      btn.appendChild(sp);
      btn.appendChild(del);
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        loadWorkspace(w.name);
        closeLayoutMenu(false);
      });
      host.appendChild(btn);
    });

    const saveBtn = document.createElement('button');
    saveBtn.type = 'button';
    saveBtn.id = 'btnSaveWorkspacePreset';
    saveBtn.className = 'top-pop-item';
    saveBtn.setAttribute('role', 'menuitem');
    const sLbl = document.createElement('span');
    sLbl.textContent = '+ Save Current Workspace…';
    saveBtn.appendChild(sLbl);
    saveBtn.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      const nm = (rootWin.HX && typeof rootWin.HX.promptDialog === 'function')
        ? await rootWin.HX.promptDialog({ title: 'Save Workspace Preset', label: 'Name for this workspace preset:', value: 'My Mix Setup', confirmLabel: 'Save' })
        : (typeof rootWin.prompt === 'function' ? rootWin.prompt('Name for this workspace preset:', 'My Mix Setup') : null);
      if (nm && nm.trim()) saveWorkspace(nm.trim());
    });
    host.appendChild(saveBtn);

    const sep2 = document.createElement('div');
    sep2.className = 'top-pop-sep';
    sep2.setAttribute('role', 'separator');
    host.appendChild(sep2);

    const hdr2 = document.createElement('div');
    hdr2.className = 'top-pop-h';
    hdr2.textContent = 'Track Header Fields';
    host.appendChild(hdr2);

    const curFields = getHeaderFields();
    [
      ['number', 'Track Numbers'],
      ['pan', 'Pan Controls'],
      ['meter', 'Level Meters'],
      ['auto', 'Automation Toggle'],
    ].forEach(([key, label]) => {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'top-pop-item' + (curFields[key] !== false ? ' on' : '');
      item.setAttribute('role', 'menuitemcheckbox');
      item.setAttribute('aria-checked', String(curFields[key] !== false));
      const sp = document.createElement('span');
      sp.textContent = label;
      const kb = document.createElement('kbd');
      kb.textContent = curFields[key] !== false ? 'Shown' : 'Hidden';
      item.appendChild(sp);
      item.appendChild(kb);
      item.addEventListener('click', (ev) => {
        ev.stopPropagation();
        setHeaderField(key, curFields[key] === false);
        renderCustomWorkspaceMenu();
      });
      host.appendChild(item);
    });
  }

  function init() {
    const mode = get();
    const docEl = getDocEl();
    if (docEl && docEl.dataset) {
      docEl.dataset.layoutMode = mode;
    }
    if (HX.S && HX.S.ui) {
      HX.S.ui.layoutMode = mode;
    }
    applyHeaderFields(getHeaderFields(), false);
    bindEvents();
    renderCustomWorkspaceMenu();
    if (mode === 'simple') {
      applyPanelsForMode('simple');
    }
    /* index.html's first-paint stand-in (its head script) for the docked Assistant: let go once the Assistant has had its frame to dock
       (its CSS only acts while .as-bottom-dock is missing, so an Assistant left at the side shows again here) */
    const appEl = query('#app');
    if (appEl && appEl.classList && appEl.classList.contains('as-dock-pending')) {
      const release = () => appEl.classList.remove('as-dock-pending');
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => requestAnimationFrame(release));
      else release();
    }
    sync();
    /* Re-sync once after synchronous sibling scripts (e.g. emulator.js) finish booting */
    if (typeof setTimeout === 'function') {
      setTimeout(sync, 0);
    }
  }

  HX.layoutMode = {
    get,
    set,
    toggle,
    isSimple,
    sync,
    openMenu,
    saveWorkspace,
    loadWorkspace,
    deleteWorkspace,
    listWorkspaces,
    getHeaderFields,
    setHeaderField,
  };

  if (typeof document !== 'undefined' && document) {
    if (document.readyState === 'loading' && typeof document.addEventListener === 'function') {
      document.addEventListener('DOMContentLoaded', init);
    } else {
      init();
    }
  }
})();
