/* HypnoMix Studio · DAW Emulator Core
   Switches complete UI theme, layout, keymap preset, toolbar chrome, and behavioral mode:
     default — HypnoMix Studio (Default)
     gb      — GB-style (Home Studio)
     logic   — Logic-style (Logic Studio)
     pt      — PT-style (PT Studio)
     ableton — Ableton Live (Live 12)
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
      id: 'gb',
      name: 'GB-style',
      shortName: 'GB',
      badge: 'Home Studio',
      keymap: 'logic',
      description: 'GB-style warm charcoal & walnut Home Studio, centered LCD, Smart Controls and Quick Help',
      accent: '#52dca0',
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
      id: 'ableton',
      name: 'Ableton Live',
      shortName: 'Ableton',
      badge: 'Live 12',
      keymap: 'ableton',
      description: 'Ableton Live 12 matte chrome, right-side track headers and Live hotkeys',
      accent: '#ff764d',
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
    gbSmartControlsTab: 'track',
    gbQuickHelp: false,
  };

  let toolbarEl = null;
  let initialized = false;
  let popOrigParent = null;
  let popOrigNext = null;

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

  function queryAll(sel) {
    if (typeof document === 'undefined' || !document || typeof document.querySelectorAll !== 'function') {
      return [];
    }
    try { return Array.from(document.querySelectorAll(sel)); } catch (_) { return []; }
  }

  function isNoEngineActive() {
    if (typeof HX.noEngineScreen === 'function') {
      try { if (HX.noEngineScreen()) return true; } catch (_) {}
    }
    const ne = query('#noEngine');
    return !!(ne && !ne.hidden);
  }

  function isModalActive() {
    if (typeof HX.modalOpen === 'function') {
      try { if (HX.modalOpen()) return true; } catch (_) {}
    }
    const sel = '#helpOverlay:not([hidden]), #exportOverlay:not([hidden]), #settingsOverlay:not([hidden]), #appOverlay:not([hidden]), .overlay:not([hidden]), .hx-open-ov:not([hidden]), .hx-confirm:not([hidden]), .dev-win-ov:not([hidden]), .cr-part-ov:not([hidden])';
    const el = query(sel);
    return !!(el && !el.hidden);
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

  function toggleGbCountIn() {
    const sel = query('#topCountIn');
    if (sel) {
      const curVal = String(sel.value || '0');
      const nextVal = curVal === '0' ? '1' : '0';
      sel.value = nextVal;
      if (typeof sel.dispatchEvent === 'function' && typeof Event === 'function') {
        sel.dispatchEvent(new Event('change', { bubbles: true }));
      } else if (typeof sel.onchange === 'function') {
        sel.onchange({ target: sel });
      } else if (HX.S && HX.S.ui) {
        HX.S.ui.countIn = nextVal;
      }
      if (typeof HX.toast === 'function') HX.toast(nextVal === '0' ? 'Count-In: Off' : 'Count-In: 1 Bar');
    } else if (HX.S && HX.S.ui) {
      const curVal = String(HX.S.ui.countIn || '0');
      HX.S.ui.countIn = curVal === '0' ? '1' : '0';
      if (typeof HX.toast === 'function') HX.toast(HX.S.ui.countIn === '0' ? 'Count-In: Off' : 'Count-In: 1 Bar');
    }
    syncToolbarState();
  }

  function setGbSmartControlsScope(scope) {
    const next = scope === 'master' ? 'master' : 'track';
    setToolState({ gbSmartControlsTab: next });
    const appEl = query('#app');
    if (next === 'master') {
      if (typeof HX.openMasterDevices === 'function') {
        HX.openMasterDevices();
      } else if (HX.S && HX.S.session && HX.S.session.master) {
        if (typeof HX.select === 'function') HX.select(HX.S.session.master.id);
        else if (HX.S.ui) HX.S.ui.trackId = HX.S.session.master.id;
        if (appEl && appEl.classList && appEl.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') {
          HX.toggleBottom();
        }
      }
    } else {
      const S = HX.S;
      if (S && S.session && Array.isArray(S.session.tracks) && S.session.tracks.length) {
        const curMaster = S.session.master && S.ui && S.ui.trackId === S.session.master.id;
        if (curMaster) {
          const firstTr = S.session.tracks.find((t) => t && !t.isMaster) || S.session.tracks[0];
          if (firstTr) {
            if (typeof HX.select === 'function') HX.select(firstTr.id);
            else if (S.ui) S.ui.trackId = firstTr.id;
          }
        }
      }
      if (appEl && appEl.classList && appEl.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') {
        HX.toggleBottom();
      }
    }
    syncToolbarState();
  }

  function buildGbSection() {
    const mkBtn = (id, label, key, title, onClick) => createEl('button', {
      type: 'button',
      id,
      className: 'emu-btn emu-gb-btn',
      'aria-pressed': 'false',
      title: key ? (title + ' (' + key + ')') : title,
      onClick,
    }, key
      ? [createEl('span', { textContent: label }), createEl('kbd', { textContent: key })]
      : [createEl('span', { textContent: label })]);

    const onLibrary = () => {
      if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
      syncToolbarState();
    };
    const onQuickHelp = (ev) => {
      if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
      const eb = HX.emulatorBehaviors;
      if (eb && typeof eb.toggleGbQuickHelp === 'function') {
        const btn = ev && ev.currentTarget;
        const r = btn && typeof btn.getBoundingClientRect === 'function' ? btn.getBoundingClientRect() : null;
        if (r && (r.width || r.height)) eb.toggleGbQuickHelp(Math.round(r.left), Math.round(r.bottom + 6));
        else eb.toggleGbQuickHelp();
      } else {
        setToolState({ gbQuickHelp: !toolState.gbQuickHelp });
      }
      syncToolbarState();
    };
    const onSmartCtl = () => {
      if (!clickEl('#togDevices') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
      syncToolbarState();
    };
    const onCycle = () => {
      if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
      syncToolbarState();
    };
    const onMetro = () => {
      if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro();
      syncToolbarState();
    };

    const btnTrack = createEl('button', {
      type: 'button',
      id: 'btnGbScopeTrack',
      className: 'emu-gb-scope-btn' + (toolState.gbSmartControlsTab === 'track' ? ' on' : ''),
      dataset: { gbScope: 'track' },
      'aria-pressed': String(toolState.gbSmartControlsTab === 'track'),
      title: 'Smart Controls: Selected Track',
      textContent: 'Track',
      onClick: () => setGbSmartControlsScope('track'),
    });
    const btnMaster = createEl('button', {
      type: 'button',
      id: 'btnGbScopeMaster',
      className: 'emu-gb-scope-btn' + (toolState.gbSmartControlsTab === 'master' ? ' on' : ''),
      dataset: { gbScope: 'master' },
      'aria-pressed': String(toolState.gbSmartControlsTab === 'master'),
      title: 'Smart Controls: Master Track',
      textContent: 'Master',
      onClick: () => setGbSmartControlsScope('master'),
    });
    const scopePill = createEl('div', {
      id: 'gbScopePill',
      className: 'emu-gb-scope-pill',
      role: 'group',
      'aria-label': 'Smart Controls Scope',
    }, [btnTrack, btnMaster]);

    return createEl('div', { className: 'emu-bar-section emu-bar-gb', 'aria-label': 'GB-style Home Studio Toolbar' }, [
      createEl('span', { className: 'emu-bar-tag', textContent: 'HOME STUDIO' }),
      createEl('div', { className: 'emu-grp emu-gb-panes', role: 'group', 'aria-label': 'Home Studio Panels' }, [
        mkBtn('btnGbLibrary', 'Library', 'Y', 'Toggle Sound Library', onLibrary),
        mkBtn('btnGbQuickHelp', 'Quick Help', 'I', 'Toggle Quick Help Guide', onQuickHelp),
        mkBtn('btnGbSmartCtl', 'Smart Controls', 'B', 'Toggle Smart Controls Strip', onSmartCtl),
      ]),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      scopePill,
      createEl('div', { className: 'emu-grp emu-gb-right', role: 'group', 'aria-label': 'Cycle, Count-In and Metronome' }, [
        mkBtn('btnGbCycle', 'Cycle', 'C', 'Toggle Cycle Loop', onCycle),
        mkBtn('btnGbCountIn', '1234', '⇧K', 'Toggle 1-Bar Count-In', toggleGbCountIn),
        mkBtn('btnGbMetro', 'Metronome', 'K', 'Toggle Metronome Click', onMetro),
      ]),
    ]);
  }

  function ensureToolbar() {
    if (typeof document === 'undefined' || !document || typeof document.createElement !== 'function') {
      return null;
    }
    const existingList = queryAll('#emulatorToolbar');
    if (existingList.length > 0) {
      for (let i = 1; i < existingList.length; i++) {
        if (existingList[i] && existingList[i].parentNode && typeof existingList[i].parentNode.removeChild === 'function') {
          existingList[i].parentNode.removeChild(existingList[i]);
        }
      }
      toolbarEl = existingList[0];
      if (toolbarEl && typeof toolbarEl.querySelector === 'function' && !toolbarEl.querySelector('.emu-bar-gb')) {
        toolbarEl.appendChild(buildGbSection());
      }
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
      buildGbSection(),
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

  function ensureMenuItems() {
    const pop = query('#emulatorPop');
    if (!pop || typeof pop.querySelector !== 'function' || typeof document === 'undefined' || typeof document.createElement !== 'function') {
      return;
    }
    const abletonItem = pop.querySelector('[data-emulator-pick="ableton"]');
    EMULATORS.forEach((def) => {
      if (pop.querySelector('[data-emulator-pick="' + def.id + '"]')) return;
      const item = createEl('button', {
        type: 'button',
        className: 'top-pop-item emu-opt',
        role: 'menuitemradio',
        'aria-checked': 'false',
        dataset: { emulatorPick: def.id },
      }, [
        createEl('span', { textContent: def.name }),
        createEl('kbd', { textContent: def.badge }),
      ]);
      if (def.id === 'gb' && abletonItem && abletonItem.parentNode === pop) {
        pop.insertBefore(item, abletonItem);
      } else {
        pop.appendChild(item);
      }
    });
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
      const appEl = query('#app');
      const edOn = (HX.S && HX.S.ui && typeof HX.S.ui.bottomOpen === 'boolean')
        ? !!HX.S.ui.bottomOpen
        : (togDev && togDev.classList && togDev.classList.contains('on'))
          || !!(appEl && appEl.classList && !appEl.classList.contains('bottom-min') && !togDev);
      logicEditor.classList.toggle('on', !!edOn);
      logicEditor.setAttribute('aria-pressed', String(!!edOn));
    }

    const ablGrid = query('#ablGridLabel');
    if (ablGrid) {
      const snapBtn = query('#gridSnapBtn');
      const tripBtn = query('#gridTripletBtn');
      const divSel = query('#gridDivSel');
      if (snapBtn && snapBtn.classList && !snapBtn.classList.contains('on')) {
        ablGrid.textContent = 'Grid Off';
      } else if (divSel && divSel.options && divSel.selectedIndex >= 0) {
        const lbl = (divSel.options[divSel.selectedIndex].textContent || divSel.value || '1/16').trim();
        ablGrid.textContent = lbl + (tripBtn && tripBtn.classList && tripBtn.classList.contains('on') ? 'T' : '');
      }
    }

    const btnLoop = query('#btnLoop');
    const loopOn = !!(HX.S && HX.S.session && HX.S.session.loop && HX.S.session.loop.on)
      || !!(HX.S && HX.S.transport && HX.S.transport.loop)
      || !!(btnLoop && btnLoop.classList && btnLoop.classList.contains('on'));
    const arrTop = query('.arr-top');
    if (arrTop && arrTop.dataset) {
      if (cur === 'logic' || cur === 'gb') arrTop.dataset.loop = loopOn ? '1' : '0';
      else delete arrTop.dataset.loop;
    }

    const gbLib = query('#btnGbLibrary');
    if (gbLib) {
      const togBr = query('#togBrowser');
      const brOn = !!(togBr && togBr.classList && togBr.classList.contains('on'));
      gbLib.classList.toggle('on', brOn);
      gbLib.setAttribute('aria-pressed', String(brOn));
    }
    const gbQh = query('#btnGbQuickHelp');
    if (gbQh) {
      const eb = HX.emulatorBehaviors;
      const qhOn = (eb && typeof eb.isGbQuickHelpOpen === 'function')
        ? !!eb.isGbQuickHelpOpen()
        : !!toolState.gbQuickHelp;
      gbQh.classList.toggle('on', qhOn);
      gbQh.setAttribute('aria-pressed', String(qhOn));
    }
    const gbSmart = query('#btnGbSmartCtl');
    if (gbSmart) {
      const togDev = query('#togDevices');
      const devOn = (HX.S && HX.S.ui && typeof HX.S.ui.bottomOpen === 'boolean')
        ? !!HX.S.ui.bottomOpen
        : !!(togDev && togDev.classList && togDev.classList.contains('on'));
      gbSmart.classList.toggle('on', devOn);
      gbSmart.setAttribute('aria-pressed', String(devOn));
    }
    const gbScopeTrack = query('#btnGbScopeTrack');
    const gbScopeMaster = query('#btnGbScopeMaster');
    if (gbScopeTrack || gbScopeMaster) {
      const masterId = HX.S && HX.S.session && HX.S.session.master ? HX.S.session.master.id : null;
      const onMaster = masterId && HX.S && HX.S.ui && HX.S.ui.trackId === masterId
        ? true
        : toolState.gbSmartControlsTab === 'master';
      if (gbScopeTrack) {
        gbScopeTrack.classList.toggle('on', !onMaster);
        gbScopeTrack.setAttribute('aria-pressed', String(!onMaster));
      }
      if (gbScopeMaster) {
        gbScopeMaster.classList.toggle('on', !!onMaster);
        gbScopeMaster.setAttribute('aria-pressed', String(!!onMaster));
      }
    }
    const gbCycle = query('#btnGbCycle');
    if (gbCycle) {
      gbCycle.classList.toggle('on', loopOn);
      gbCycle.setAttribute('aria-pressed', String(loopOn));
    }
    const gbCountIn = query('#btnGbCountIn');
    if (gbCountIn) {
      const ciSel = query('#topCountIn');
      const ciVal = ciSel ? String(ciSel.value || '0') : String((HX.S && HX.S.ui && HX.S.ui.countIn) || '0');
      const ciOn = ciVal !== '0';
      gbCountIn.classList.toggle('on', ciOn);
      gbCountIn.setAttribute('aria-pressed', String(ciOn));
    }
    const gbMetro = query('#btnGbMetro');
    if (gbMetro) {
      const btnMetro = query('#btnMetro');
      const metroOn = !!(HX.T && HX.T.metro)
        || !!(btnMetro && btnMetro.classList && btnMetro.classList.contains('on'));
      gbMetro.classList.toggle('on', metroOn);
      gbMetro.setAttribute('aria-pressed', String(metroOn));
    }
    syncPtCounters();
  }

  function syncUI() {
    const cur = get();
    const def = getDef(cur);

    ensureMenuItems();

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
      if (next === 'default') delete docEl.dataset.emuCursor;
    }
    const appEl = query('#app');
    if (appEl && appEl.classList) {
      if (next !== 'logic') appEl.classList.remove('logic-inspector-open');
      if (next !== 'gb') appEl.classList.remove('gb-quick-help-open');
    }
    if (next !== 'gb' && toolState.gbQuickHelp) {
      toolState.gbQuickHelp = false;
    }
    if (HX.emulatorBehaviors) {
      if (next !== 'logic' && typeof HX.emulatorBehaviors.closeLogicToolMenu === 'function') {
        HX.emulatorBehaviors.closeLogicToolMenu();
      }
      if (next !== 'gb' && typeof HX.emulatorBehaviors.closeGbQuickHelp === 'function') {
        HX.emulatorBehaviors.closeGbQuickHelp();
      }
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
      pop.style.zIndex = '';
      pop.style.maxWidth = '';
      pop.style.maxHeight = '';
      pop.style.overflowY = '';
      if (popOrigParent && pop.parentNode !== popOrigParent && typeof popOrigParent.insertBefore === 'function') {
        if (pop.parentNode && typeof pop.parentNode.removeChild === 'function') {
          pop.parentNode.removeChild(pop);
        }
        if (popOrigNext && popOrigNext.parentNode === popOrigParent) {
          popOrigParent.insertBefore(pop, popOrigNext);
        } else if (typeof popOrigParent.appendChild === 'function') {
          popOrigParent.appendChild(pop);
        }
      }
      popOrigParent = null;
      popOrigNext = null;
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

    const ref = anchor || btn;
    const morePop = (ref && ref.closest) ? ref.closest('.hx-more-pop') : null;
    if (typeof document !== 'undefined' && document.body && pop.parentNode && pop.parentNode !== document.body && typeof pop.parentNode.removeChild === 'function') {
      popOrigParent = pop.parentNode;
      popOrigNext = pop.nextSibling || null;
      pop.parentNode.removeChild(pop);
      document.body.appendChild(pop);
    }

    pop.hidden = false;
    if (btn) btn.setAttribute('aria-expanded', 'true');

    if (typeof rootWin.innerWidth === 'number') {
      const vw = rootWin.innerWidth;
      const vh = rootWin.innerHeight || 800;
      const getRect = (el) => (el && typeof el.getBoundingClientRect === 'function' ? el.getBoundingClientRect() : null);
      let r = getRect(ref);
      if (morePop && !morePop.hidden) {
        morePop.hidden = true;
        if (typeof document !== 'undefined' && document.querySelectorAll) {
          document.querySelectorAll('.hx-more-btn[aria-expanded="true"]').forEach((b) => b.setAttribute('aria-expanded', 'false'));
        }
      }
      if (!r || (r.width === 0 && r.height === 0)) {
        const pill = query('#emuStatusPill');
        const prPill = pill && !pill.hidden ? getRect(pill) : null;
        if (prPill && (prPill.width > 0 || prPill.height > 0)) r = prPill;
        else r = { left: 12, right: 12, top: 30, bottom: 32, width: 0, height: 0 };
      }
      pop.style.position = 'fixed';
      pop.style.right = 'auto';
      pop.style.bottom = 'auto';
      pop.style.zIndex = '110';
      pop.style.maxWidth = Math.max(180, vw - 16) + 'px';
      pop.style.maxHeight = Math.max(120, vh - 24) + 'px';
      pop.style.overflowY = 'auto';
      const pr = getRect(pop) || { width: 260, height: 220 };
      const pw = pr.width || 260;
      const ph = pr.height || 220;
      let left = Math.round(r.left);
      if (left + pw > vw - 12) left = Math.max(12, Math.round(r.right - pw));
      if (left + pw > vw - 12) left = Math.max(12, Math.round(vw - pw - 12));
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
      if (t && t.closest && (t.closest('#emulatorPop') || t.closest('#emulatorMenuWrap') || t.closest('#btnViewEmulator') || t.closest('#emuStatusPill'))) {
        return;
      }
      closeMenu(false);
    });

    if (typeof rootWin.addEventListener === 'function') {
      rootWin.addEventListener('resize', () => {
        if (pop && !pop.hidden) closeMenu(false);
      });
    }

    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && pop && !pop.hidden) {
        closeMenu(true);
        return;
      }
      const mod = ev.metaKey || ev.ctrlKey;
      if (mod && ev.shiftKey && !ev.altKey && (ev.key === 'E' || ev.key === 'e')) {
        if (isEditableTarget(ev.target)) return;
        if (isModalActive() || isNoEngineActive()) return;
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
      HX.on('ui', syncToolbarState);
      HX.on('bottom', syncToolbarState);
      HX.on('select', syncToolbarState);
      HX.on('session', syncToolbarState);
      HX.on('mode', () => {
        if (isNoEngineActive() && pop && !pop.hidden) closeMenu(false);
        syncToolbarState();
      });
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
    ensureMenuItems,
    syncUI,
    syncToolbarState,
    setGbSmartControlsScope,
    toggleGbCountIn,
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
