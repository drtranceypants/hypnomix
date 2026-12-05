/* HypnoMix Studio · DAW Emulator Core
   Switches complete UI theme, layout, keymap preset, toolbar chrome, and behavioral mode:
     default — HypnoMix Studio (Default)
     ableton — Ableton Live (Live 12)
     pt      — PT-style (PT Studio)
     logic   — Logic-style (Logic Studio)
   Persists selection in localStorage (hx_emulator) and restores prior theme/scheme/keymap
   when returning to default. */
(function () {
  'use strict';

  const rootWin = typeof window !== 'undefined' ? window : globalThis;
  const HX = rootWin.HX || (rootWin.HX = {});

  const STORAGE_KEY = 'hx_emulator';
  const PREV_THEME_KEY = 'hx_emulator_prev_theme';
  const PREV_SCHEME_KEY = 'hx_emulator_prev_scheme';
  const PREV_KEYMAP_KEY = 'hx_emulator_prev_keymap';

  const EMULATORS = [
    {
      id: 'default',
      name: 'HypnoMix Studio (Default)',
      shortName: 'Default',
      badge: 'Default',
      keymap: null,
      description: 'Native HypnoMix Studio interface, theme and shortcuts',
      accent: '#f5a623',
    },
    {
      id: 'ableton',
      name: 'Ableton Live',
      shortName: 'Ableton',
      badge: 'Live 12',
      keymap: 'ableton',
      description: 'Ableton Live 12 matte chrome, right-side track headers and Live hotkeys',
      accent: '#ff764d',
    },
    {
      id: 'pt',
      name: 'PT-style',
      shortName: 'PT',
      badge: 'PT Studio',
      keymap: 'pt',
      description: 'PT-style Edit window layout, left-side track headers, Edit Modes and Smart Tool',
      accent: '#5aa9e6',
    },
    {
      id: 'logic',
      name: 'Logic-style',
      shortName: 'Logic',
      badge: 'Logic Studio',
      keymap: 'logic',
      description: 'Logic-style charcoal chrome, left-side track headers, Dual Tools and Cycle mode',
      accent: '#4da3ff',
    },
  ];

  const EMULATOR_MAP = Object.create(null);
  EMULATORS.forEach((def) => { EMULATOR_MAP[def.id] = def; });

  const PT_MODES = [
    { id: 'shuffle', label: 'Shuffle', key: 'F1' },
    { id: 'slip',    label: 'Slip',    key: 'F2' },
    { id: 'spot',    label: 'Spot',    key: 'F3' },
    { id: 'grid',    label: 'Grid',    key: 'F4' },
  ];

  const PT_TOOLS = [
    { id: 'zoomer',   label: 'Zoom',   key: 'F5' },
    { id: 'trim',     label: 'Trim',   key: 'F6' },
    { id: 'selector', label: 'Select', key: 'F7' },
    { id: 'grabber',  label: 'Grab',   key: 'F8' },
    { id: 'smart',    label: 'Smart',  key: 'F6+F7+F8' },
    { id: 'scrubber', label: 'Scrub',  key: 'F9' },
    { id: 'pencil',   label: 'Pencil', key: 'F10' },
  ];

  const LOGIC_TOOLS = [
    { id: 'pointer',  label: 'Pointer' },
    { id: 'pencil',   label: 'Pencil' },
    { id: 'eraser',   label: 'Eraser' },
    { id: 'scissors', label: 'Scissors' },
    { id: 'marquee',  label: 'Marquee' },
    { id: 'fade',     label: 'Fade' },
    { id: 'zoom',     label: 'Zoom' },
  ];

  const toolState = {
    ptMode: 'grid',
    ptTool: 'smart',
    ptKeyboardFocus: true,
    ptInsertionFollowsPlayback: false,
    logicMainTool: 'pointer',
    logicCmdTool: 'marquee',
    abletonDraw: false,
    abletonAuto: false,
  };

  let toolbarEl = null;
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

  function removeStorage(key) {
    try {
      if (typeof localStorage !== 'undefined' && localStorage) {
        localStorage.removeItem(key);
      }
    } catch (_) {}
  }

  function validId(id) {
    return id && EMULATOR_MAP[id] ? id : 'default';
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

  function get() {
    const docEl = getDocEl();
    if (docEl && docEl.dataset && EMULATOR_MAP[docEl.dataset.emulator]) {
      return docEl.dataset.emulator;
    }
    const saved = readStorage(STORAGE_KEY);
    if (EMULATOR_MAP[saved]) return saved;
    return 'default';
  }

  function getDef(id) {
    return EMULATOR_MAP[validId(id != null ? id : get())];
  }

  function is(id) {
    return get() === id;
  }

  function isDefault() {
    return get() === 'default';
  }

  function savePreviousState() {
    if (readStorage(PREV_THEME_KEY) == null) {
      const curTheme = HX.themes && typeof HX.themes.getTheme === 'function'
        ? HX.themes.getTheme()
        : (getDocEl() && getDocEl().dataset && getDocEl().dataset.theme) || 'dark';
      writeStorage(PREV_THEME_KEY, curTheme);
    }
    if (readStorage(PREV_SCHEME_KEY) == null) {
      const curScheme = HX.themes && typeof HX.themes.getScheme === 'function'
        ? HX.themes.getScheme()
        : (getDocEl() && getDocEl().dataset && getDocEl().dataset.scheme) || 'amber';
      writeStorage(PREV_SCHEME_KEY, curScheme);
    }
    if (readStorage(PREV_KEYMAP_KEY) == null) {
      const curKeymap = typeof HX.getKeymap === 'function' ? HX.getKeymap() : readStorage('hx_keymap');
      if (curKeymap) writeStorage(PREV_KEYMAP_KEY, curKeymap);
    }
  }

  function restorePreviousState() {
    const prevKeymap = readStorage(PREV_KEYMAP_KEY);
    const prevTheme = readStorage(PREV_THEME_KEY);
    const prevScheme = readStorage(PREV_SCHEME_KEY);

    if (prevKeymap && typeof HX.setKeymap === 'function') {
      HX.setKeymap(prevKeymap);
    }
    if (prevTheme && HX.themes && typeof HX.themes.setTheme === 'function') {
      HX.themes.setTheme(prevTheme);
    }
    if (prevScheme && HX.themes && typeof HX.themes.setScheme === 'function') {
      HX.themes.setScheme(prevScheme);
    }

    removeStorage(PREV_THEME_KEY);
    removeStorage(PREV_SCHEME_KEY);
    removeStorage(PREV_KEYMAP_KEY);
  }

  function createEl(tag, attrs, children) {
    const el = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v == null || v === false) return;
        if (k === 'className') el.className = v;
        else if (k === 'textContent') el.textContent = v;
        else if (k === 'hidden') el.hidden = !!v;
        else if (k === 'dataset' && typeof v === 'object') {
          Object.keys(v).forEach((dk) => { el.dataset[dk] = v[dk]; });
        } else if (k.startsWith('on') && typeof v === 'function') {
          el.addEventListener(k.slice(2).toLowerCase(), v);
        } else {
          el.setAttribute(k, v === true ? '' : String(v));
        }
      });
    }
    if (Array.isArray(children)) {
      children.forEach((ch) => {
        if (ch == null) return;
        if (typeof ch === 'string') el.appendChild(document.createTextNode(ch));
        else el.appendChild(ch);
      });
    }
    return el;
  }

  function clickEl(sel) {
    const el = query(sel);
    if (!el) return false;
    if (typeof el.click === 'function') {
      el.click();
      return true;
    }
    return false;
  }

  function syncPtCounters() {
    const mainEl = query('#ptCounterMain');
    const subEl = query('#ptCounterSub');
    if (!mainEl && !subEl) return;
    const bbtEl = query('#posBBT');
    const timeEl = query('#posTime');
    if (mainEl && bbtEl && bbtEl.textContent) {
      const bbt = bbtEl.textContent.trim();
      if (bbt && mainEl.textContent !== bbt) mainEl.textContent = bbt;
    }
    if (subEl && timeEl && timeEl.textContent) {
      const tm = timeEl.textContent.trim();
      if (tm && subEl.textContent !== tm) subEl.textContent = tm;
    }
  }

  function buildPtSection() {
    const modeBtns = PT_MODES.map((m) => createEl('button', {
      type: 'button',
      className: 'emu-btn emu-pt-mode',
      dataset: { ptMode: m.id },
      'aria-pressed': String(toolState.ptMode === m.id),
      title: 'Edit Mode: ' + m.label + ' (' + m.key + ')',
      onClick: () => {
        if (HX.S && HX.S.ui && (m.id === 'slip' || m.id === 'grid')) {
          const wantSnap = m.id === 'grid';
          if (HX.arrange && typeof HX.arrange.toggleSnap === 'function') {
            if (!!HX.S.ui.snap !== wantSnap) HX.arrange.toggleSnap();
          } else {
            HX.S.ui.snap = wantSnap;
            if (HX.arrange) HX.arrange.dirty = true;
          }
        }
        setToolState({ ptMode: m.id });
        if (typeof HX.emit === 'function') HX.emit('ui');
      },
    }, [
      createEl('span', { textContent: m.label }),
      createEl('kbd', { textContent: m.key }),
    ]));

    const toolBtns = PT_TOOLS.map((t) => createEl('button', {
      type: 'button',
      className: 'emu-btn emu-pt-tool' + (t.id === 'smart' ? ' emu-pt-smart' : ''),
      dataset: { ptTool: t.id },
      'aria-pressed': String(toolState.ptTool === t.id),
      title: 'Edit Tool: ' + t.label + ' (' + t.key + ')',
      onClick: () => setToolState({ ptTool: t.id }),
    }, [
      createEl('span', { textContent: t.label }),
    ]));

    const btnFocus = createEl('button', {
      type: 'button',
      id: 'btnPtFocus',
      className: 'emu-btn emu-pt-focus' + (toolState.ptKeyboardFocus ? ' on' : ''),
      'aria-pressed': String(toolState.ptKeyboardFocus),
      title: 'Commands Keyboard Focus (a..z single-key shortcuts)',
      textContent: 'a..z',
      onClick: () => setToolState({ ptKeyboardFocus: !toolState.ptKeyboardFocus }),
    });

    const btnFollow = createEl('button', {
      type: 'button',
      id: 'btnPtFollow',
      className: 'emu-btn emu-pt-follow' + (toolState.ptInsertionFollowsPlayback ? ' on' : ''),
      'aria-pressed': String(toolState.ptInsertionFollowsPlayback),
      title: 'Insertion Follows Playback (N)',
      textContent: 'N',
      onClick: () => setToolState({ ptInsertionFollowsPlayback: !toolState.ptInsertionFollowsPlayback }),
    });

    const counters = createEl('div', { className: 'emu-grp emu-pt-counters' }, [
      createEl('span', { className: 'emu-counter-main num', id: 'ptCounterMain', textContent: '1. 1. 1', title: 'Main Counter (Bars.Beats.Sixteenths)' }),
      createEl('span', { className: 'emu-counter-sub num', id: 'ptCounterSub', textContent: '0:00.000', title: 'Sub Counter (Min:Sec)' }),
    ]);

    return createEl('div', { className: 'emu-bar-section emu-bar-pt', 'aria-label': 'PT-style Edit Toolbar' }, [
      createEl('span', { className: 'emu-bar-tag', textContent: 'PT STUDIO' }),
      createEl('div', { className: 'emu-grp emu-pt-modes', role: 'group', 'aria-label': 'Edit Modes' }, modeBtns),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      createEl('div', { className: 'emu-grp emu-pt-tools', role: 'group', 'aria-label': 'Edit Tools' }, toolBtns),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      createEl('div', { className: 'emu-grp emu-pt-flags', role: 'group', 'aria-label': 'Keyboard Focus and Insertion' }, [btnFocus, btnFollow]),
      counters,
    ]);
  }

  function buildLogicSection() {
    const mainSel = createEl('select', {
      id: 'logicMainTool',
      className: 'emu-select',
      'aria-label': 'Logic Primary Click Tool',
      title: 'Left-Click Tool (T for tool menu)',
      onChange: (ev) => setToolState({ logicMainTool: ev.target.value }),
    }, LOGIC_TOOLS.map((t) => createEl('option', { value: t.id, textContent: t.label })));
    mainSel.value = toolState.logicMainTool;

    const cmdSel = createEl('select', {
      id: 'logicCmdTool',
      className: 'emu-select',
      'aria-label': 'Logic Command-Click Tool',
      title: 'Command-Click Secondary Tool',
      onChange: (ev) => setToolState({ logicCmdTool: ev.target.value }),
    }, LOGIC_TOOLS.map((t) => createEl('option', { value: t.id, textContent: '⌘ ' + t.label })));
    cmdSel.value = toolState.logicCmdTool;

    const mkToggle = (id, label, key, title, onClick) => createEl('button', {
      type: 'button',
      id,
      className: 'emu-btn emu-logic-btn',
      'aria-pressed': 'false',
      title: title + ' (' + key + ')',
      onClick,
    }, [
      createEl('span', { textContent: label }),
      createEl('kbd', { textContent: key }),
    ]);

    const onInspector = () => {
      if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
      syncToolbarState();
    };
    const onSmartCtl = () => {
      if (!clickEl('#togDevices') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
      syncToolbarState();
    };
    const onMixer = () => {
      const nextView = HX.S && HX.S.ui && HX.S.ui.view === 'mixer' ? 'arrange' : 'mixer';
      if (typeof HX.setView === 'function') HX.setView(nextView);
      else clickEl('#viewTabs [data-view="' + nextView + '"]');
      syncToolbarState();
    };
    const onEditor = () => {
      if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
      else clickEl('#togDevices');
      syncToolbarState();
    };
    const onToolMenu = (ev) => {
      if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
      const eb = HX.emulatorBehaviors;
      if (!eb) return;
      if (typeof eb.isLogicToolMenuOpen === 'function' && eb.isLogicToolMenuOpen()) {
        if (typeof eb.closeLogicToolMenu === 'function') eb.closeLogicToolMenu();
      } else if (typeof eb.openLogicToolMenu === 'function') {
        const btn = ev && ev.currentTarget;
        const r = btn && typeof btn.getBoundingClientRect === 'function' ? btn.getBoundingClientRect() : null;
        if (r && (r.width || r.height)) eb.openLogicToolMenu(Math.round(r.left), Math.round(r.bottom + 4));
        else eb.openLogicToolMenu();
      }
    };
    const onCycle = () => {
      if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
      syncToolbarState();
    };

    return createEl('div', { className: 'emu-bar-section emu-bar-logic', 'aria-label': 'Logic-style Control Bar' }, [
      createEl('span', { className: 'emu-bar-tag', textContent: 'LOGIC STUDIO' }),
      createEl('div', { className: 'emu-grp emu-logic-panes', role: 'group', 'aria-label': 'Workspace Panes' }, [
        mkToggle('btnLogicInspector', 'Inspector', 'I', 'Toggle Inspector', onInspector),
        mkToggle('btnLogicSmartCtl',  'Smart Ctl', 'B', 'Toggle Smart Controls', onSmartCtl),
        mkToggle('btnLogicMixer',     'Mixer',     'X', 'Toggle Mixer', onMixer),
        mkToggle('btnLogicEditor',    'Editor',    'E', 'Toggle Editor', onEditor),
      ]),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      createEl('div', { className: 'emu-grp emu-logic-tools', role: 'group', 'aria-label': 'Dual Mouse Tools' }, [
        mainSel,
        cmdSel,
        mkToggle('btnLogicToolMenu', 'Tools', 'T', 'Open Tool Menu', onToolMenu),
      ]),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      createEl('div', { className: 'emu-grp emu-logic-cycle', role: 'group', 'aria-label': 'Cycle Mode' }, [
        mkToggle('btnLogicCycle', 'Cycle', 'C', 'Toggle Cycle Mode', onCycle),
      ]),
    ]);
  }

  function buildAbletonSection() {
    const btnDraw = createEl('button', {
      type: 'button',
      id: 'btnAblDraw',
      className: 'emu-btn emu-abl-btn' + (toolState.abletonDraw ? ' on' : ''),
      'aria-pressed': String(toolState.abletonDraw),
      title: 'Draw Mode (B)',
      onClick: () => {
        if (!clickEl('#btnDraw') && typeof HX.toggleDrawMode === 'function') {
          HX.toggleDrawMode();
        }
        const drawOn = typeof HX.drawMode === 'function' ? !!HX.drawMode() : !toolState.abletonDraw;
        setToolState({ abletonDraw: drawOn });
      },
    }, [
      createEl('span', { textContent: 'Draw' }),
      createEl('kbd', { textContent: 'B' }),
    ]);

    const btnAuto = createEl('button', {
      type: 'button',
      id: 'btnAblAuto',
      className: 'emu-btn emu-abl-btn' + (toolState.abletonAuto ? ' on' : ''),
      'aria-pressed': String(toolState.abletonAuto),
      title: 'Automation Mode (A)',
      onClick: () => {
        let autoOn = !toolState.abletonAuto;
        if (HX.auto && typeof HX.auto.setMode === 'function') {
          HX.auto.setMode(!HX.auto.mode);
          autoOn = !!HX.auto.mode;
        } else if (clickEl('#btnAutoArm')) {
          autoOn = typeof HX.autoArm === 'boolean' ? HX.autoArm : autoOn;
        }
        setToolState({ abletonAuto: autoOn });
      },
    }, [
      createEl('span', { textContent: 'Automation' }),
      createEl('kbd', { textContent: 'A' }),
    ]);

    const btnSession = createEl('button', {
      type: 'button',
      id: 'btnAblSession',
      className: 'emu-btn emu-abl-btn',
      title: 'Toggle Arrangement / Session View (Tab)',
      onClick: () => {
        const nextView = HX.S && HX.S.ui && HX.S.ui.view === 'session' ? 'arrange' : 'session';
        if (typeof HX.setView === 'function') HX.setView(nextView);
        else clickEl('#viewTabs [data-view="' + nextView + '"]');
        syncToolbarState();
      },
    }, [
      createEl('span', { textContent: 'Session' }),
      createEl('kbd', { textContent: 'Tab' }),
    ]);

    const btnFold = createEl('button', {
      type: 'button',
      id: 'btnAblFold',
      className: 'emu-btn emu-abl-btn',
      title: 'Optimize / Fold Arrangement Height (H)',
      onClick: () => {
        if (!clickEl('#btnStatusFit') && typeof HX.autoFitActiveView === 'function') {
          HX.autoFitActiveView();
        }
      },
    }, [
      createEl('span', { textContent: 'Fold' }),
      createEl('kbd', { textContent: 'H' }),
    ]);

    const gridLabel = createEl('span', {
      id: 'ablGridLabel',
      className: 'emu-abl-grid num',
      textContent: '1/16',
      title: 'Current Grid Subdivision (⌘1 narrower · ⌘2 wider · ⌘3 triplet · ⌘4 off)',
    });

    const hint = createEl('span', {
      id: 'ablHint',
      className: 'emu-abl-hint',
      textContent: '⌘E Split · ⌘J Consolidate · ⌘D Duplicate · 0 Deactivate',
    });

    return createEl('div', { className: 'emu-bar-section emu-bar-ableton', 'aria-label': 'Ableton Live Toolbar' }, [
      createEl('span', { className: 'emu-bar-tag', textContent: 'LIVE 12' }),
      createEl('div', { className: 'emu-grp', role: 'group', 'aria-label': 'Ableton Modes' }, [
        btnDraw,
        btnAuto,
        btnSession,
        btnFold,
      ]),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      gridLabel,
      hint,
    ]);
  }

  function ensureToolbar() {
    if (typeof document === 'undefined' || !document || typeof document.createElement !== 'function') {
      return null;
    }
    const existing = query('#emulatorToolbar');
    if (existing) {
      toolbarEl = existing;
      return toolbarEl;
    }
    const host = query('#main') || query('.main');
    if (!host) return null;

    const bar = createEl('div', {
      id: 'emulatorToolbar',
      className: 'emu-toolbar',
      role: 'toolbar',
      'aria-label': 'DAW Emulator Toolbar',
      hidden: isDefault(),
    }, [
      buildAbletonSection(),
      buildPtSection(),
      buildLogicSection(),
    ]);

    const arrangeEl = query('#viewArrange');
    const noticeEl = query('#engineNotice');
    if (arrangeEl && arrangeEl.parentNode === host) {
      host.insertBefore(bar, arrangeEl);
    } else if (noticeEl && noticeEl.parentNode === host) {
      host.insertBefore(bar, noticeEl.nextSibling);
    } else if (host.firstChild) {
      host.insertBefore(bar, host.firstChild);
    } else {
      host.appendChild(bar);
    }
    toolbarEl = bar;
    syncToolbarState();
    return toolbarEl;
  }

  function syncToolbarState() {
    const bar = toolbarEl || query('#emulatorToolbar');
    if (!bar) return;
    const cur = get();
    bar.hidden = cur === 'default';
    if (bar.dataset) bar.dataset.emulator = cur;

    if (typeof bar.querySelectorAll === 'function') {
      bar.querySelectorAll('[data-pt-mode]').forEach((b) => {
        const on = b.dataset.ptMode === toolState.ptMode;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', String(on));
      });
      bar.querySelectorAll('[data-pt-tool]').forEach((b) => {
        const on = b.dataset.ptTool === toolState.ptTool;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', String(on));
      });
    }

    const ptFocus = query('#btnPtFocus');
    if (ptFocus) {
      ptFocus.classList.toggle('on', !!toolState.ptKeyboardFocus);
      ptFocus.setAttribute('aria-pressed', String(!!toolState.ptKeyboardFocus));
    }
    const ptFollow = query('#btnPtFollow');
    if (ptFollow) {
      ptFollow.classList.toggle('on', !!toolState.ptInsertionFollowsPlayback);
      ptFollow.setAttribute('aria-pressed', String(!!toolState.ptInsertionFollowsPlayback));
    }
    const logicMain = query('#logicMainTool');
    if (logicMain && logicMain.value !== toolState.logicMainTool) {
      logicMain.value = toolState.logicMainTool;
    }
    const logicCmd = query('#logicCmdTool');
    if (logicCmd && logicCmd.value !== toolState.logicCmdTool) {
      logicCmd.value = toolState.logicCmdTool;
    }
    const ablDraw = query('#btnAblDraw');
    if (ablDraw) {
      ablDraw.classList.toggle('on', !!toolState.abletonDraw);
      ablDraw.setAttribute('aria-pressed', String(!!toolState.abletonDraw));
    }
    const ablAuto = query('#btnAblAuto');
    if (ablAuto) {
      ablAuto.classList.toggle('on', !!toolState.abletonAuto);
      ablAuto.setAttribute('aria-pressed', String(!!toolState.abletonAuto));
    }
    const ablSession = query('#btnAblSession');
    if (ablSession) {
      const inSession = !!(HX.S && HX.S.ui && HX.S.ui.view === 'session');
      ablSession.classList.toggle('on', inSession);
      ablSession.setAttribute('aria-pressed', String(inSession));
    }
    const logicCycle = query('#btnLogicCycle');
    if (logicCycle) {
      const btnLoop = query('#btnLoop');
      const loopOn = !!(HX.S && HX.S.session && HX.S.session.loop && HX.S.session.loop.on)
        || !!(btnLoop && btnLoop.classList && btnLoop.classList.contains('on'));
      logicCycle.classList.toggle('on', loopOn);
      logicCycle.setAttribute('aria-pressed', String(loopOn));
    }
    const logicMixer = query('#btnLogicMixer');
    if (logicMixer) {
      const inMixer = !!(HX.S && HX.S.ui && HX.S.ui.view === 'mixer');
      logicMixer.classList.toggle('on', inMixer);
      logicMixer.setAttribute('aria-pressed', String(inMixer));
    }
    const logicInsp = query('#btnLogicInspector');
    if (logicInsp) {
      const togBr = query('#togBrowser');
      const brOn = !!(togBr && togBr.classList && togBr.classList.contains('on'));
      logicInsp.classList.toggle('on', brOn);
      logicInsp.setAttribute('aria-pressed', String(brOn));
    }
    const logicSmart = query('#btnLogicSmartCtl');
    if (logicSmart) {
      const togDev = query('#togDevices');
      const devOn = !!(togDev && togDev.classList && togDev.classList.contains('on'));
      logicSmart.classList.toggle('on', devOn);
      logicSmart.setAttribute('aria-pressed', String(devOn));
    }
    const logicEditor = query('#btnLogicEditor');
    if (logicEditor) {
      const togDev = query('#togDevices');
      const edOn = (HX.S && HX.S.ui && typeof HX.S.ui.bottomOpen === 'boolean')
        ? !!HX.S.ui.bottomOpen
        : !!(togDev && togDev.classList && togDev.classList.contains('on'));
      logicEditor.classList.toggle('on', edOn);
      logicEditor.setAttribute('aria-pressed', String(edOn));
    }
    syncPtCounters();
  }

  function syncUI() {
    const cur = get();
    const def = getDef(cur);

    const btn = query('#btnEmulatorMenu');
    if (btn) {
      btn.textContent = cur === 'default'
        ? 'Emulator ▾'
        : 'Emulator: ' + def.shortName + ' ▾';
      btn.classList.toggle('on', cur !== 'default');
      if (btn.dataset) btn.dataset.emulator = cur;
    }

    const pop = query('#emulatorPop');
    if (pop && typeof pop.querySelectorAll === 'function') {
      pop.querySelectorAll('[data-emulator-pick]').forEach((item) => {
        const on = item.dataset.emulatorPick === cur;
        item.classList.toggle('on', on);
        item.setAttribute('aria-checked', String(on));
      });
    }

    const pill = query('#emuStatusPill');
    if (pill) {
      pill.hidden = cur === 'default';
      if (cur !== 'default') {
        pill.textContent = def.name + ' · ' + def.badge;
        if (pill.dataset) pill.dataset.emulator = cur;
      } else {
        pill.textContent = '';
        if (pill.dataset) delete pill.dataset.emulator;
      }
    }

    ensureToolbar();
    syncToolbarState();
  }

  function getToolState() {
    return Object.assign({}, toolState);
  }

  function setToolState(patch) {
    if (!patch || typeof patch !== 'object') return getToolState();
    let changed = false;
    Object.keys(patch).forEach((k) => {
      if (Object.prototype.hasOwnProperty.call(toolState, k) && toolState[k] !== patch[k]) {
        toolState[k] = patch[k];
        changed = true;
      }
    });
    syncToolbarState();
    const snap = getToolState();
    if (changed && typeof HX.emit === 'function') {
      HX.emit('emulator:tool', snap);
    }
    return snap;
  }

  function set(id, opts) {
    const o = opts || {};
    const prev = get();
    const next = validId(id);
    const def = EMULATOR_MAP[next];
    const docEl = getDocEl();

    if (prev === 'default' && next !== 'default') {
      savePreviousState();
    }

    if (docEl && docEl.dataset) {
      docEl.dataset.emulator = next;
    }
    if (HX.S && HX.S.ui) {
      HX.S.ui.emulator = next;
    }
    if (o.persist !== false) {
      writeStorage(STORAGE_KEY, next);
    }

    if (next === 'default') {
      if (prev !== 'default') {
        restorePreviousState();
      }
    } else if (def.keymap && typeof HX.setKeymap === 'function') {
      HX.setKeymap(def.keymap);
    }

    syncUI();

    if (typeof HX.emit === 'function') {
      HX.emit('emulator', next);
      const curTheme = HX.themes && typeof HX.themes.getTheme === 'function'
        ? HX.themes.getTheme()
        : (docEl && docEl.dataset && docEl.dataset.theme) || 'dark';
      HX.emit('theme', curTheme);
    }

    if (o.silent !== true && typeof HX.toast === 'function') {
      HX.toast(
        next === 'default'
          ? 'DAW Emulator: HypnoMix Studio (Default)'
          : 'DAW Emulator: ' + def.name + ' (' + def.badge + ')'
      );
    }

    return next;
  }

  function cycle(opts) {
    const cur = get();
    const idx = EMULATORS.findIndex((e) => e.id === cur);
    const nextDef = EMULATORS[(idx + 1) % EMULATORS.length];
    return set(nextDef.id, opts);
  }

  function closeOtherTopMenus(exceptPop) {
    if (typeof document === 'undefined' || !document.querySelectorAll) return;
    document.querySelectorAll('.top-pop').forEach((p) => {
      if (p === exceptPop || p.hidden) return;
      p.hidden = true;
      const wrap = p.closest ? p.closest('.top-menu') : null;
      const btn = wrap ? wrap.querySelector('.top-menu-btn') : null;
      if (btn) btn.setAttribute('aria-expanded', 'false');
    });
  }

  function closeMenu(refocus) {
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
    closeOtherTopMenus(pop);
    syncUI();
    pop.hidden = false;
    if (btn) btn.setAttribute('aria-expanded', 'true');

    const ref = anchor || btn;
    if (ref && typeof ref.getBoundingClientRect === 'function' && typeof rootWin.innerWidth === 'number') {
      const r = ref.getBoundingClientRect();
      const vw = rootWin.innerWidth;
      const vh = rootWin.innerHeight || 800;
      pop.style.position = 'fixed';
      pop.style.right = 'auto';
      pop.style.bottom = 'auto';
      const pr = typeof pop.getBoundingClientRect === 'function' ? pop.getBoundingClientRect() : { width: 240, height: 180 };
      const pw = pr.width || 240;
      const ph = pr.height || 180;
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

    const btn = query('#btnEmulatorMenu');
    const pop = query('#emulatorPop');
    const viewItem = query('#btnViewEmulator');
    const statusPill = query('#emuStatusPill');

    if (btn && pop) {
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        if (pop.hidden) openMenu(btn);
        else closeMenu(false);
      });
    }

    if (pop) {
      pop.addEventListener('click', (ev) => {
        const opt = ev.target && ev.target.closest ? ev.target.closest('[data-emulator-pick]') : null;
        if (!opt) return;
        ev.stopPropagation();
        const nextId = opt.dataset.emulatorPick;
        set(nextId);
        closeMenu(false);
      });
    }

    if (viewItem) {
      viewItem.addEventListener('click', (ev) => {
        ev.stopPropagation();
        openMenu(query('#btnEmulatorMenu') || viewItem);
      });
    }

    if (statusPill) {
      statusPill.addEventListener('click', (ev) => {
        ev.stopPropagation();
        if (pop && !pop.hidden) closeMenu(false);
        else openMenu(statusPill);
      });
    }

    document.addEventListener('click', (ev) => {
      if (!pop || pop.hidden) return;
      const t = ev.target;
      const otherMenuBtn = t && t.closest ? t.closest('.top-menu-btn') : null;
      if (otherMenuBtn && otherMenuBtn !== btn) {
        closeMenu(false);
      }
    }, true);

    document.addEventListener('click', (ev) => {
      if (!pop || pop.hidden) return;
      const t = ev.target;
      if (t && t.closest && (t.closest('#emulatorMenuWrap') || t.closest('#btnViewEmulator') || t.closest('#emuStatusPill'))) {
        return;
      }
      closeMenu(false);
    });

    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && pop && !pop.hidden) {
        closeMenu(true);
        return;
      }
      const mod = ev.metaKey || ev.ctrlKey;
      if (mod && ev.shiftKey && !ev.altKey && (ev.key === 'E' || ev.key === 'e')) {
        if (isEditableTarget(ev.target)) return;
        if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
        ev.preventDefault();
        cycle();
      }
    });

    if (typeof HX.on === 'function') {
      HX.on('pos', syncPtCounters);
      HX.on('transport', () => {
        syncPtCounters();
        syncToolbarState();
      });
      HX.on('tick', syncPtCounters);
      HX.on('view', syncToolbarState);
    }
    if (typeof HX.onFrame === 'function') {
      HX.onFrame(() => {
        if (get() === 'pt') syncPtCounters();
      });
    }
  }

  function init() {
    const cur = get();
    const docEl = getDocEl();
    if (docEl && docEl.dataset) {
      docEl.dataset.emulator = cur;
    }
    if (HX.S && HX.S.ui) {
      HX.S.ui.emulator = cur;
    }
    bindEvents();
    syncUI();
    if (cur !== 'default') {
      const def = getDef(cur);
      if (def.keymap && typeof HX.setKeymap === 'function') {
        HX.setKeymap(def.keymap);
      }
    }
  }

  HX.emulator = {
    EMULATORS,
    get,
    getDef,
    is,
    isDefault,
    set,
    cycle,
    openMenu,
    closeMenu,
    getToolState,
    setToolState,
    ensureToolbar,
    syncUI,
    syncToolbarState,
  };
  HX.setEmulator = set;
  HX.getEmulator = get;

  if (typeof document !== 'undefined' && document) {
    if (document.readyState === 'loading' && typeof document.addEventListener === 'function') {
      document.addEventListener('DOMContentLoaded', init);
    } else {
      init();
    }
  }
})();
