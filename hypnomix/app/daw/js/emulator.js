/* HypnoDAW · DAW Emulator Core
   Switches complete UI theme, layout, keymap preset, authentic single-row DAW Control Bars,
   and behavioral mode:
     default — HypnoDAW (Default)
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
  const PREV_WORKSPACE_KEY = 'hx_emulator_prev_workspace';
  const SVG_NS = 'http://www.w3.org/2000/svg';

  /* Authentic out-of-the-box workspace defaults (sidebars, bottom drawer, Inspector, Assistant)
     matching each target DAW's real default layout. Switching back to 'default' restores prior panels. */
  const DEFAULT_WORKSPACES = {
    ableton: { browserOpen: true,  bottomOpen: true,  bottomTab: 'devices', dockOpen: false, logicInspector: false },
    logic:   { browserOpen: false, bottomOpen: false, bottomTab: 'devices', dockOpen: false, logicInspector: true  },
    gb:      { browserOpen: true,  bottomOpen: true,  bottomTab: 'devices', dockOpen: false, logicInspector: false },
    pt:      { browserOpen: false, bottomOpen: false, bottomTab: 'devices', dockOpen: false, logicInspector: false },
    fl:      { browserOpen: true,  bottomOpen: false, bottomTab: 'clip',    dockOpen: false, logicInspector: false },
    reaper:  { browserOpen: false, bottomOpen: false, bottomTab: 'devices', dockOpen: false, logicInspector: false },
  };

  const EMULATORS = [
    {
      id: 'default',
      name: 'HypnoDAW (Default)',
      shortName: 'Default',
      badge: 'Default',
      keymap: null,
      description: 'Native HypnoDAW interface, theme and shortcuts',
      accent: '#f5a623',
    },
    {
      id: 'gb',
      name: 'GB-style',
      shortName: 'GB',
      badge: 'Home Studio',
      keymap: 'gb',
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
    {
      id: 'fl',
      name: 'FL-style',
      shortName: 'FL',
      badge: 'FL-style',
      keymap: 'flstudio',
      description: 'FL-style slate-teal graphite, PAT/SONG switch, Playlist tools and F5–F9 window toolbar',
      accent: '#ffaa5c',
    },
    {
      id: 'reaper',
      name: 'REAPER',
      shortName: 'REAPER',
      badge: 'REAPER',
      keymap: 'reaper',
      description: 'REAPER 7 flat metallic action toolbar, compact TCP/MCP and Ripple Edit workflow',
      accent: '#6ce0c4',
    },
  ];

  const EMULATOR_MAP = Object.create(null);
  EMULATORS.forEach((def) => { EMULATOR_MAP[def.id] = def; });

  /* ── One unified HypnoDAW app bar above every layout's own control bar ──
     Each layout's own control bar already switches some HypnoDAW views (Ableton's Arrangement / Session
     View buttons, Logic's and REAPER's Mixer, FL's Playlist / Channel Rack / Mixer windows). The HypnoDAW
     view tab for a view the layout's bar already switches is hidden, so the two bars never repeat a
     control; it comes back if that layout button is ever off screen. */
  const EMU_OWN_VIEW_SWITCHES = {
    ableton: { arrange: '#btnAblArrange', session: '#btnAblSession' },
    logic:   { mixer: '#btnLogicMixer' },
    pt:      {},
    gb:      {},
    fl:      { arrange: '#btnFlPlaylist', session: '#btnFlRack', mixer: '#btnFlMixer' },
    reaper:  { mixer: '#btnRprMixer' },
  };
  /* Menus that live in the app bar's More ▾ folder while a layout is on, so the bar stays on one row
     next to that layout's control bar. File, Edit, Layout, Tools and Help stay on the bar itself. */
  const APPBAR_FOLDED_MENUS = ['createMenuWrap', 'viewMenuWrap', 'optionsMenuWrap'];
  const appbarFoldMarkers = Object.create(null);

  const PT_MODES = [
    { id: 'shuffle', label: 'SHUFFLE', key: 'F1' },
    { id: 'slip',    label: 'SLIP',    key: 'F2' },
    { id: 'spot',    label: 'SPOT',    key: 'F3' },
    { id: 'grid',    label: 'GRID',    key: 'F4' },
  ];

  const PT_ICON_TOOLS = [
    { id: 'zoomer',   label: 'Zoomer',   icon: 'pt-zoom',   key: 'F5' },
    { id: 'trim',     label: 'Trim',     icon: 'pt-trim',   key: 'F6', inSmart: true },
    { id: 'selector', label: 'Selector', icon: 'pt-select', key: 'F7', inSmart: true },
    { id: 'grabber',  label: 'Grabber',  icon: 'pt-grab',   key: 'F8', inSmart: true },
    { id: 'scrubber', label: 'Scrubber', icon: 'pt-scrub',  key: 'F9' },
    { id: 'pencil',   label: 'Pencil',   icon: 'pencil',    key: 'F10' },
  ];

  const LOGIC_TOOLS = [
    { id: 'pointer',  label: 'Pointer',  glyph: '↖' },
    { id: 'pencil',   label: 'Pencil',   glyph: '✎' },
    { id: 'eraser',   label: 'Eraser',   glyph: '⌫' },
    { id: 'scissors', label: 'Scissors', glyph: '✂' },
    { id: 'marquee',  label: 'Marquee',  glyph: '✛' },
    { id: 'fade',     label: 'Fade',     glyph: '◢' },
    { id: 'zoom',     label: 'Zoom',     glyph: '⌕' },
  ];

  const LOGIC_DRAG_MODES = ['No Overlap', 'Overlap', 'X-Fade'];
  const PT_ZOOM_PRESETS = [12, 22, 38, 62, 96];
  const PT_NUDGE_VALUES = ['1 Bar', '1/4', '1/8', '1/16', '1/32', '10ms'];
  const FL_TOOLS = [
    { id: 'draw',   label: 'Draw (P)',   glyph: '✎' },
    { id: 'paint',  label: 'Paint (B)',  glyph: '▤' },
    { id: 'delete', label: 'Delete (D)', glyph: '✕' },
    { id: 'mute',   label: 'Mute (T)',   glyph: '⊘' },
    { id: 'slice',  label: 'Slice (C)',  glyph: '✂' },
    { id: 'select', label: 'Select (E)', glyph: '⬚' },
    { id: 'zoom',   label: 'Zoom (Z)',   glyph: '⌕' },
  ];
  const REAPER_RIPPLE_MODES = ['Off', 'Track', 'All'];

  const toolState = {
    ptMode: 'grid',
    ptTool: 'smart',
    ptKeyboardFocus: true,
    ptInsertionFollowsPlayback: false,
    ptTabToTransient: false,
    ptLinkTimelineEdit: true,
    ptZoomPreset: 2,
    ptNudgeVal: '1/16',
    logicMainTool: 'pointer',
    logicCmdTool: 'marquee',
    logicInspectorOpen: false,
    logicQuickHelp: false,
    logicTuner: false,
    logicDragMode: 'No Overlap',
    abletonDraw: false,
    abletonAuto: false,
    gbSmartControlsTab: 'track',
    gbSmartControlsView: 'controls',
    gbQuickHelp: false,
    gbTuner: false,
    flMode: 'song',
    flTool: 'draw',
    reaperRipple: 'Off',
    reaperAutoXfade: true,
    reaperLock: false,
  };

  let toolbarEl = null;
  let logicTracksBarEl = null;
  let logicInspectorEl = null;
  let gbSmartDeckEl = null;
  let notepadPopEl = null;
  let initialized = false;
  let popOrigParent = null;
  let popOrigNext = null;
  let lastMasterVolPct = 80;

  /* ── Crisp inline SVG vector icon library (explicit width & height on every <svg>) ── */
  const ICONS = {
    'rew-start': [
      ['rect', { x: '2.5', y: '3.2', width: '1.8', height: '9.6', rx: '0.5', fill: 'currentColor', stroke: 'none' }],
      ['path', { d: 'M13.2 3.4L5.6 8l7.6 4.6V3.4z', fill: 'currentColor', stroke: 'none' }],
    ],
    'rew': [
      ['path', { d: 'M8.2 3.8L2.2 8l6 4.2V3.8zm5.6 0L7.8 8l6 4.2V3.8z', fill: 'currentColor', stroke: 'none' }],
    ],
    'ffw': [
      ['path', { d: 'M2.2 3.8L8.2 8l-6 4.2V3.8zm5.6 0L13.8 8l-6 4.2V3.8z', fill: 'currentColor', stroke: 'none' }],
    ],
    'ffw-end': [
      ['path', { d: 'M2.8 3.4L10.4 8l-7.6 4.6V3.4z', fill: 'currentColor', stroke: 'none' }],
      ['rect', { x: '11.7', y: '3.2', width: '1.8', height: '9.6', rx: '0.5', fill: 'currentColor', stroke: 'none' }],
    ],
    'stop': [
      ['rect', { x: '3.5', y: '3.5', width: '9', height: '9', rx: '1', fill: 'currentColor', stroke: 'none' }],
    ],
    'play': [
      ['path', { d: 'M4 2.8v10.4L13.2 8 4 2.8z', fill: 'currentColor', stroke: 'none' }],
    ],
    'rec': [
      ['circle', { cx: '8', cy: '8', r: '4.6', fill: 'currentColor', stroke: 'none' }],
    ],
    'overdub': [
      ['path', { d: 'M8 3.2v9.6M3.2 8h9.6', 'stroke-width': '1.8' }],
    ],
    'loop': [
      ['path', { d: 'M3 9.5V7a2.2 2.2 0 0 1 2.2-2.2h6.8m-2-2 2 2-2 2M13 6.5V9a2.2 2.2 0 0 1-2.2 2.2H4m2 2-2-2 2-2' }],
    ],
    'metro-dots': [
      ['circle', { cx: '5.2', cy: '8', r: '2.6', fill: 'currentColor', stroke: 'none' }],
      ['circle', { cx: '11.2', cy: '8', r: '2.4', fill: 'none', 'stroke-width': '1.5' }],
    ],
    'metro': [
      ['path', { d: 'M4.5 13.5h7L9.3 2.8H6.7L4.5 13.5z' }],
      ['path', { d: 'M8 10.5l3.6-5.2' }],
    ],
    'follow': [
      ['path', { d: 'M2.8 4.2v7.6M6 8h7.2M10.2 5.2L13.2 8l-3 2.8' }],
    ],
    'auto-arm': [
      ['circle', { cx: '4.2', cy: '11.2', r: '2', fill: 'currentColor', stroke: 'none' }],
      ['circle', { cx: '11.8', cy: '4.8', r: '2', fill: 'currentColor', stroke: 'none' }],
      ['path', { d: 'M5.8 9.9l4.4-3.8', 'stroke-width': '1.5' }],
    ],
    'reenable': [
      ['path', { d: 'M12.5 9.8a4.2 4.2 0 0 0-4.2-4.2H4.2M6.4 3.2L3.8 5.6 6.4 8' }],
    ],
    'capture': [
      ['rect', { x: '2.8', y: '3.2', width: '10.4', height: '9.6', rx: '1.2', 'stroke-dasharray': '2.4 1.6' }],
      ['circle', { cx: '8', cy: '8', r: '1.7', fill: 'currentColor', stroke: 'none' }],
    ],
    'punch-in': [
      ['path', { d: 'M3.5 3.5h3v9h-3M9.5 8h4M11.2 5.8L9 8l2.2 2.2' }],
    ],
    'punch-out': [
      ['path', { d: 'M12.5 3.5h-3v9h3M2.5 8h4M4.8 5.8L7 8l-2.2 2.2' }],
    ],
    'pencil': [
      ['path', { d: 'M11.6 2.6l1.8 1.8-7.4 7.4-2.8.8.8-2.8 7.6-7.2z' }],
    ],
    'kbd': [
      ['rect', { x: '2', y: '4', width: '12', height: '8', rx: '1' }],
      ['path', { d: 'M5 4v4.5M8 4v4.5M11 4v4.5', 'stroke-width': '1.6' }],
    ],
    'arrange-view': [
      ['path', { d: 'M2.5 4.2h11M2.5 8h11M2.5 11.8h11', 'stroke-width': '1.6' }],
    ],
    'session-view': [
      ['path', { d: 'M4.2 2.5v11M8 2.5v11M11.8 2.5v11', 'stroke-width': '1.6' }],
    ],
    'fold': [
      ['path', { d: 'M3 5.5h10M3 10.5h10M6 3l2 2 2-2M6 13l2-2 2 2' }],
    ],
    'library': [
      ['rect', { x: '2.5', y: '2.8', width: '11', height: '10.4', rx: '1.4' }],
      ['path', { d: 'M2.5 7.2h11M6.2 5h3.6M6.2 10h3.6' }],
    ],
    'inspector': [
      ['circle', { cx: '8', cy: '8', r: '5.8' }],
      ['circle', { cx: '8', cy: '5.3', r: '0.8', fill: 'currentColor', stroke: 'none' }],
      ['path', { d: 'M8 7.4v3.8', 'stroke-width': '1.6' }],
    ],
    'quickhelp': [
      ['circle', { cx: '8', cy: '8', r: '5.8' }],
      ['path', { d: 'M6.4 6.2a1.7 1.7 0 0 1 3.2.7c0 1.1-1.6 1.3-1.6 2.4' }],
      ['circle', { cx: '8', cy: '11.4', r: '0.75', fill: 'currentColor', stroke: 'none' }],
    ],
    'smartctl': [
      ['circle', { cx: '8', cy: '8.4', r: '5.2' }],
      ['path', { d: 'M8 8.4l2.8-2.8', 'stroke-width': '1.6' }],
      ['path', { d: 'M4.4 4.4l.8.8M8 2.2v1M11.6 4.4l-.8.8' }],
    ],
    'mixer': [
      ['path', { d: 'M4 3v10M8 3v10M12 3v10' }],
      ['rect', { x: '2.7', y: '5.2', width: '2.6', height: '2', rx: '0.5', fill: 'currentColor', stroke: 'none' }],
      ['rect', { x: '6.7', y: '9', width: '2.6', height: '2', rx: '0.5', fill: 'currentColor', stroke: 'none' }],
      ['rect', { x: '10.7', y: '4.5', width: '2.6', height: '2', rx: '0.5', fill: 'currentColor', stroke: 'none' }],
    ],
    'scissors': [
      ['circle', { cx: '4.6', cy: '11.4', r: '1.8' }],
      ['circle', { cx: '4.6', cy: '4.6', r: '1.8' }],
      ['path', { d: 'M6.2 5.6L13 11.4M6.2 10.4L13 4.6' }],
    ],
    'replace': [
      ['path', { d: 'M3 4.2h10M3 11.8h10M5.5 6.2l5 3.6M10.5 6.2l-5 3.6' }],
    ],
    'tuner': [
      ['path', { d: 'M5.5 2.5v4.2a2.5 2.5 0 0 0 5 0V2.5M8 9.2v4.3' }],
    ],
    'solo': [
      ['path', { d: 'M10.8 5.2c-.5-.8-1.4-1.2-2.6-1.2-1.5 0-2.5.8-2.5 1.9 0 1 .7 1.5 2.3 1.9l.9.2c1.4.3 2.1.9 2.1 2 0 1.2-1.1 2-2.8 2-1.4 0-2.5-.5-3-1.4' }],
    ],
    'volume': [
      ['path', { d: 'M2.8 6.4h2.5l3.2-2.6v8.4L5.3 9.6H2.8V6.4z', fill: 'currentColor', stroke: 'none' }],
      ['path', { d: 'M10.8 5.6a3.4 3.4 0 0 1 0 4.8M12.6 4a5.6 5.6 0 0 1 0 8' }],
    ],
    'list': [
      ['path', { d: 'M5.5 4.5h8M5.5 8h8M5.5 11.5h8' }],
      ['circle', { cx: '3', cy: '4.5', r: '0.9', fill: 'currentColor', stroke: 'none' }],
      ['circle', { cx: '3', cy: '8', r: '0.9', fill: 'currentColor', stroke: 'none' }],
      ['circle', { cx: '3', cy: '11.5', r: '0.9', fill: 'currentColor', stroke: 'none' }],
    ],
    'notepad': [
      ['rect', { x: '3', y: '2.5', width: '10', height: '11', rx: '1.2' }],
      ['path', { d: 'M5.2 5.8h5.6M5.2 8.4h5.6M5.2 11h3.6' }],
    ],
    'loops': [
      ['path', { d: 'M5.2 11.4a3.4 3.4 0 1 1 2.8-5.3 3.4 3.4 0 1 1 2.8 5.3' }],
      ['circle', { cx: '8', cy: '8', r: '2.8' }],
    ],
    'browser': [
      ['path', { d: 'M2.5 4.2h4.2l1.4 1.5h5.4v6.8h-11V4.2z' }],
    ],
    'pt-zoom': [
      ['circle', { cx: '7', cy: '7', r: '4.2' }],
      ['path', { d: 'M10.2 10.2L13.6 13.6', 'stroke-width': '1.6' }],
    ],
    'pt-trim': [
      ['path', { d: 'M9.5 3H6.2v10h3.3M3 8h3.2', 'stroke-width': '1.6' }],
    ],
    'pt-select': [
      ['path', { d: 'M5.5 3h5M8 3v10M5.5 13h5', 'stroke-width': '1.5' }],
    ],
    'pt-grab': [
      ['path', { d: 'M6 7.5V4.2a.9.9 0 0 1 1.8 0V7M7.8 7V3.6a.9.9 0 0 1 1.8 0V7M9.6 7V4.6a.9.9 0 0 1 1.8 0V9.2c0 2.1-1.3 3.6-3.4 3.6H7.2c-1.5 0-2.5-.9-3.1-2.2l-1-2a.9.9 0 0 1 1.5-.9L6 9' }],
    ],
    'pt-scrub': [
      ['path', { d: 'M5.5 5.5l2.5-2v9l-2.5-2H3.5v-5h2z', fill: 'currentColor', stroke: 'none' }],
      ['path', { d: 'M10.5 8h3M11.8 6.2L13.6 8l-1.8 1.8' }],
    ],
    'pt-tab-trans': [
      ['path', { d: 'M2.5 8h2.2l1.5-4.5 1.8 9 1.6-4.5h3.8M11.5 6l2 2-2 2' }],
    ],
    'pt-link-tl': [
      ['path', { d: 'M6.5 9.5l3-3M5 11a2.2 2.2 0 0 1 0-3.1l1.5-1.5M11 5a2.2 2.2 0 0 1 0 3.1L9.5 9.6' }],
    ],
    'zoom-out': [
      ['path', { d: 'M9.5 4.2L5.5 8l4 3.8', 'stroke-width': '1.6' }],
    ],
    'zoom-in': [
      ['path', { d: 'M6.5 4.2L10.5 8l-4 3.8', 'stroke-width': '1.6' }],
    ],
    'tools-menu': [
      ['path', { d: 'M3.5 3.5l4.2 9.2 1.6-3.4 3.4-1.6-9.2-4.2z' }],
    ],
  };

  function makeSvg(name, size) {
    const px = size || 14;
    const shapes = ICONS[name];
    const mk = (tag) => (typeof document !== 'undefined' && typeof document.createElementNS === 'function'
      ? document.createElementNS(SVG_NS, tag)
      : document.createElement(tag));
    const svg = mk('svg');
    svg.setAttribute('class', 'emu-ico');
    svg.setAttribute('width', String(px));
    svg.setAttribute('height', String(px));
    svg.setAttribute('viewBox', '0 0 16 16');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '1.4');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    if (Array.isArray(shapes)) {
      shapes.forEach((sh) => {
        const node = mk(sh[0]);
        const attrs = sh[1] || {};
        Object.keys(attrs).forEach((k) => {
          if (attrs[k] != null) node.setAttribute(k, String(attrs[k]));
        });
        svg.appendChild(node);
      });
    }
    return svg;
  }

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
    if (readStorage(PREV_WORKSPACE_KEY) == null) {
      const appEl = query('#app');
      if (appEl && appEl.classList) {
        const ws = {
          browserMin: appEl.classList.contains('browser-min'),
          bottomMin: appEl.classList.contains('bottom-min'),
          dockMin: appEl.classList.contains('dock-min'),
          bottomTab: (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices',
        };
        try { writeStorage(PREV_WORKSPACE_KEY, JSON.stringify(ws)); } catch (_) {}
      }
    }
  }

  /* Theme and Accent picks made while a layout preset is on are not visible (the preset keeps its DAW's own
     colors), so they are what HypnoDAW Native must show when the user switches back: replace the theme / accent
     saved when the preset was turned on. Called by themes.js for every pick the user makes. */
  function rememberThemeChoice(theme, scheme) {
    if (isDefault()) return false;
    if (theme) writeStorage(PREV_THEME_KEY, theme);
    if (scheme) writeStorage(PREV_SCHEME_KEY, scheme);
    return true;
  }

  function currentLayoutMode() {
    if (HX.layoutMode && typeof HX.layoutMode.get === 'function') {
      try { return HX.layoutMode.get(); } catch (_) {}
    }
    const docEl = getDocEl();
    return (docEl && docEl.dataset && docEl.dataset.layoutMode) || 'advanced';
  }

  /* The panels a layout preset opens. Switching to a preset and reloading with that preset saved both use
     this, so they always leave the exact same panels. Simple Mode wins over the preset: Library and the
     Devices rack stay folded and the Assistant stays open, exactly as Simple Mode itself boots. */
  function workspaceFor(emuId, layoutMode) {
    const base = DEFAULT_WORKSPACES[emuId];
    if (!base) return null;
    const ws = Object.assign({}, base);
    if ((layoutMode || currentLayoutMode()) === 'simple') {
      ws.browserOpen = false;
      ws.bottomOpen = false;
      ws.dockOpen = true;
    }
    return ws;
  }

  function applyWorkspaceDefaults(emuId) {
    const cfg = workspaceFor(emuId);
    if (!cfg) return;
    const appEl = query('#app');
    const curView = HX.S && HX.S.ui ? HX.S.ui.view : '';
    if (appEl && appEl.classList && curView !== 'modular' && curView !== 'controller') {   /* full-screen views keep their own panels */
      appEl.classList.toggle('browser-min', !cfg.browserOpen);
      appEl.classList.toggle('bottom-min', !cfg.bottomOpen);
      appEl.classList.toggle('dock-min', !cfg.dockOpen);
    }
    if (HX.S && HX.S.ui) {
      HX.S.ui.bottomOpen = !!cfg.bottomOpen;
      if (cfg.bottomTab) HX.S.ui.bottom = cfg.bottomTab;
    }
    if (cfg.bottomOpen && cfg.bottomTab) {
      const tabBtn = query('#bottom [data-b="' + cfg.bottomTab + '"]');
      if (tabBtn && typeof tabBtn.click === 'function') {
        try { tabBtn.click(); } catch (_) {}
      }
      if (typeof HX.flushDevicesIfVisible === 'function') {
        try { HX.flushDevicesIfVisible(); } catch (_) {}
      }
    }
    toolState.logicInspectorOpen = (emuId === 'logic') && !!cfg.logicInspector;
    if (typeof HX.syncPanelToggles === 'function') {
      try { HX.syncPanelToggles(); } catch (_) {}
    }
    if (typeof HX.reflowToolbars === 'function') {
      try { HX.reflowToolbars(); } catch (_) {}
    }
  }

  function restorePreviousState() {
    const prevKeymap = readStorage(PREV_KEYMAP_KEY);
    const prevTheme = readStorage(PREV_THEME_KEY);
    const prevScheme = readStorage(PREV_SCHEME_KEY);
    const prevWsRaw = readStorage(PREV_WORKSPACE_KEY);

    if (prevKeymap && typeof HX.setKeymap === 'function') {
      HX.setKeymap(prevKeymap);
    }
    if (prevTheme && HX.themes && typeof HX.themes.setTheme === 'function') {
      HX.themes.setTheme(prevTheme);
    }
    if (prevScheme && HX.themes && typeof HX.themes.setScheme === 'function') {
      HX.themes.setScheme(prevScheme);
    }
    if (prevWsRaw) {
      try {
        const ws = JSON.parse(prevWsRaw);
        const appEl = query('#app');
        if (appEl && appEl.classList && ws && typeof ws === 'object') {
          if (typeof ws.browserMin === 'boolean') appEl.classList.toggle('browser-min', ws.browserMin);
          if (typeof ws.bottomMin === 'boolean') appEl.classList.toggle('bottom-min', ws.bottomMin);
          if (typeof ws.dockMin === 'boolean') appEl.classList.toggle('dock-min', ws.dockMin);
        }
        if (HX.S && HX.S.ui) {
          if (typeof ws.bottomMin === 'boolean') HX.S.ui.bottomOpen = !ws.bottomMin;
          if (ws.bottomTab) HX.S.ui.bottom = ws.bottomTab;
        }
        if (typeof HX.syncPanelToggles === 'function') HX.syncPanelToggles();
        if (typeof HX.flushDevicesIfVisible === 'function') HX.flushDevicesIfVisible();
      } catch (_) {}
    }

    removeStorage(PREV_THEME_KEY);
    removeStorage(PREV_SCHEME_KEY);
    removeStorage(PREV_KEYMAP_KEY);
    removeStorage(PREV_WORKSPACE_KEY);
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

  function setTextIfChanged(el, txt) {
    if (el && el.textContent !== txt) el.textContent = txt;
  }

  function setBtnState(el, on) {
    if (!el) return;
    const b = !!on;
    el.classList.toggle('on', b);
    el.setAttribute('aria-pressed', String(b));
  }

  function getBeatsPerBar() {
    const sess = HX.S && HX.S.session;
    const m = sess && (Array.isArray(sess.meter) ? sess.meter : (Array.isArray(sess.sig) ? sess.sig : (Array.isArray(sess.ts) ? sess.ts : null)));
    return (m && Number(m[0]) > 0) ? Number(m[0]) : 4;
  }

  function stepPlayheadBars(deltaBars) {
    const curBeat = (HX.T && typeof HX.T.beat === 'number') ? HX.T.beat : 0;
    const nextBeat = HX.barOf && HX.barStart
      ? HX.barStart(HX.barOf(curBeat) + deltaBars)
      : Math.max(0, Math.round((curBeat + deltaBars * getBeatsPerBar()) * 4) / 4);
    if (typeof HX.seek === 'function') HX.seek(nextBeat);
    else if (HX.T) {
      HX.T.beat = nextBeat;
      if (typeof HX.emit === 'function') HX.emit('pos', nextBeat);
    }
  }

  function dbToVolPct(db) {
    if (typeof db !== 'number' || !isFinite(db)) return 80;
    if (db <= -59.5) return 0;
    return Math.round(Math.max(0, Math.min(100, ((db + 48) / 54) * 100)));
  }

  function setMasterVolumePct(pct) {
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    lastMasterVolPct = clamped;
    const db = clamped <= 0 ? -60 : Math.round((-48 + (clamped / 100) * 54) * 10) / 10;
    const m = HX.S && HX.S.session && HX.S.session.master;
    if (m) {
      m.faderDb = db;
      if (typeof HX.live === 'function') {
        HX.live({ trackId: m.id, param: 'fader' }, db);
      } else if (typeof HX.emit === 'function') {
        HX.emit('session-light');
      }
    }
  }

  function openEmuInlineEdit(hostBtn, valEl, initialVal, onCommit) {
    if (!hostBtn || !valEl || (hostBtn.classList && hostBtn.classList.contains('editing'))) return;
    if (typeof document === 'undefined' || !document || typeof document.createElement !== 'function') return;
    hostBtn.classList.add('editing');
    const inp = createEl('input', {
      type: 'text',
      className: 'emu-inline-input num',
      value: String(initialVal || ''),
      spellcheck: 'false',
      autocomplete: 'off',
      'aria-label': hostBtn.title || 'Edit value',
    });
    const prevDisplay = valEl.style ? valEl.style.display : '';
    if (valEl.style) valEl.style.display = 'none';
    hostBtn.insertBefore(inp, valEl);
    if (typeof inp.focus === 'function') inp.focus();
    if (typeof inp.select === 'function') inp.select();
    let done = false;
    const finish = (commit) => {
      if (done) return;
      done = true;
      const val = String(inp.value || '').trim();
      if (inp.parentNode) inp.parentNode.removeChild(inp);
      if (valEl.style) valEl.style.display = prevDisplay;
      hostBtn.classList.remove('editing');
      if (commit && val && val !== String(initialVal || '').trim()) {
        onCommit(val);
        syncToolbarState();
      }
    };
    inp.addEventListener('click', (e) => e.stopPropagation());
    inp.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') { e.preventDefault(); finish(true); }
      else if (e.key === 'Escape') { e.preventDefault(); finish(false); }
    });
    inp.addEventListener('blur', () => finish(true));
  }

  function editEmuTempo(hostBtn, valEl) {
    if (HX.tempo && typeof HX.tempo.canEditTempo === 'function' && !HX.tempo.canEditTempo()) {
      if (typeof HX.toast === 'function') HX.toast('Tempo editing is not yet available in Studio.', 3200);
      return;
    }
    const curBpm = (HX.S && HX.S.session && typeof HX.S.session.tempo === 'number')
      ? HX.S.session.tempo.toFixed(2)
      : getTempoText();
    openEmuInlineEdit(hostBtn, valEl, curBpm, (val) => {
      if (HX.tempo && typeof HX.tempo.setBpm === 'function') {
        HX.tempo.setBpm(val);
      } else {
        const n = parseFloat(val);
        if (isFinite(n) && n >= 20 && n <= 999 && HX.S && HX.S.session) {
          HX.S.session.tempo = n;
          if (typeof HX.emit === 'function') HX.emit('session-light');
        }
      }
    });
  }

  function editEmuMeter(hostBtn, valEl) {
    if (HX.tempo && typeof HX.tempo.canEditMeter === 'function' && !HX.tempo.canEditMeter()) {
      if (typeof HX.toast === 'function') HX.toast('Time signature editing is not yet available in Studio.', 3200);
      return;
    }
    openEmuInlineEdit(hostBtn, valEl, getTimeSigText(), (val) => {
      if (HX.tempo && typeof HX.tempo.setMeter === 'function') {
        HX.tempo.setMeter(val);
      } else {
        const m = String(val).match(/^(\d+)\s*\/\s*(\d+)$/);
        if (m && HX.S && HX.S.session) {
          HX.S.session.meter = [parseInt(m[1], 10), parseInt(m[2], 10)];
          if (typeof HX.emit === 'function') HX.emit('session-light');
        }
      }
    });
  }

  function openEmuSongKeyPop(anchorBtn) {
    const pop = query('#songKeyPop');
    if (!pop) {
      const sigEl = anchorBtn && anchorBtn.querySelector ? anchorBtn.querySelector('.emu-lcd-val') : null;
      if (anchorBtn && sigEl) editEmuMeter(anchorBtn, sigEl);
      return;
    }
    const wasOpen = !pop.hidden;
    if (wasOpen) {
      pop.hidden = true;
      return;
    }
    pop.hidden = false;
    if (anchorBtn && typeof anchorBtn.getBoundingClientRect === 'function') {
      const r = anchorBtn.getBoundingClientRect();
      const vw = (typeof rootWin.innerWidth === 'number' && rootWin.innerWidth) || 1280;
      const vh = (typeof rootWin.innerHeight === 'number' && rootWin.innerHeight) || 800;
      pop.style.position = 'fixed';
      pop.style.right = 'auto';
      pop.style.bottom = 'auto';
      const pr = typeof pop.getBoundingClientRect === 'function' ? pop.getBoundingClientRect() : { width: 260, height: 220 };
      const pw = pr.width || 260;
      const ph = pr.height || 220;
      let left = Math.round(r.left);
      if (left + pw > vw - 12) left = Math.max(12, Math.round(r.right - pw));
      if (left < 12) left = 12;
      let top = Math.round(r.bottom + 4);
      if (top + ph > vh - 12) top = Math.max(12, Math.round(r.top - ph - 4));
      pop.style.left = left + 'px';
      pop.style.top = top + 'px';
      pop.style.zIndex = '240';
    }
  }

  function isBottomOpen() {
    const togDev = query('#togDevices');
    const appEl = query('#app');
    if (HX.S && HX.S.ui && typeof HX.S.ui.bottomOpen === 'boolean') return !!HX.S.ui.bottomOpen;
    if (togDev && togDev.classList && togDev.classList.contains('on')) return true;
    return !!(appEl && appEl.classList && !appEl.classList.contains('bottom-min') && !togDev);
  }

  function toggleBottomTab(tabName) {
    const bottomClosed = !isBottomOpen();
    const curTab = (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices';
    if (!bottomClosed && curTab === tabName) {
      if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
      else clickEl('#togDevices');
      syncToolbarState();
      return;
    }
    if (HX.S && HX.S.ui) HX.S.ui.bottom = tabName;
    if (bottomClosed) {
      if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
      else clickEl('#togDevices');
    }
    const tabBtn = query('#bottom [data-b="' + tabName + '"]');
    if (tabBtn && typeof tabBtn.click === 'function') tabBtn.click();
    else if (typeof HX.emit === 'function') HX.emit('select');
    syncToolbarState();
  }

  function parseBBT() {
    const bbtEl = query('#posBBT');
    if (bbtEl && bbtEl.textContent) {
      const m = bbtEl.textContent.trim().match(/(\d+)\s*[.|:]\s*(\d+)\s*[.|:]\s*(\d+)/);
      if (m) {
        return {
          bar: parseInt(m[1], 10) || 1,
          beat: parseInt(m[2], 10) || 1,
          sub: parseInt(m[3], 10) || 1,
          raw: bbtEl.textContent.trim(),
        };
      }
    }
    const totalBeats = (HX.T && typeof HX.T.beat === 'number' && isFinite(HX.T.beat)) ? Math.max(0, HX.T.beat) : 0;
    const bpb = getBeatsPerBar();
    const bar = Math.floor(totalBeats / bpb) + 1;
    const remBeat = totalBeats % bpb;
    const beat = Math.floor(remBeat) + 1;
    const sub = Math.floor((remBeat - Math.floor(remBeat)) * 4) + 1;
    return { bar, beat, sub, raw: bar + '. ' + beat + '. ' + sub };
  }

  function getTempoText() {
    const sess = HX.S && HX.S.session;
    if (sess && typeof sess.tempo === 'number' && isFinite(sess.tempo)) return sess.tempo.toFixed(2);
    const tEl = query('#tempo');
    if (tEl && tEl.textContent && tEl.textContent.trim()) return tEl.textContent.trim();
    const bpm = sess && typeof sess.bpm === 'number' ? sess.bpm : 92;
    return bpm.toFixed(2);
  }

  function getTimeSigText() {
    const sess = HX.S && HX.S.session;
    const m = sess && (Array.isArray(sess.meter) ? sess.meter : (Array.isArray(sess.sig) ? sess.sig : (Array.isArray(sess.ts) ? sess.ts : null)));
    if (m && m.length >= 2) return m[0] + '/' + m[1];
    const tsEl = query('#timeSig');
    if (tsEl && tsEl.textContent && tsEl.textContent.trim()) {
      return tsEl.textContent.trim().replace(/\s*\/\s*/g, '/');
    }
    return '4/4';
  }

  function getKeyText() {
    const kEl = query('#songKeyLabel');
    if (kEl && kEl.textContent && kEl.textContent.trim()) {
      return kEl.textContent.trim().replace(/Minor/i, 'min').replace(/Major/i, 'maj');
    }
    return 'C maj';
  }

  function getCpuText() {
    const cEl = query('#cpuPct');
    if (cEl && cEl.textContent && cEl.textContent.trim()) return cEl.textContent.trim();
    return '0%';
  }

  function formatPtBeats(beats, isDuration) {
    const b = (typeof beats === 'number' && isFinite(beats)) ? Math.max(0, beats) : 0;
    if (!isDuration && HX.grid && typeof HX.grid.where === 'function') {
      const at = HX.grid.where(b);
      return at.bar + '|' + at.beat + '|' + String(Math.min(959, Math.round(at.part * 960))).padStart(3, '0');
    }
    const bpb = getBeatsPerBar();
    const wholeBeats = Math.floor(b);
    const frac = b - wholeBeats;
    const ticks = String(Math.min(959, Math.max(0, Math.round(frac * 960)))).padStart(3, '0');
    if (isDuration) {
      const bars = Math.floor(wholeBeats / bpb);
      const remBeats = wholeBeats % bpb;
      return bars + '|' + remBeats + '|' + ticks;
    }
    const bar = Math.floor(wholeBeats / bpb) + 1;
    const beat = (wholeBeats % bpb) + 1;
    return bar + '|' + beat + '|' + ticks;
  }

  let _counterEls = null;
  function getCounterEls() {
    if (_counterEls && _counterEls.bar === toolbarEl) return _counterEls;
    _counterEls = {
      bar: toolbarEl,
      posTime: query('#posTime'),
      ptMain: query('#ptCounterMain'),
      ptSub: query('#ptCounterSub'),
      ptSelStart: query('#ptSelStart'),
      ptSelEnd: query('#ptSelEnd'),
      ptSelLen: query('#ptSelLen'),
      ablPos: query('#ablPos'),
      ablBpm: query('#ablBpm'),
      ablBpmVal: query('#ablBpmVal'),
      ablTimeSig: query('#ablTimeSig'),
      ablTimeSigVal: query('#ablTimeSigVal'),
      ablCpu: query('#ablCpu'),
      logicBar: query('#logicLcdBar'),
      logicBeat: query('#logicLcdBeat'),
      logicDiv: query('#logicLcdDiv'),
      logicTick: query('#logicLcdTick'),
      logicTempo: query('#logicLcdTempo'),
      logicSig: query('#logicLcdSig'),
      logicKey: query('#logicLcdKey'),
      gbBar: query('#gbLcdBar'),
      gbBeat: query('#gbLcdBeat'),
      gbTempo: query('#gbLcdTempo'),
      gbSig: query('#gbLcdSig'),
      gbKey: query('#gbLcdKey'),
      flPos: query('#flPos'),
      flTempo: query('#flTempo'),
      flTempoVal: query('#flTempoVal'),
      flCpu: query('#flCpu'),
      rprPos: query('#reaperPos'),
      rprBpm: query('#reaperBpm'),
      rprBpmVal: query('#reaperBpmVal'),
      rprSig: query('#reaperSig'),
      rprSigVal: query('#reaperSigVal'),
    };
    return _counterEls;
  }

  function syncPtCounters() {
    if (typeof document !== 'undefined' && document.hidden) return;
    const cur = get();
    const els = getCounterEls();
    const bbt = parseBBT();
    const timeEl = els.posTime || query('#posTime');
    const timeTxt = (timeEl && timeEl.textContent && timeEl.textContent.trim()) || '0:00.000';

    if (cur === 'pt') {
      const mainEl = els.ptMain || query('#ptCounterMain');
      const subEl = els.ptSub || query('#ptCounterSub');
      const ticks = String(Math.max(0, (bbt.sub - 1) * 240)).padStart(3, '0');
      const curBbt = bbt.bar + '|' + bbt.beat + '|' + ticks;
      setTextIfChanged(mainEl, curBbt);
      setTextIfChanged(subEl, timeTxt);

      const selStartEl = els.ptSelStart || query('#ptSelStart');
      const selEndEl = els.ptSelEnd || query('#ptSelEnd');
      const selLenEl = els.ptSelLen || query('#ptSelLen');
      if (selStartEl || selEndEl || selLenEl) {
        const ts = HX.S && HX.S.ui && HX.S.ui.timeSel;
        if (ts && typeof ts.start === 'number' && typeof ts.end === 'number' && ts.end > ts.start + 1e-6) {
          setTextIfChanged(selStartEl, formatPtBeats(ts.start, false));
          setTextIfChanged(selEndEl, formatPtBeats(ts.end, false));
          setTextIfChanged(selLenEl, formatPtBeats(ts.end - ts.start, true));
        } else {
          const curBeat = (HX.T && typeof HX.T.beat === 'number' && isFinite(HX.T.beat)) ? Math.max(0, HX.T.beat) : null;
          const posTxt = curBeat != null ? formatPtBeats(curBeat, false) : curBbt;
          setTextIfChanged(selStartEl, posTxt);
          setTextIfChanged(selEndEl, posTxt);
          setTextIfChanged(selLenEl, '0|0|000');
        }
      }
    }

    if (cur === 'ableton') {
      setTextIfChanged(els.ablPos || query('#ablPos'), bbt.bar + '.' + bbt.beat + '.' + bbt.sub);
      const ablBpmBtn = els.ablBpm || query('#ablBpm');
      if (!ablBpmBtn || !ablBpmBtn.classList.contains('editing')) {
        setTextIfChanged(els.ablBpmVal || query('#ablBpmVal') || ablBpmBtn, getTempoText());
      }
      const ablTsBtn = els.ablTimeSig || query('#ablTimeSig');
      if (!ablTsBtn || !ablTsBtn.classList.contains('editing')) {
        setTextIfChanged(els.ablTimeSigVal || query('#ablTimeSigVal') || ablTsBtn, getTimeSigText());
      }
      setTextIfChanged(els.ablCpu || query('#ablCpu'), getCpuText());
    } else if (cur === 'logic') {
      const ticks = String(Math.max(0, (bbt.sub - 1) * 60)).padStart(3, '0');
      setTextIfChanged(els.logicBar || query('#logicLcdBar'), String(bbt.bar));
      setTextIfChanged(els.logicBeat || query('#logicLcdBeat'), String(bbt.beat));
      setTextIfChanged(els.logicDiv || query('#logicLcdDiv'), String(bbt.sub));
      setTextIfChanged(els.logicTick || query('#logicLcdTick'), ticks);
      setTextIfChanged(els.logicTempo || query('#logicLcdTempo'), getTempoText());
      setTextIfChanged(els.logicSig || query('#logicLcdSig'), getTimeSigText());
      setTextIfChanged(els.logicKey || query('#logicLcdKey'), getKeyText());
    } else if (cur === 'gb') {
      setTextIfChanged(els.gbBar || query('#gbLcdBar'), String(bbt.bar).padStart(3, '0'));
      setTextIfChanged(els.gbBeat || query('#gbLcdBeat'), String(bbt.beat));
      setTextIfChanged(els.gbTempo || query('#gbLcdTempo'), String(Math.round(parseFloat(getTempoText()) || 92)));
      setTextIfChanged(els.gbSig || query('#gbLcdSig'), getTimeSigText());
      setTextIfChanged(els.gbKey || query('#gbLcdKey'), getKeyText());
    } else if (cur === 'fl') {
      const sub2 = String(Math.max(0, (bbt.sub - 1) * 24)).padStart(2, '0');
      setTextIfChanged(els.flPos || query('#flPos'), bbt.bar + ':' + String(bbt.beat).padStart(2, '0') + ':' + sub2);
      const flBpmBtn = els.flTempo || query('#flTempo');
      if (!flBpmBtn || !flBpmBtn.classList.contains('editing')) {
        setTextIfChanged(els.flTempoVal || query('#flTempoVal') || flBpmBtn, getTempoText());
      }
      setTextIfChanged(els.flCpu || query('#flCpu'), getCpuText());
    } else if (cur === 'reaper') {
      const sub2 = String(Math.max(0, (bbt.sub - 1) * 25)).padStart(2, '0');
      setTextIfChanged(els.rprPos || query('#reaperPos'), bbt.bar + '.' + bbt.beat + '.' + sub2);
      const rprBpmBtn = els.rprBpm || query('#reaperBpm');
      if (!rprBpmBtn || !rprBpmBtn.classList.contains('editing')) {
        setTextIfChanged(els.rprBpmVal || query('#reaperBpmVal') || rprBpmBtn, getTempoText() + ' BPM');
      }
      const rprSigBtn = els.rprSig || query('#reaperSig');
      if (!rprSigBtn || !rprSigBtn.classList.contains('editing')) {
        setTextIfChanged(els.rprSigVal || query('#reaperSigVal') || rprSigBtn, getTimeSigText());
      }
    }
  }

  function toggleCountIn() {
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

  function toggleGbCountIn() {
    toggleCountIn();
  }

  function openBrowserCategory(pattern, fallbackLabel) {
    const appEl = query('#app');
    const brClosed = !!(appEl && appEl.classList && appEl.classList.contains('browser-min'));
    if (brClosed) {
      if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
    }
    const tabs = queryAll('#brTabs button, .br-tabs button, #browser [data-tab], #browser [data-cat]');
    const match = tabs.find((b) => pattern.test(String((b.dataset && (b.dataset.tab || b.dataset.cat)) || b.textContent || '')));
    if (match && typeof match.click === 'function') {
      match.click();
    }
    if (fallbackLabel && typeof HX.toast === 'function') HX.toast(fallbackLabel);
    syncToolbarState();
  }

  function toggleEmuTuner(stateKey) {
    const next = !toolState[stateKey];
    setToolState({ [stateKey]: next });
    if (next) {
      const bottomClosed = !isBottomOpen();
      if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
      if (bottomClosed) {
        if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
        else clickEl('#togDevices');
      }
      const cards = queryAll('#chain .dev');
      const tunerCard = cards.find((c) => /tuner/i.test(c.textContent || ''));
      if (tunerCard && typeof tunerCard.scrollIntoView === 'function') {
        tunerCard.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
      }
      if (typeof HX.toast === 'function') HX.toast('Tuner: On — play a note to check pitch');
    } else if (typeof HX.toast === 'function') {
      HX.toast('Tuner: Off');
    }
    syncToolbarState();
  }

  function closeEmuNotepad() {
    if (notepadPopEl) notepadPopEl.hidden = true;
  }

  function toggleEmuNotepad(anchorBtn, titleText) {
    if (typeof document === 'undefined' || !document.body) return;
    if (!notepadPopEl) {
      const ta = createEl('textarea', {
        id: 'emuNotepadText',
        className: 'emu-notepad-ta',
        placeholder: 'Session notes, chords, lyrics, mix reminders…',
        'aria-label': 'Session Notepad',
        onInput: (ev) => {
          const sessName = (HX.S && HX.S.session && HX.S.session.name) || 'default';
          writeStorage('hx_notepad_' + sessName, ev.target.value || '');
        },
      });
      const closeBtn = createEl('button', {
        type: 'button',
        className: 'emu-btn',
        textContent: 'Done',
        onClick: closeEmuNotepad,
      });
      notepadPopEl = createEl('div', {
        id: 'emuNotepadPop',
        className: 'emu-notepad-pop',
        role: 'dialog',
        'aria-label': 'Session Notepad',
        hidden: true,
      }, [
        createEl('div', { className: 'emu-notepad-hdr' }, [
          createEl('span', { id: 'emuNotepadTitle', textContent: titleText || 'Note Pad' }),
          closeBtn,
        ]),
        ta,
      ]);
      document.body.appendChild(notepadPopEl);
    }
    const wasOpen = !notepadPopEl.hidden;
    if (wasOpen) {
      closeEmuNotepad();
      return;
    }
    const sessName = (HX.S && HX.S.session && HX.S.session.name) || 'default';
    const ta = notepadPopEl.querySelector('#emuNotepadText');
    const titleEl = notepadPopEl.querySelector('#emuNotepadTitle');
    if (titleEl) titleEl.textContent = (titleText || 'Note Pad') + ' · ' + sessName;
    if (ta) ta.value = readStorage('hx_notepad_' + sessName) || '';
    notepadPopEl.hidden = false;
    if (anchorBtn && typeof anchorBtn.getBoundingClientRect === 'function') {
      const r = anchorBtn.getBoundingClientRect();
      const vw = (typeof rootWin.innerWidth === 'number' && rootWin.innerWidth) || 1280;
      const left = Math.max(12, Math.min(vw - 292, Math.round(r.right - 280)));
      notepadPopEl.style.left = left + 'px';
      notepadPopEl.style.top = Math.round(r.bottom + 6) + 'px';
    }
    if (ta && typeof ta.focus === 'function') ta.focus();
  }

  function cyclePtGrid() {
    const divSel = query('#gridDivSel');
    if (divSel && divSel.options && divSel.options.length > 0) {
      const nextIdx = (divSel.selectedIndex + 1) % divSel.options.length;
      divSel.selectedIndex = nextIdx;
      if (typeof divSel.dispatchEvent === 'function' && typeof Event === 'function') {
        divSel.dispatchEvent(new Event('change', { bubbles: true }));
      }
      syncToolbarState();
      return;
    }
    const opts = ['1 Bar', '1/2', '1/4', '1/8', '1/16', '1/32'];
    const el = query('#ptGridVal');
    const cur = el ? String(el.textContent || '1/16').trim() : '1/16';
    const next = opts[(opts.indexOf(cur) + 1) % opts.length];
    setTextIfChanged(el, next);
  }

  function cyclePtNudge() {
    const idx = PT_NUDGE_VALUES.indexOf(toolState.ptNudgeVal);
    const next = PT_NUDGE_VALUES[(idx + 1) % PT_NUDGE_VALUES.length];
    setToolState({ ptNudgeVal: next });
    setTextIfChanged(query('#ptNudgeVal'), next);
    if (typeof HX.toast === 'function') HX.toast('Nudge: ' + next);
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

  function mkIconBtn(id, iconName, title, cls, onClick, extraAttrs) {
    return createEl('button', Object.assign({
      type: 'button',
      id,
      className: 'emu-btn emu-icon-btn' + (cls ? ' ' + cls : ''),
      'aria-label': title,
      'aria-pressed': 'false',
      title,
      onClick,
    }, extraAttrs || {}), [makeSvg(iconName, 14)]);
  }

  /* ── 1. Ableton Live 12 Control Bar ── */
  function buildAbletonSection() {
    const btnLink = createEl('button', {
      type: 'button',
      id: 'btnAblLink',
      className: 'emu-btn emu-abl-btn emu-abl-txt',
      'aria-pressed': 'false',
      title: 'Ableton Link',
      textContent: 'Link',
      onClick: () => { clickEl('#btnLink'); syncToolbarState(); },
    });

    const btnTap = createEl('button', {
      type: 'button',
      id: 'btnAblTap',
      className: 'emu-btn emu-abl-btn emu-abl-txt',
      title: 'Tap Tempo',
      textContent: 'Tap',
      onClick: () => { clickEl('#btnTap'); syncToolbarState(); },
    });

    const bpmValSpan = createEl('span', { id: 'ablBpmVal', textContent: getTempoText() });
    const bpmBtn = createEl('button', {
      type: 'button',
      id: 'ablBpm',
      className: 'emu-abl-num num',
      title: 'Tempo (BPM) — click to edit',
      onClick: () => editEmuTempo(bpmBtn, bpmValSpan),
    }, [bpmValSpan]);

    const tsValSpan = createEl('span', { id: 'ablTimeSigVal', textContent: getTimeSigText() });
    const tsBtn = createEl('button', {
      type: 'button',
      id: 'ablTimeSig',
      className: 'emu-abl-num num',
      title: 'Time Signature — click to edit',
      onClick: () => editEmuMeter(tsBtn, tsValSpan),
    }, [tsValSpan]);

    const btnMetro = mkIconBtn('btnAblMetro', 'metro-dots', 'Metronome', 'emu-abl-btn', () => {
      if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro();
      syncToolbarState();
    });

    const quantSel = createEl('select', {
      id: 'ablQuant',
      className: 'emu-select emu-abl-quant',
      'aria-label': 'Global Quantization',
      title: 'Global Launch Quantization',
      onChange: (ev) => {
        const gq = query('#globalQuant');
        if (gq) {
          gq.value = ev.target.value;
          if (typeof gq.dispatchEvent === 'function' && typeof Event === 'function') {
            gq.dispatchEvent(new Event('change', { bubbles: true }));
          }
        }
      },
    }, ['None', '8 Bars', '4 Bars', '2 Bars', '1 Bar', '1/2', '1/4', '1/8', '1/16'].map((q) =>
      createEl('option', { value: q, textContent: q })
    ));
    quantSel.value = '1 Bar';

    const btnFollow = mkIconBtn('btnAblFollow', 'follow', 'Follow Playhead', 'emu-abl-btn', () => {
      if (!clickEl('#btnFollow') && HX.arrange && typeof HX.arrange.toggleFollow === 'function') {
        HX.arrange.toggleFollow();
      }
      syncToolbarState();
    });

    const posReadout = createEl('span', {
      id: 'ablPos',
      className: 'emu-abl-pos num',
      title: 'Arrangement Position (Bars.Beats.Sixteenths)',
      textContent: '1.1.1',
    });

    const btnPlay = mkIconBtn('btnAblPlay', 'play', 'Play / Pause', 'emu-abl-btn emu-tr-play', () => {
      if (!clickEl('#btnPlay') && typeof HX.toggle === 'function') HX.toggle();
      syncToolbarState();
    });
    const btnStop = mkIconBtn('btnAblStop', 'stop', 'Stop', 'emu-abl-btn', () => {
      if (!clickEl('#btnStop') && typeof HX.stop === 'function') HX.stop();
      syncToolbarState();
    });
    const btnRec = mkIconBtn('btnAblRec', 'rec', 'Arrangement Record', 'emu-abl-btn emu-tr-rec', () => {
      if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec();
      syncToolbarState();
    });
    const btnOverdub = mkIconBtn('btnAblOverdub', 'overdub', 'MIDI Arrangement Overdub', 'emu-abl-btn', () => {
      clickEl('#btnOverdub');
      syncToolbarState();
    });
    const btnAuto = mkIconBtn('btnAblAuto', 'auto-arm', 'Automation Mode', 'emu-abl-btn', () => {
      let autoOn = !toolState.abletonAuto;
      if (HX.auto && typeof HX.auto.setMode === 'function') {
        HX.auto.setMode(!HX.auto.mode);
        autoOn = !!HX.auto.mode;
      } else if (clickEl('#btnAutoArm')) {
        autoOn = typeof HX.autoArm === 'boolean' ? HX.autoArm : autoOn;
      }
      setToolState({ abletonAuto: autoOn });
    });
    const btnReenable = mkIconBtn('btnAblReenable', 'reenable', 'Re-Enable Automation', 'emu-abl-btn', () => {
      clickEl('#btnReenableAuto');
      syncToolbarState();
    });
    const btnCapture = mkIconBtn('btnAblCapture', 'capture', 'Capture MIDI', 'emu-abl-btn', () => {
      clickEl('#btnCaptureMidi');
      syncToolbarState();
    });

    const btnPunchIn = mkIconBtn('btnAblPunchIn', 'punch-in', 'Punch-In Switch', 'emu-abl-btn', () => {
      clickEl('#btnPunchIn');
      syncToolbarState();
    });
    const btnLoop = mkIconBtn('btnAblLoop', 'loop', 'Loop Switch', 'emu-abl-btn emu-tr-loop', () => {
      if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
      syncToolbarState();
    });
    const btnPunchOut = mkIconBtn('btnAblPunchOut', 'punch-out', 'Punch-Out Switch', 'emu-abl-btn', () => {
      clickEl('#btnPunchOut');
      syncToolbarState();
    });

    const btnDraw = mkIconBtn('btnAblDraw', 'pencil', 'Draw Mode', 'emu-abl-btn', () => {
      if (!clickEl('#btnDraw') && typeof HX.toggleDrawMode === 'function') {
        HX.toggleDrawMode();
      }
      const drawOn = typeof HX.drawMode === 'function' ? !!HX.drawMode() : !toolState.abletonDraw;
      setToolState({ abletonDraw: drawOn });
    });
    const btnKbd = mkIconBtn('btnAblKbd', 'kbd', 'Computer MIDI Keyboard', 'emu-abl-btn', () => {
      clickEl('#btnMidiKbd');
      syncToolbarState();
    });
    const btnKey = createEl('button', {
      type: 'button',
      id: 'btnAblKey',
      className: 'emu-btn emu-abl-btn emu-abl-txt',
      'aria-pressed': 'false',
      title: 'Key Map Mode',
      textContent: 'KEY',
      onClick: () => { clickEl('#btnKeyMap'); syncToolbarState(); },
    });
    const btnMidi = createEl('button', {
      type: 'button',
      id: 'btnAblMidi',
      className: 'emu-btn emu-abl-btn emu-abl-txt',
      'aria-pressed': 'false',
      title: 'MIDI Map Mode',
      textContent: 'MIDI',
      onClick: () => { clickEl('#btnMidiMap'); syncToolbarState(); },
    });
    const cpuReadout = createEl('span', {
      id: 'ablCpu',
      className: 'emu-abl-cpu num',
      title: 'DSP CPU Load',
      textContent: getCpuText(),
    });

    const gridLabel = createEl('span', {
      id: 'ablGridLabel',
      className: 'emu-abl-grid num',
      textContent: '1/16',
      title: 'Current Grid Subdivision',
    });

    const btnFold = mkIconBtn('btnAblFold', 'fold', 'Fold / Fit Arrangement Tracks', 'emu-abl-btn', () => {
      if (!clickEl('#btnStatusFit') && typeof HX.autoFitActiveView === 'function') {
        HX.autoFitActiveView();
      }
    });

    const btnArrView = mkIconBtn('btnAblArrange', 'arrange-view', 'Arrangement View', 'emu-abl-btn emu-abl-view-btn', () => {
      if (typeof HX.setView === 'function') HX.setView('arrange');
      else clickEl('#viewTabs [data-view="arrange"]');
      syncToolbarState();
    });
    const btnSession = mkIconBtn('btnAblSession', 'session-view', 'Session View', 'emu-abl-btn emu-abl-view-btn', () => {
      const nextView = HX.S && HX.S.ui && HX.S.ui.view === 'session' ? 'arrange' : 'session';
      if (typeof HX.setView === 'function') HX.setView(nextView);
      else clickEl('#viewTabs [data-view="' + nextView + '"]');
      syncToolbarState();
    });

    return createEl('div', { className: 'emu-bar-section emu-bar-ableton', 'aria-label': 'Ableton Live Control Bar' }, [
      createEl('div', { className: 'emu-grp emu-abl-left', role: 'group', 'aria-label': 'Tempo and Sync' }, [
        btnLink, btnTap, bpmBtn, tsBtn, btnMetro, quantSel, btnFollow,
      ]),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      createEl('div', { className: 'emu-grp emu-abl-transport', role: 'group', 'aria-label': 'Transport' }, [
        posReadout, btnPlay, btnStop, btnRec, btnOverdub, btnAuto, btnReenable, btnCapture,
      ]),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      createEl('div', { className: 'emu-grp emu-abl-loop', role: 'group', 'aria-label': 'Punch and Loop' }, [
        btnPunchIn, btnLoop, btnPunchOut,
      ]),
      createEl('div', { className: 'emu-grp emu-abl-right', role: 'group', 'aria-label': 'Draw, MIDI, CPU and Views' }, [
        btnDraw, btnKbd, btnKey, btnMidi, cpuReadout, gridLabel, btnFold,
        createEl('div', { className: 'emu-abl-view-pair', role: 'group', 'aria-label': 'Arrangement and Session Views' }, [
          btnArrView, btnSession,
        ]),
      ]),
    ]);
  }

  /* ── 2. Logic-style Control Bar, Tracks Area Header & Collapsible Inspector ── */
  function buildLogicSection() {
    const onLibrary = () => {
      if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
      syncToolbarState();
    };
    const onInspector = () => {
      const nextOpen = !toolState.logicInspectorOpen;
      setToolState({ logicInspectorOpen: nextOpen });
      syncLogicInspector();
    };
    const onQuickHelp = (ev) => {
      if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
      const eb = HX.emulatorBehaviors;
      if (eb && typeof eb.toggleGbQuickHelp === 'function') {
        const btn = ev && ev.currentTarget;
        const r = btn && typeof btn.getBoundingClientRect === 'function' ? btn.getBoundingClientRect() : null;
        if (r && (r.width || r.height)) eb.toggleGbQuickHelp(Math.round(r.left), Math.round(r.bottom + 6));
        else eb.toggleGbQuickHelp();
        const isOpen = typeof eb.isGbQuickHelpOpen === 'function' ? !!eb.isGbQuickHelpOpen() : !toolState.logicQuickHelp;
        setToolState({ logicQuickHelp: isOpen });
      } else {
        const nextQh = !toolState.logicQuickHelp;
        setToolState({ logicQuickHelp: nextQh });
        if (typeof HX.toast === 'function') HX.toast(nextQh ? 'Quick Help: Hover any control' : 'Quick Help: Off');
      }
    };
    const onSmartCtl = () => toggleBottomTab('devices');
    const onMixer = () => {
      const nextView = HX.S && HX.S.ui && HX.S.ui.view === 'mixer' ? 'arrange' : 'mixer';
      if (typeof HX.setView === 'function') HX.setView(nextView);
      else clickEl('#viewTabs [data-view="' + nextView + '"]');
      syncToolbarState();
    };
    const onEditor = () => toggleBottomTab('clip');
    const onCycle = () => {
      if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
      syncToolbarState();
    };

    const logicTempoVal = createEl('span', { id: 'logicLcdTempo', className: 'emu-lcd-val num', textContent: getTempoText() });
    const logicTempoBtn = createEl('button', {
      type: 'button',
      className: 'emu-lcd-seg emu-lcd-btn',
      title: 'Tempo — click to edit',
      onClick: () => editEmuTempo(logicTempoBtn, logicTempoVal),
    }, [
      logicTempoVal,
      createEl('span', { className: 'emu-lcd-lbl', textContent: 'TEMPO' }),
    ]);

    const logicSigVal = createEl('span', { id: 'logicLcdSig', className: 'emu-lcd-val num', textContent: getTimeSigText() });
    const logicKeyBtn = createEl('button', {
      type: 'button',
      className: 'emu-lcd-seg emu-lcd-btn',
      title: 'Time Signature & Key — click for Key, Shift+click for Time Signature',
      onClick: (ev) => {
        if (ev && ev.shiftKey) editEmuMeter(logicKeyBtn, logicSigVal);
        else openEmuSongKeyPop(logicKeyBtn);
      },
    }, [
      logicSigVal,
      createEl('span', { id: 'logicLcdKey', className: 'emu-lcd-lbl', textContent: getKeyText() }),
    ]);

    const lcd = createEl('div', { id: 'logicLcd', className: 'emu-lcd emu-logic-lcd', 'aria-label': 'Logic Transport Display' }, [
      createEl('div', { className: 'emu-lcd-seg emu-lcd-pos' }, [
        createEl('span', { className: 'emu-lcd-col' }, [
          createEl('span', { id: 'logicLcdBar', className: 'emu-lcd-val num', textContent: '1' }),
          createEl('span', { className: 'emu-lcd-lbl', textContent: 'BAR' }),
        ]),
        createEl('span', { className: 'emu-lcd-col' }, [
          createEl('span', { id: 'logicLcdBeat', className: 'emu-lcd-val num', textContent: '1' }),
          createEl('span', { className: 'emu-lcd-lbl', textContent: 'BEAT' }),
        ]),
        createEl('span', { className: 'emu-lcd-col' }, [
          createEl('span', { id: 'logicLcdDiv', className: 'emu-lcd-val num', textContent: '1' }),
          createEl('span', { className: 'emu-lcd-lbl', textContent: 'DIV' }),
        ]),
        createEl('span', { className: 'emu-lcd-col' }, [
          createEl('span', { id: 'logicLcdTick', className: 'emu-lcd-val num', textContent: '000' }),
          createEl('span', { className: 'emu-lcd-lbl', textContent: 'TICK' }),
        ]),
      ]),
      createEl('span', { className: 'emu-lcd-div', 'aria-hidden': 'true' }),
      logicTempoBtn,
      createEl('span', { className: 'emu-lcd-div', 'aria-hidden': 'true' }),
      logicKeyBtn,
    ]);

    const masterVol = createEl('div', { className: 'emu-vol-wrap', title: 'Master Volume' }, [
      makeSvg('volume', 13),
      createEl('input', {
        type: 'range',
        id: 'logicMasterVol',
        className: 'emu-vol-slider',
        min: '0',
        max: '100',
        value: String(lastMasterVolPct),
        'aria-label': 'Master Volume',
        onInput: (ev) => setMasterVolumePct(ev.target.value),
      }),
    ]);

    return createEl('div', { className: 'emu-bar-section emu-bar-logic', 'aria-label': 'Logic Control Bar' }, [
      createEl('div', { className: 'emu-grp emu-logic-panes', role: 'group', 'aria-label': 'Workspace Panes' }, [
        mkIconBtn('btnLogicLibrary',   'library',   'Library',        'emu-logic-btn', onLibrary),
        mkIconBtn('btnLogicInspector', 'inspector', 'Inspector',      'emu-logic-btn', onInspector),
        mkIconBtn('btnLogicQuickHelp', 'quickhelp', 'Quick Help',     'emu-logic-btn', onQuickHelp),
        mkIconBtn('btnLogicSmartCtl',  'smartctl',  'Smart Controls', 'emu-logic-btn', onSmartCtl),
        mkIconBtn('btnLogicMixer',     'mixer',     'Mixer',          'emu-logic-btn', onMixer),
        mkIconBtn('btnLogicEditor',    'scissors',  'Editors',        'emu-logic-btn', onEditor),
      ]),
      createEl('div', { className: 'emu-grp emu-logic-transport', role: 'group', 'aria-label': 'Transport' }, [
        mkIconBtn('btnLogicRew',   'rew',  'Rewind',  'emu-logic-btn', () => stepPlayheadBars(-1)),
        mkIconBtn('btnLogicFfw',   'ffw',  'Forward', 'emu-logic-btn', () => stepPlayheadBars(1)),
        mkIconBtn('btnLogicStop',  'stop', 'Stop',    'emu-logic-btn', () => { if (!clickEl('#btnStop') && typeof HX.stop === 'function') HX.stop(); syncToolbarState(); }),
        mkIconBtn('btnLogicPlay',  'play', 'Play',    'emu-logic-btn emu-tr-play', () => { if (!clickEl('#btnPlay') && typeof HX.toggle === 'function') HX.toggle(); syncToolbarState(); }),
        mkIconBtn('btnLogicRec',   'rec',  'Record',  'emu-logic-btn emu-tr-rec', () => { if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec(); syncToolbarState(); }),
        mkIconBtn('btnLogicCycle', 'loop', 'Cycle',   'emu-logic-btn emu-logic-cycle-btn', onCycle),
      ]),
      lcd,
      createEl('div', { className: 'emu-grp emu-logic-modes', role: 'group', 'aria-label': 'Modes and Click' }, [
        mkIconBtn('btnLogicReplace', 'replace', 'Replace Mode', 'emu-logic-btn', () => { clickEl('#btnOverdub'); syncToolbarState(); }),
        mkIconBtn('btnLogicTuner',   'tuner',   'Tuner',        'emu-logic-btn', () => toggleEmuTuner('logicTuner')),
        mkIconBtn('btnLogicSolo',    'solo',    'Solo',         'emu-logic-btn', () => { clickEl('#btnClearSolo'); syncToolbarState(); }),
        createEl('button', {
          type: 'button',
          id: 'btnLogicCountIn',
          className: 'emu-btn emu-logic-btn emu-countin-btn',
          'aria-pressed': 'false',
          title: 'Count-In (1234)',
          textContent: '1234',
          onClick: toggleCountIn,
        }),
        mkIconBtn('btnLogicMetro', 'metro', 'Metronome', 'emu-logic-btn emu-metro-btn', () => {
          if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro();
          syncToolbarState();
        }),
      ]),
      createEl('div', { className: 'emu-grp emu-logic-right', role: 'group', 'aria-label': 'Master Volume and Browsers' }, [
        masterVol,
        mkIconBtn('btnLogicList',    'list',    'List Editors', 'emu-logic-btn', () => toggleBottomTab('clip')),
        mkIconBtn('btnLogicNotes',   'notepad', 'Note Pad',     'emu-logic-btn', (ev) => toggleEmuNotepad(ev && ev.currentTarget, 'Note Pad')),
        mkIconBtn('btnLogicLoops',   'loops',   'Loop Browser', 'emu-logic-btn', () => openBrowserCategory(/sample|loop|groove/i, 'Loop Browser')),
        mkIconBtn('btnLogicBrowser', 'browser', 'All Files',    'emu-logic-btn', () => openBrowserCategory(/file|all|audio|user/i, 'All Files Browser')),
      ]),
    ]);
  }

  function ensureLogicTracksBar() {
    if (typeof document === 'undefined' || !document || typeof document.createElement !== 'function') return null;
    const existing = query('#logicTracksBar');
    if (existing) {
      logicTracksBarEl = existing;
      return logicTracksBarEl;
    }
    const host = query('#main') || query('.main');
    if (!host) return null;

    const mainSel = createEl('select', {
      id: 'logicMainTool',
      className: 'emu-select emu-logic-tool-sel',
      'aria-label': 'Logic Primary Click Tool',
      title: 'Left-Click Tool',
      onChange: (ev) => setToolState({ logicMainTool: ev.target.value }),
    }, LOGIC_TOOLS.map((t) => createEl('option', { value: t.id, textContent: t.glyph + ' ' + t.label })));
    mainSel.value = toolState.logicMainTool;

    const cmdSel = createEl('select', {
      id: 'logicCmdTool',
      className: 'emu-select emu-logic-tool-sel',
      'aria-label': 'Logic Command-Click Tool',
      title: 'Command-Click Secondary Tool',
      onChange: (ev) => setToolState({ logicCmdTool: ev.target.value }),
    }, LOGIC_TOOLS.map((t) => createEl('option', { value: t.id, textContent: '⌘ ' + t.glyph + ' ' + t.label })));
    cmdSel.value = toolState.logicCmdTool;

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

    const bar = createEl('div', {
      id: 'logicTracksBar',
      className: 'emu-logic-tracks-bar',
      role: 'toolbar',
      'aria-label': 'Tracks Area Header',
      hidden: get() !== 'logic',
    }, [
      createEl('div', { className: 'emu-grp' }, [
        createEl('button', { type: 'button', className: 'emu-trk-menu-btn', textContent: 'Edit ▾', onClick: () => clickEl('#btnEditMenu') }),
        createEl('button', { type: 'button', className: 'emu-trk-menu-btn', textContent: 'Functions ▾', onClick: (ev) => {
          if (HX.timeOps && typeof HX.timeOps.openMenu === 'function') HX.timeOps.openMenu(ev && ev.currentTarget);
          else if (!clickEl('#timeBtn')) clickEl('#btnToolsMenu');
        } }),
        createEl('button', { type: 'button', className: 'emu-trk-menu-btn', textContent: 'View ▾', onClick: () => clickEl('#btnViewMenu') }),
      ]),
      createEl('div', { className: 'emu-grp emu-logic-tools', role: 'group', 'aria-label': 'Dual Mouse Tools' }, [
        mainSel,
        cmdSel,
        mkIconBtn('btnLogicToolMenu', 'tools-menu', 'Tool Menu', 'emu-logic-tool-menu-btn', onToolMenu),
      ]),
      createEl('div', { className: 'emu-grp emu-logic-tracks-right' }, [
        createEl('button', {
          type: 'button',
          id: 'btnLogicSnap',
          className: 'emu-trk-menu-btn',
          'aria-pressed': 'true',
          textContent: 'Snap ▾',
          onClick: () => {
            if (!clickEl('#gridSnapBtn') && HX.arrange && typeof HX.arrange.toggleSnap === 'function') {
              HX.arrange.toggleSnap();
            }
            syncToolbarState();
          },
        }),
        createEl('button', {
          type: 'button',
          id: 'btnLogicDrag',
          className: 'emu-trk-menu-btn',
          textContent: 'Drag: ' + toolState.logicDragMode + ' ▾',
          onClick: () => {
            const idx = LOGIC_DRAG_MODES.indexOf(toolState.logicDragMode);
            const next = LOGIC_DRAG_MODES[(idx + 1) % LOGIC_DRAG_MODES.length];
            setToolState({ logicDragMode: next });
            const el = query('#btnLogicDrag');
            if (el) el.textContent = 'Drag: ' + next + ' ▾';
          },
        }),
        createEl('button', {
          type: 'button',
          className: 'emu-trk-zoom-btn',
          title: 'Zoom Out Horizontally',
          textContent: '−',
          onClick: () => { if (!clickEl('#zoomOutBtn') && typeof HX.zoomBy === 'function') HX.zoomBy(0.8); },
        }),
        createEl('button', {
          type: 'button',
          className: 'emu-trk-zoom-btn',
          title: 'Zoom In Horizontally',
          textContent: '+',
          onClick: () => { if (!clickEl('#zoomInBtn') && typeof HX.zoomBy === 'function') HX.zoomBy(1.25); },
        }),
      ]),
    ]);

    const arrangeEl = query('#viewArrange');
    if (arrangeEl && arrangeEl.parentNode === host) {
      host.insertBefore(bar, arrangeEl);
    } else if (host.firstChild) {
      host.insertBefore(bar, host.firstChild);
    } else {
      host.appendChild(bar);
    }
    logicTracksBarEl = bar;
    return logicTracksBarEl;
  }

  function ensureLogicInspectorPane() {
    if (typeof document === 'undefined' || !document || typeof document.createElement !== 'function') return null;
    const existing = query('#logicInspectorPane');
    if (existing) {
      logicInspectorEl = existing;
      return logicInspectorEl;
    }
    const host = query('#main') || query('.main');
    if (!host) return null;

    const pane = createEl('aside', {
      id: 'logicInspectorPane',
      className: 'emu-logic-inspector',
      'aria-label': 'Logic Track and Region Inspector',
      hidden: true,
    }, [
      createEl('details', { className: 'emu-insp-box', open: true }, [
        createEl('summary', { className: 'emu-insp-hdr', textContent: 'Region' }),
        createEl('div', { id: 'logicInspRegionBody', className: 'emu-insp-body' }, [
          createEl('div', { className: 'emu-insp-row' }, [
            createEl('span', { className: 'emu-insp-k', textContent: 'Name' }),
            createEl('span', { id: 'logicInspRegionName', className: 'emu-insp-v', textContent: 'No Region' }),
          ]),
          createEl('div', { className: 'emu-insp-row' }, [
            createEl('span', { className: 'emu-insp-k', textContent: 'Mute' }),
            createEl('span', { id: 'logicInspRegionMute', className: 'emu-insp-v', textContent: 'Off' }),
          ]),
          createEl('div', { className: 'emu-insp-row' }, [
            createEl('span', { className: 'emu-insp-k', textContent: 'Length' }),
            createEl('span', { id: 'logicInspRegionLen', className: 'emu-insp-v num', textContent: '—' }),
          ]),
        ]),
      ]),
      createEl('details', { className: 'emu-insp-box', open: true }, [
        createEl('summary', { className: 'emu-insp-hdr', textContent: 'Track' }),
        createEl('div', { id: 'logicInspTrackBody', className: 'emu-insp-body' }, [
          createEl('div', { className: 'emu-insp-row' }, [
            createEl('span', { className: 'emu-insp-k', textContent: 'Track' }),
            createEl('span', { id: 'logicInspTrackName', className: 'emu-insp-v', textContent: 'Master' }),
          ]),
          createEl('div', { className: 'emu-insp-row' }, [
            createEl('span', { className: 'emu-insp-k', textContent: 'Channel' }),
            createEl('span', { id: 'logicInspTrackChan', className: 'emu-insp-v', textContent: 'Stereo Out' }),
          ]),
        ]),
      ]),
      createEl('div', { className: 'emu-insp-strip' }, [
        createEl('div', { className: 'emu-insp-strip-hdr', textContent: 'Audio FX' }),
        createEl('div', { id: 'logicInspInserts', className: 'emu-insp-inserts' }),
        createEl('div', { className: 'emu-insp-io' }, [
          createEl('div', { className: 'emu-insp-strip-hdr', textContent: 'Sends & Routing' }),
          createEl('div', { className: 'emu-insp-io-pill' }, [
            createEl('small', { textContent: 'Sends' }),
            createEl('span', { textContent: 'Bus 1 · Reverb' }),
          ]),
          createEl('div', { className: 'emu-insp-io-pill' }, [
            createEl('small', { textContent: 'Output' }),
            createEl('span', { textContent: 'Stereo Out' }),
          ]),
          createEl('div', { className: 'emu-insp-io-pill' }, [
            createEl('small', { textContent: 'Auto' }),
            createEl('span', { textContent: 'Read' }),
          ]),
        ]),
        createEl('div', { className: 'emu-insp-strip-ctl' }, [
          createEl('div', { className: 'emu-insp-row' }, [
            createEl('span', { className: 'emu-insp-k', textContent: 'Pan' }),
            createEl('span', { id: 'logicInspPan', className: 'emu-insp-v num', textContent: 'C' }),
          ]),
          createEl('input', {
            type: 'range',
            id: 'logicInspPanSlider',
            className: 'emu-insp-slider',
            min: '-100',
            max: '100',
            value: '0',
            'aria-label': 'Inspector Track Pan',
            title: 'Pan (double-click to center)',
            onPointerdown: (ev) => {
              const tr = getSelectedTrack();
              if (tr && ev && ev.currentTarget && ev.currentTarget.dataset) {
                ev.currentTarget.dataset.beforeVal = String(typeof tr.pan === 'number' ? tr.pan : 0);
              }
            },
            onInput: (ev) => {
              const tr = getSelectedTrack();
              if (!tr || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
              const p = Math.round(Number(ev.target.value)) / 100;
              if (typeof HX.live === 'function') HX.live({ trackId: tr.id, param: 'pan' }, p);
              else { tr.pan = p; if (typeof HX.emit === 'function') HX.emit('session-light'); }
              syncLogicInspector();
            },
            onChange: (ev) => {
              const tr = getSelectedTrack();
              if (!tr || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
              const p = Math.round(Number(ev.target.value)) / 100;
              const rawBefore = ev && ev.currentTarget && ev.currentTarget.dataset ? parseFloat(ev.currentTarget.dataset.beforeVal) : NaN;
              const before = Number.isFinite(rawBefore) ? rawBefore : (typeof tr.pan === 'number' ? tr.pan : 0);
              if (typeof HX.commit === 'function' && Math.abs(p - before) > 1e-4) {
                HX.commit('Pan ' + (tr.name || 'Track'), [{ trackId: tr.id, param: 'pan', before, after: p }]);
              } else if (typeof HX.edit === 'function') {
                HX.edit({ trackId: tr.id, param: 'pan' }, p, 'Pan ' + (tr.name || 'Track'));
              }
              syncLogicInspector();
            },
            onDblclick: () => {
              const tr = getSelectedTrack();
              if (!tr || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
              if (typeof HX.edit === 'function') HX.edit({ trackId: tr.id, param: 'pan' }, 0, 'Center Pan');
              else tr.pan = 0;
              syncLogicInspector();
            },
          }),
          createEl('div', { className: 'emu-insp-row' }, [
            createEl('span', { className: 'emu-insp-k', textContent: 'Volume' }),
            createEl('span', { id: 'logicInspVol', className: 'emu-insp-v num', textContent: '0.0 dB' }),
          ]),
          createEl('input', {
            type: 'range',
            id: 'logicInspVolSlider',
            className: 'emu-insp-slider',
            min: '-60',
            max: '6',
            step: '0.5',
            value: '0',
            'aria-label': 'Inspector Track Volume',
            title: 'Volume in dB (double-click for 0.0 dB)',
            onPointerdown: (ev) => {
              const tr = getSelectedTrack();
              if (tr && ev && ev.currentTarget && ev.currentTarget.dataset) {
                ev.currentTarget.dataset.beforeVal = String(typeof tr.faderDb === 'number' ? tr.faderDb : 0);
              }
            },
            onInput: (ev) => {
              const tr = getSelectedTrack();
              if (!tr || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
              const db = Math.round(Number(ev.target.value) * 10) / 10;
              if (typeof HX.live === 'function') HX.live({ trackId: tr.id, param: 'fader' }, db);
              else { tr.faderDb = db; if (typeof HX.emit === 'function') HX.emit('session-light'); }
              syncLogicInspector();
            },
            onChange: (ev) => {
              const tr = getSelectedTrack();
              if (!tr || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
              const db = Math.round(Number(ev.target.value) * 10) / 10;
              const rawBefore = ev && ev.currentTarget && ev.currentTarget.dataset ? parseFloat(ev.currentTarget.dataset.beforeVal) : NaN;
              const before = Number.isFinite(rawBefore) ? rawBefore : (typeof tr.faderDb === 'number' ? tr.faderDb : 0);
              if (typeof HX.commit === 'function' && Math.abs(db - before) > 1e-4) {
                HX.commit('Volume ' + (tr.name || 'Track'), [{ trackId: tr.id, param: 'fader', before, after: db }]);
              } else if (typeof HX.edit === 'function') {
                HX.edit({ trackId: tr.id, param: 'fader' }, db, 'Volume ' + (tr.name || 'Track'));
              }
              syncLogicInspector();
            },
            onDblclick: () => {
              const tr = getSelectedTrack();
              if (!tr || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
              if (typeof HX.edit === 'function') HX.edit({ trackId: tr.id, param: 'fader' }, 0, 'Reset Volume');
              else tr.faderDb = 0;
              syncLogicInspector();
            },
          }),
          createEl('div', { className: 'emu-insp-ms' }, [
            createEl('button', {
              type: 'button',
              id: 'btnLogicInspMute',
              className: 'emu-insp-ms-btn mute',
              textContent: 'M',
              title: 'Mute Selected Track',
              onClick: () => {
                const tr = getSelectedTrack();
                if (tr && typeof HX.edit === 'function') {
                  HX.edit({ trackId: tr.id, param: 'mute' }, !tr.mute, (!tr.mute ? 'Mute ' : 'Unmute ') + (tr.name || 'Track'));
                } else if (tr) {
                  tr.mute = !tr.mute;
                  if (typeof HX.emit === 'function') HX.emit('session-light');
                }
                syncLogicInspector();
              },
            }),
            createEl('button', {
              type: 'button',
              id: 'btnLogicInspSolo',
              className: 'emu-insp-ms-btn solo',
              textContent: 'S',
              title: 'Solo Selected Track',
              onClick: () => {
                const tr = getSelectedTrack();
                if (tr && typeof HX.edit === 'function') {
                  HX.edit({ trackId: tr.id, param: 'solo' }, !tr.solo, (!tr.solo ? 'Solo ' : 'Unsolo ') + (tr.name || 'Track'));
                } else if (tr) {
                  tr.solo = !tr.solo;
                  if (typeof HX.emit === 'function') HX.emit('session-light');
                }
                syncLogicInspector();
              },
            }),
          ]),
          createEl('div', { className: 'emu-insp-master' }, [
            createEl('div', { className: 'emu-insp-row' }, [
              createEl('span', { className: 'emu-insp-k', textContent: 'Stereo Out' }),
              createEl('span', { id: 'logicInspMasterVol', className: 'emu-insp-v num', textContent: '0.0 dB' }),
            ]),
            createEl('input', {
              type: 'range',
              id: 'logicInspMasterSlider',
              className: 'emu-insp-slider',
              min: '-60',
              max: '6',
              step: '0.5',
              value: '0',
              'aria-label': 'Stereo Out Volume',
              title: 'Stereo Out Volume in dB (double-click for 0.0 dB)',
              onPointerdown: (ev) => {
                const m = HX.S && HX.S.session && HX.S.session.master;
                if (m && ev && ev.currentTarget && ev.currentTarget.dataset) {
                  ev.currentTarget.dataset.beforeVal = String(typeof m.faderDb === 'number' ? m.faderDb : 0);
                }
              },
              onInput: (ev) => {
                const m = HX.S && HX.S.session && HX.S.session.master;
                if (!m || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
                const db = Math.round(Number(ev.target.value) * 10) / 10;
                if (typeof HX.live === 'function') HX.live({ trackId: m.id, param: 'fader' }, db);
                else { m.faderDb = db; if (typeof HX.emit === 'function') HX.emit('session-light'); }
                syncLogicInspector();
              },
              onChange: (ev) => {
                const m = HX.S && HX.S.session && HX.S.session.master;
                if (!m || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
                const db = Math.round(Number(ev.target.value) * 10) / 10;
                const rawBefore = ev && ev.currentTarget && ev.currentTarget.dataset ? parseFloat(ev.currentTarget.dataset.beforeVal) : NaN;
                const before = Number.isFinite(rawBefore) ? rawBefore : (typeof m.faderDb === 'number' ? m.faderDb : 0);
                if (typeof HX.commit === 'function' && Math.abs(db - before) > 1e-4) {
                  HX.commit('Stereo Out Volume', [{ trackId: m.id, param: 'fader', before, after: db }]);
                } else if (typeof HX.edit === 'function') {
                  HX.edit({ trackId: m.id, param: 'fader' }, db, 'Stereo Out Volume');
                }
                syncLogicInspector();
              },
              onDblclick: () => {
                const m = HX.S && HX.S.session && HX.S.session.master;
                if (!m || (typeof HX.editBlocked === 'function' && HX.editBlocked())) return;
                if (typeof HX.edit === 'function') HX.edit({ trackId: m.id, param: 'fader' }, 0, 'Reset Master');
                else m.faderDb = 0;
                syncLogicInspector();
              },
            }),
          ]),
        ]),
      ]),
    ]);

    host.insertBefore(pane, host.firstChild || null);
    logicInspectorEl = pane;
    return logicInspectorEl;
  }

  function getSelectedTrack() {
    const S = HX.S;
    if (!S || !S.session) return null;
    const tid = S.ui && S.ui.trackId;
    if (tid && typeof HX.track === 'function') {
      const t = HX.track(tid);
      if (t) return t;
    }
    if (tid && Array.isArray(S.session.tracks)) {
      const t = S.session.tracks.find((x) => x && x.id === tid);
      if (t) return t;
    }
    return (Array.isArray(S.session.tracks) && S.session.tracks[0]) || S.session.master || null;
  }

  function syncLogicInspector() {
    const cur = get();
    const show = cur === 'logic' && !!toolState.logicInspectorOpen;
    const appEl = query('#app');
    if (appEl && appEl.classList) {
      appEl.classList.toggle('logic-inspector-open', show);
    }
    const pane = logicInspectorEl || query('#logicInspectorPane');
    if (!pane) return;
    pane.hidden = !show;
    if (!show) return;

    const tr = getSelectedTrack();
    const clipId = HX.S && HX.S.ui && HX.S.ui.clipId;
    const clipHit = clipId && typeof HX.findClip === 'function' ? HX.findClip(clipId) : null;
    const clip = clipHit && clipHit.clip ? clipHit.clip : null;

    setTextIfChanged(query('#logicInspRegionName'), clip ? (clip.name || 'Region') : 'No Region');
    setTextIfChanged(query('#logicInspRegionMute'), clip && clip.muted ? 'On' : 'Off');
    setTextIfChanged(query('#logicInspRegionLen'), clip && typeof clip.len === 'number' ? (clip.len.toFixed(1) + ' b') : '—');

    setTextIfChanged(query('#logicInspTrackName'), tr ? (tr.name || 'Track') : 'Master');
    const kindLabel = tr && (tr.kind || tr.type) ? String(tr.kind || tr.type).toUpperCase() : 'AUDIO';
    setTextIfChanged(query('#logicInspTrackChan'), kindLabel);

    const panVal = tr && typeof tr.pan === 'number' ? tr.pan : 0;
    const panStr = Math.abs(panVal) < 0.02 ? 'C' : (panVal < 0 ? 'L' + Math.round(-panVal * 64) : 'R' + Math.round(panVal * 64));
    setTextIfChanged(query('#logicInspPan'), panStr);

    const panSlider = query('#logicInspPanSlider');
    const panPct = String(Math.round(Math.max(-1, Math.min(1, panVal)) * 100));
    if (panSlider && document.activeElement !== panSlider && panSlider.value !== panPct) panSlider.value = panPct;

    const volVal = tr && typeof tr.faderDb === 'number'
      ? tr.faderDb
      : (tr && typeof tr.gain === 'number' ? tr.gain : 0);
    setTextIfChanged(query('#logicInspVol'), (volVal >= 0 ? '+' : '') + volVal.toFixed(1) + ' dB');
    const volSlider = query('#logicInspVolSlider');
    const volStr = String(Math.max(-60, Math.min(6, volVal)));
    if (volSlider && document.activeElement !== volSlider && volSlider.value !== volStr) volSlider.value = volStr;

    const masterTr = HX.S && HX.S.session && HX.S.session.master;
    const mVol = masterTr && typeof masterTr.faderDb === 'number' ? masterTr.faderDb : 0;
    setTextIfChanged(query('#logicInspMasterVol'), (mVol >= 0 ? '+' : '') + mVol.toFixed(1) + ' dB');
    const mSlider = query('#logicInspMasterSlider');
    const mStr = String(Math.max(-60, Math.min(6, mVol)));
    if (mSlider && document.activeElement !== mSlider && mSlider.value !== mStr) mSlider.value = mStr;

    setBtnState(query('#btnLogicInspMute'), !!(tr && tr.mute));
    setBtnState(query('#btnLogicInspSolo'), !!(tr && tr.solo));

    const insWrap = query('#logicInspInserts');
    if (insWrap) {
      const devs = (tr && Array.isArray(tr.devices)) ? tr.devices : [];
      const key = (tr ? tr.id : 'none') + '::' + devs.map((d) => (d.id || d.name || 'FX') + ':' + (d.on === false ? '0' : '1')).join('|');
      if (insWrap.dataset && insWrap.dataset.sig !== key) {
        insWrap.dataset.sig = key;
        while (insWrap.firstChild) insWrap.removeChild(insWrap.firstChild);
        devs.slice(0, 6).forEach((d, idx) => {
          const dot = createEl('span', {
            className: 'emu-insp-ins-dot',
            title: d.on === false ? 'Enable Plug-in' : 'Bypass Plug-in',
            onClick: (ev) => {
              ev.stopPropagation();
              const nextOn = d.on === false;
              if (tr && typeof HX.edit === 'function') {
                HX.edit({ trackId: tr.id, param: 'devOn', key: idx }, nextOn, (nextOn ? 'Enable ' : 'Bypass ') + (d.name || 'FX'));
              } else {
                d.on = nextOn;
                if (typeof HX.emit === 'function') HX.emit('devices');
              }
              syncLogicInspector();
            },
          });
          const pill = createEl('button', {
            type: 'button',
            className: 'emu-insp-ins' + (d.on === false ? ' off' : ''),
            title: 'Click to open ' + (d.name || 'Plug-in') + ' in Smart Controls',
            onClick: () => {
              if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
              if (!isBottomOpen()) {
                if (typeof HX.toggleBottom === 'function') HX.toggleBottom();
                else clickEl('#togDevices');
              }
              const cards = queryAll('#chain .dev');
              if (cards[idx] && typeof cards[idx].scrollIntoView === 'function') {
                cards[idx].scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
              }
            },
          }, [dot, createEl('span', { className: 'emu-insp-ins-lbl', textContent: d.name || 'Plug-in' })]);
          insWrap.appendChild(pill);
        });
        insWrap.appendChild(createEl('button', {
          type: 'button',
          className: 'emu-insp-ins empty',
          textContent: '+ Audio FX',
          title: 'Add Audio FX Plug-in',
          onClick: () => openBrowserCategory(/fx|effect|plugin|audio/i, 'Audio FX Browser'),
        }));
      }
    }
  }

  /* ── 3. PT-style Edit Window Toolbar ── */
  function buildPtSection() {
    const modeBtns = PT_MODES.map((m) => createEl('button', {
      type: 'button',
      className: 'emu-btn emu-pt-mode',
      dataset: { ptMode: m.id },
      'aria-pressed': String(toolState.ptMode === m.id),
      title: 'Edit Mode: ' + m.label + ' (' + m.key + ')',
      textContent: m.label,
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
    }));

    const zoomCluster = createEl('div', { className: 'emu-pt-zoom-cluster', role: 'group', 'aria-label': 'Zoom Presets' }, [
      createEl('div', { className: 'emu-pt-zoom-arrows' }, [
        mkIconBtn('btnPtZoomOut', 'zoom-out', 'Zoom Out', 'emu-pt-zbtn', () => {
          if (!clickEl('#zoomOutBtn') && typeof HX.zoomBy === 'function') HX.zoomBy(0.8);
        }),
        mkIconBtn('btnPtZoomIn', 'zoom-in', 'Zoom In', 'emu-pt-zbtn', () => {
          if (!clickEl('#zoomInBtn') && typeof HX.zoomBy === 'function') HX.zoomBy(1.25);
        }),
      ]),
      createEl('div', { className: 'emu-pt-zoom-presets' }, [1, 2, 3, 4, 5].map((n) => createEl('button', {
        type: 'button',
        className: 'emu-pt-zpreset' + (toolState.ptZoomPreset === n ? ' on' : ''),
        dataset: { ptZoomPreset: String(n) },
        title: 'Zoom Preset ' + n,
        textContent: String(n),
        onClick: () => {
          setToolState({ ptZoomPreset: n });
          if (HX.S && HX.S.ui) {
            HX.S.ui.zoom = PT_ZOOM_PRESETS[n - 1] || 22;
            if (HX.arrange) HX.arrange.dirty = true;
            if (typeof HX.emit === 'function') HX.emit('ui');
          }
        },
      }))),
    ]);

    const smartBracket = createEl('button', {
      type: 'button',
      id: 'btnPtSmart',
      className: 'emu-pt-smart-bracket' + (toolState.ptTool === 'smart' ? ' on' : ''),
      dataset: { ptTool: 'smart' },
      'aria-pressed': String(toolState.ptTool === 'smart'),
      'aria-label': 'Smart Tool (Trim + Selector + Grabber)',
      title: 'Smart Tool (F6+F7+F8)',
      onClick: () => setToolState({ ptTool: 'smart' }),
    });

    const mkPtToolBtn = (t) => createEl('button', {
      type: 'button',
      className: 'emu-btn emu-icon-btn emu-pt-tool' + (t.inSmart ? ' in-smart' : ''),
      dataset: { ptTool: t.id },
      'aria-pressed': String(toolState.ptTool === t.id),
      'aria-label': t.label + ' Tool',
      title: t.label + ' Tool (' + t.key + ')',
      onClick: () => setToolState({ ptTool: t.id }),
    }, [makeSvg(t.icon, 13)]);

    const zoomerTool = PT_ICON_TOOLS.find((t) => t.id === 'zoomer');
    const smartTools = PT_ICON_TOOLS.filter((t) => t.inSmart);
    const trailingTools = PT_ICON_TOOLS.filter((t) => !t.inSmart && t.id !== 'zoomer');

    const smartWrap = createEl('div', { className: 'emu-pt-smart-wrap' }, [
      smartBracket,
      createEl('div', { className: 'emu-pt-smart-row' }, smartTools.map(mkPtToolBtn)),
    ]);

    const toolsWrap = createEl('div', { className: 'emu-pt-tools emu-pt-tools-wrap', role: 'group', 'aria-label': 'Edit Tools' }, [
      zoomerTool ? mkPtToolBtn(zoomerTool) : null,
      smartWrap,
      ...trailingTools.map(mkPtToolBtn),
    ]);

    const btnTabTrans = mkIconBtn('btnPtTabTrans', 'pt-tab-trans', 'Tab to Transients', 'emu-pt-flag', () => {
      setToolState({ ptTabToTransient: !toolState.ptTabToTransient });
    });
    const btnLinkTl = mkIconBtn('btnPtLinkEdit', 'pt-link-tl', 'Link Timeline and Edit Selection', 'emu-pt-flag', () => {
      setToolState({ ptLinkTimelineEdit: !toolState.ptLinkTimelineEdit });
    });
    const btnFocus = createEl('button', {
      type: 'button',
      id: 'btnPtFocus',
      className: 'emu-btn emu-pt-focus' + (toolState.ptKeyboardFocus ? ' on' : ''),
      'aria-pressed': String(toolState.ptKeyboardFocus),
      title: 'Commands Keyboard Focus (a..z)',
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
      createEl('div', { className: 'emu-pt-led-bay' }, [
        createEl('span', { className: 'emu-counter-main num', id: 'ptCounterMain', textContent: '1|1|000', title: 'Main Counter (Bars|Beats|Ticks)' }),
        createEl('span', { className: 'emu-counter-sub num', id: 'ptCounterSub', textContent: '0:00.000', title: 'Sub Counter (Min:Sec)' }),
      ]),
      createEl('div', { className: 'emu-pt-sel-boxes', 'aria-label': 'Selection Start, End and Length' }, [
        createEl('span', { className: 'emu-pt-sel-col' }, [
          createEl('span', { className: 'emu-pt-sel-lbl', textContent: 'START' }),
          createEl('span', { id: 'ptSelStart', className: 'emu-pt-sel-val num', textContent: '1|1|000' }),
        ]),
        createEl('span', { className: 'emu-pt-sel-col' }, [
          createEl('span', { className: 'emu-pt-sel-lbl', textContent: 'END' }),
          createEl('span', { id: 'ptSelEnd', className: 'emu-pt-sel-val num', textContent: '1|1|000' }),
        ]),
        createEl('span', { className: 'emu-pt-sel-col' }, [
          createEl('span', { className: 'emu-pt-sel-lbl', textContent: 'LEN' }),
          createEl('span', { id: 'ptSelLen', className: 'emu-pt-sel-val num', textContent: '0|0|000' }),
        ]),
      ]),
      createEl('div', { className: 'emu-pt-grid-nudge' }, [
        createEl('span', { className: 'emu-pt-gn-row' }, [
          createEl('span', { className: 'emu-pt-gn-lbl', textContent: 'GRID' }),
          createEl('button', { type: 'button', id: 'ptGridVal', className: 'emu-pt-gn-val emu-pt-gn-btn num', title: 'Click to cycle Grid subdivision', textContent: '1/16', onClick: cyclePtGrid }),
        ]),
        createEl('span', { className: 'emu-pt-gn-row' }, [
          createEl('span', { className: 'emu-pt-gn-lbl', textContent: 'NUDGE' }),
          createEl('button', { type: 'button', id: 'ptNudgeVal', className: 'emu-pt-gn-val emu-pt-gn-btn num', title: 'Click to cycle Nudge value', textContent: toolState.ptNudgeVal || '1/16', onClick: cyclePtNudge }),
        ]),
      ]),
    ]);

    const transport = createEl('div', { className: 'emu-grp emu-pt-transport', role: 'group', 'aria-label': 'PT-style Transport' }, [
      mkIconBtn('btnPtStart', 'rew-start', 'Return to Zero', 'emu-pt-tr', () => { if (!clickEl('#btnStart') && typeof HX.seek === 'function') HX.seek(0); }),
      mkIconBtn('btnPtRew',   'rew',       'Rewind',         'emu-pt-tr', () => stepPlayheadBars(-1)),
      mkIconBtn('btnPtFfw',   'ffw',       'Fast Forward',   'emu-pt-tr', () => stepPlayheadBars(1)),
      mkIconBtn('btnPtEnd',   'ffw-end',   'Go to End',      'emu-pt-tr', () => stepPlayheadBars(8)),
      mkIconBtn('btnPtStop',  'stop',      'Stop',           'emu-pt-tr', () => { if (!clickEl('#btnStop') && typeof HX.stop === 'function') HX.stop(); syncToolbarState(); }),
      mkIconBtn('btnPtPlay',  'play',      'Play',           'emu-pt-tr emu-tr-play', () => { if (!clickEl('#btnPlay') && typeof HX.toggle === 'function') HX.toggle(); syncToolbarState(); }),
      mkIconBtn('btnPtRec',   'rec',       'Record',         'emu-pt-tr emu-tr-rec', () => { if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec(); syncToolbarState(); }),
      mkIconBtn('btnPtLoop',  'loop',      'Loop Playback',  'emu-pt-tr emu-tr-loop', () => { if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop(); syncToolbarState(); }),
      createEl('button', {
        type: 'button',
        id: 'btnPtCountIn',
        className: 'emu-btn emu-pt-tr emu-countin-btn',
        'aria-pressed': 'false',
        title: 'Count-In',
        textContent: '1234',
        onClick: toggleCountIn,
      }),
      mkIconBtn('btnPtClick', 'metro', 'Click Track', 'emu-pt-tr emu-metro-btn', () => {
        if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro();
        syncToolbarState();
      }),
    ]);

    return createEl('div', { className: 'emu-bar-section emu-bar-pt', 'aria-label': 'PT-style Edit Window Toolbar' }, [
      createEl('div', { className: 'emu-pt-modes-grid', role: 'group', 'aria-label': 'Edit Modes' }, modeBtns),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      zoomCluster,
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      toolsWrap,
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      createEl('div', { className: 'emu-grp emu-pt-flags', role: 'group', 'aria-label': 'Edit Flags' }, [
        btnTabTrans, btnLinkTl, btnFocus, btnFollow,
      ]),
      counters,
      transport,
    ]);
  }

  /* ── 4. GB-style Control Bar + Smart Controls Deck Header ── */
  function buildGbSection() {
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
    const onSmartCtl = () => toggleBottomTab('devices');
    const onEditor = () => toggleBottomTab('clip');
    const onCycle = () => {
      if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop();
      syncToolbarState();
    };
    const onMetro = () => {
      if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro();
      syncToolbarState();
    };

    const gbTempoVal = createEl('span', { id: 'gbLcdTempo', className: 'emu-lcd-val num', textContent: '92' });
    const gbTempoBtn = createEl('button', {
      type: 'button',
      className: 'emu-lcd-seg emu-lcd-btn',
      title: 'Tempo — click to edit',
      onClick: () => editEmuTempo(gbTempoBtn, gbTempoVal),
    }, [
      gbTempoVal,
      createEl('span', { className: 'emu-lcd-lbl', textContent: 'TEMPO' }),
    ]);

    const gbSigVal = createEl('span', { id: 'gbLcdSig', className: 'emu-lcd-val num', textContent: getTimeSigText() });
    const gbKeyBtn = createEl('button', {
      type: 'button',
      className: 'emu-lcd-seg emu-lcd-btn',
      title: 'Time Signature & Key — click for Key, Shift+click for Time Signature',
      onClick: (ev) => {
        if (ev && ev.shiftKey) editEmuMeter(gbKeyBtn, gbSigVal);
        else openEmuSongKeyPop(gbKeyBtn);
      },
    }, [
      gbSigVal,
      createEl('span', { id: 'gbLcdKey', className: 'emu-lcd-lbl', textContent: getKeyText() }),
    ]);

    const lcd = createEl('div', { id: 'gbLcd', className: 'emu-lcd emu-gb-lcd', 'aria-label': 'GB-style LCD Display' }, [
      createEl('div', { className: 'emu-lcd-seg emu-lcd-pos' }, [
        createEl('span', { className: 'emu-lcd-col' }, [
          createEl('span', { id: 'gbLcdBar', className: 'emu-lcd-val num', textContent: '001' }),
          createEl('span', { className: 'emu-lcd-lbl', textContent: 'BAR' }),
        ]),
        createEl('span', { className: 'emu-lcd-col' }, [
          createEl('span', { id: 'gbLcdBeat', className: 'emu-lcd-val num', textContent: '1' }),
          createEl('span', { className: 'emu-lcd-lbl', textContent: 'BEAT' }),
        ]),
      ]),
      createEl('span', { className: 'emu-lcd-div', 'aria-hidden': 'true' }),
      gbTempoBtn,
      createEl('span', { className: 'emu-lcd-div', 'aria-hidden': 'true' }),
      gbKeyBtn,
    ]);

    const masterVol = createEl('div', { className: 'emu-vol-wrap', title: 'Master Volume' }, [
      makeSvg('volume', 13),
      createEl('input', {
        type: 'range',
        id: 'gbMasterVol',
        className: 'emu-vol-slider',
        min: '0',
        max: '100',
        value: String(lastMasterVolPct),
        'aria-label': 'Master Volume',
        onInput: (ev) => setMasterVolumePct(ev.target.value),
      }),
    ]);

    return createEl('div', { className: 'emu-bar-section emu-bar-gb', 'aria-label': 'GB-style Control Bar' }, [
      createEl('div', { className: 'emu-grp emu-gb-panes', role: 'group', 'aria-label': 'Panels' }, [
        mkIconBtn('btnGbLibrary',   'library',   'Library',        'emu-gb-btn', onLibrary),
        mkIconBtn('btnGbQuickHelp', 'quickhelp', 'Quick Help',     'emu-gb-btn', onQuickHelp),
        mkIconBtn('btnGbSmartCtl',  'smartctl',  'Smart Controls', 'emu-gb-btn', onSmartCtl),
        mkIconBtn('btnGbEditor',    'scissors',  'Editors',        'emu-gb-btn', onEditor),
      ]),
      createEl('div', { className: 'emu-grp emu-gb-transport', role: 'group', 'aria-label': 'Transport' }, [
        mkIconBtn('btnGbStart', 'rew-start', 'Go to Beginning', 'emu-gb-btn', () => { if (!clickEl('#btnStart') && typeof HX.seek === 'function') HX.seek(0); }),
        mkIconBtn('btnGbRew',   'rew',       'Rewind',          'emu-gb-btn', () => stepPlayheadBars(-1)),
        mkIconBtn('btnGbFfw',   'ffw',       'Forward',         'emu-gb-btn', () => stepPlayheadBars(1)),
        mkIconBtn('btnGbStop',  'stop',      'Stop',            'emu-gb-btn', () => { if (!clickEl('#btnStop') && typeof HX.stop === 'function') HX.stop(); syncToolbarState(); }),
        mkIconBtn('btnGbPlay',  'play',      'Play',            'emu-gb-btn emu-tr-play', () => { if (!clickEl('#btnPlay') && typeof HX.toggle === 'function') HX.toggle(); syncToolbarState(); }),
        mkIconBtn('btnGbRec',   'rec',       'Record',          'emu-gb-btn emu-tr-rec', () => { if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec(); syncToolbarState(); }),
        mkIconBtn('btnGbCycle', 'loop',      'Cycle',           'emu-gb-btn emu-gb-cycle-btn', onCycle),
      ]),
      lcd,
      createEl('div', { className: 'emu-grp emu-gb-modes', role: 'group', 'aria-label': 'Tuner, Count-In and Metronome' }, [
        mkIconBtn('btnGbTuner', 'tuner', 'Tuner', 'emu-gb-btn', () => toggleEmuTuner('gbTuner')),
        createEl('button', {
          type: 'button',
          id: 'btnGbCountIn',
          className: 'emu-btn emu-gb-btn emu-countin-btn',
          'aria-pressed': 'false',
          title: 'Count-In (1234)',
          textContent: '1234',
          onClick: toggleGbCountIn,
        }),
        mkIconBtn('btnGbMetro', 'metro', 'Metronome', 'emu-gb-btn emu-metro-btn', onMetro),
      ]),
      createEl('div', { className: 'emu-grp emu-gb-right', role: 'group', 'aria-label': 'Master Volume and Media' }, [
        masterVol,
        mkIconBtn('btnGbNotes', 'notepad', 'Notepad',       'emu-gb-btn', (ev) => toggleEmuNotepad(ev && ev.currentTarget, 'Notepad')),
        mkIconBtn('btnGbLoops', 'loops',   'Loop Browser',  'emu-gb-btn', () => openBrowserCategory(/sample|loop|groove/i, 'Loop Browser')),
        mkIconBtn('btnGbMedia', 'browser', 'Media Browser', 'emu-gb-btn', () => openBrowserCategory(/file|all|audio|user/i, 'Media Browser')),
      ]),
    ]);
  }

  function buildGbSmartDeckBar() {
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

    const btnControls = createEl('button', {
      type: 'button',
      id: 'btnGbTabControls',
      className: 'emu-gb-deck-tab' + (toolState.gbSmartControlsView === 'controls' ? ' on' : ''),
      'aria-pressed': String(toolState.gbSmartControlsView === 'controls'),
      textContent: 'Controls',
      onClick: () => {
        setToolState({ gbSmartControlsView: 'controls' });
        const btm = query('#bottom');
        if (btm && btm.classList) btm.classList.remove('gb-eq-focus');
        if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
        const tabBtn = query('#bottom [data-b="devices"]');
        if (tabBtn && typeof tabBtn.click === 'function') tabBtn.click();
      },
    });
    const btnEq = createEl('button', {
      type: 'button',
      id: 'btnGbTabEq',
      className: 'emu-gb-deck-tab' + (toolState.gbSmartControlsView === 'eq' ? ' on' : ''),
      'aria-pressed': String(toolState.gbSmartControlsView === 'eq'),
      textContent: 'EQ',
      onClick: () => {
        setToolState({ gbSmartControlsView: 'eq' });
        const btm = query('#bottom');
        if (btm && btm.classList) btm.classList.add('gb-eq-focus');
        if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
        const tabBtn = query('#bottom [data-b="devices"]');
        if (tabBtn && typeof tabBtn.click === 'function') tabBtn.click();
        let eqCard = query('#chain .dev[data-cat="eq"]');
        if (!eqCard) {
          const allCards = queryAll('#chain .dev');
          eqCard = allCards.find((el) => /eq/i.test((el.querySelector && el.querySelector('.dev-t b') && el.querySelector('.dev-t b').textContent) || '')) || null;
        }
        if (eqCard && typeof eqCard.scrollIntoView === 'function') {
          eqCard.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
        }
      },
    });
    const deckTabs = createEl('div', {
      id: 'gbSmartTabs',
      className: 'emu-gb-deck-tabs',
      role: 'tablist',
      'aria-label': 'Smart Controls View',
    }, [btnControls, btnEq]);

    return createEl('div', {
      id: 'gbSmartDeckBar',
      className: 'emu-gb-smart-deck-bar',
      hidden: get() !== 'gb',
    }, [scopePill, deckTabs]);
  }

  function syncGbSmartDeck() {
    if (typeof document === 'undefined' || !document || typeof document.createElement !== 'function') return;
    if (!gbSmartDeckEl) {
      gbSmartDeckEl = query('#gbSmartDeckBar') || buildGbSmartDeckBar();
    }
    const isGb = get() === 'gb';
    gbSmartDeckEl.hidden = !isGb;

    const devRoot = query('#devices');
    const devHead = (devRoot && typeof devRoot.querySelector === 'function')
      ? devRoot.querySelector('.dev-head')
      : query('#devices .dev-head');
    const appFallback = query('#app');
    const targetParent = devHead || devRoot || appFallback;
    if (targetParent && gbSmartDeckEl.parentNode !== targetParent) {
      if (targetParent.firstChild && typeof targetParent.insertBefore === 'function') {
        targetParent.insertBefore(gbSmartDeckEl, targetParent.firstChild);
      } else if (typeof targetParent.appendChild === 'function') {
        targetParent.appendChild(gbSmartDeckEl);
      }
    }
  }

  /* ── 5. FL-style Control Bar (PAT/SONG, Transport, Tempo/Pos LCD, Playlist Tools, F5–F9 Windows) ── */
  function buildFlSection() {
    const hint = createEl('span', {
      id: 'flHintText',
      className: 'emu-fl-hint',
      textContent: 'FL-style · Playlist',
      title: 'Hint Panel',
    });

    const btnPat = createEl('button', {
      type: 'button',
      id: 'btnFlPat',
      className: 'emu-btn emu-fl-ps-btn' + (toolState.flMode === 'pat' ? ' on' : ''),
      'aria-pressed': String(toolState.flMode === 'pat'),
      title: 'Pattern Mode (L)',
      textContent: 'PAT',
      onClick: () => {
        setToolState({ flMode: 'pat' });
        if (typeof HX.setView === 'function') HX.setView('session');
        syncToolbarState();
      },
    });
    const btnSong = createEl('button', {
      type: 'button',
      id: 'btnFlSong',
      className: 'emu-btn emu-fl-ps-btn' + (toolState.flMode !== 'pat' ? ' on' : ''),
      'aria-pressed': String(toolState.flMode !== 'pat'),
      title: 'Song Mode (L)',
      textContent: 'SONG',
      onClick: () => {
        setToolState({ flMode: 'song' });
        if (typeof HX.setView === 'function') HX.setView('arrange');
        syncToolbarState();
      },
    });
    const patSong = createEl('div', { className: 'emu-fl-patsong', role: 'group', 'aria-label': 'Pattern or Song Mode' }, [btnPat, btnSong]);

    const flTempoVal = createEl('span', { id: 'flTempoVal', textContent: getTempoText() });
    const flTempoBtn = createEl('button', {
      type: 'button',
      id: 'flTempo',
      className: 'emu-fl-lcd num',
      title: 'Tempo (BPM) — click to edit',
      onClick: () => editEmuTempo(flTempoBtn, flTempoVal),
    }, [flTempoVal]);

    const flPos = createEl('span', {
      id: 'flPos',
      className: 'emu-fl-lcd num',
      title: 'Song Position (Bar:Beat:Tick)',
      textContent: '1:01:00',
    });

    const toolBtns = FL_TOOLS.map((t) => createEl('button', {
      type: 'button',
      className: 'emu-btn emu-fl-btn emu-fl-tool' + (toolState.flTool === t.id ? ' on' : ''),
      dataset: { flTool: t.id },
      'aria-pressed': String(toolState.flTool === t.id),
      title: t.label,
      textContent: t.glyph,
      onClick: () => {
        setToolState({ flTool: t.id });
        setTextIfChanged(query('#flHintText'), 'Tool: ' + t.label);
      },
    }));

    const mkWinBtn = (id, label, title, onClick) => createEl('button', {
      type: 'button',
      id,
      className: 'emu-btn emu-fl-btn emu-fl-win-btn',
      'aria-pressed': 'false',
      title,
      textContent: label,
      onClick,
    });

    const winCluster = createEl('div', { className: 'emu-fl-wins', role: 'group', 'aria-label': 'FL-style Windows' }, [
      mkWinBtn('btnFlPlaylist', 'Playlist', 'View Playlist (F5)', () => {
        if (typeof HX.setView === 'function') HX.setView('arrange');
        syncToolbarState();
      }),
      mkWinBtn('btnFlRack', 'Rack', 'View Channel Rack / Session (F6)', () => {
        if (typeof HX.setView === 'function') HX.setView('session');
        syncToolbarState();
      }),
      mkWinBtn('btnFlPianoRoll', 'Piano', 'View Piano Roll (F7)', () => {
        if (typeof HX.togglePianoRoll === 'function') HX.togglePianoRoll();
        else toggleBottomTab('clip');
        syncToolbarState();
      }),
      mkWinBtn('btnFlBrowser', 'Browser', 'View Browser (⌥F8)', () => {
        if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
        syncToolbarState();
      }),
      mkWinBtn('btnFlMixer', 'Mixer', 'View Mixer (F9)', () => {
        const nextView = HX.S && HX.S.ui && HX.S.ui.view === 'mixer' ? 'arrange' : 'mixer';
        if (typeof HX.setView === 'function') HX.setView(nextView);
        syncToolbarState();
      }),
      createEl('span', { id: 'flCpu', className: 'emu-fl-cpu num', title: 'CPU Load', textContent: getCpuText() }),
    ]);

    return createEl('div', { className: 'emu-bar-section emu-bar-fl', 'aria-label': 'FL-style Control Bar' }, [
      hint,
      patSong,
      createEl('div', { className: 'emu-grp', role: 'group', 'aria-label': 'FL Transport' }, [
        mkIconBtn('btnFlPlay', 'play', 'Play / Pause (Space)', 'emu-fl-btn emu-tr-play', () => { if (!clickEl('#btnPlay') && typeof HX.toggle === 'function') HX.toggle(); syncToolbarState(); }),
        mkIconBtn('btnFlStop', 'stop', 'Stop', 'emu-fl-btn', () => { if (!clickEl('#btnStop') && typeof HX.stop === 'function') HX.stop(); syncToolbarState(); }),
        mkIconBtn('btnFlRec',  'rec',  'Record (R)', 'emu-fl-btn emu-tr-rec', () => { if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec(); syncToolbarState(); }),
        flTempoBtn,
      ]),
      createEl('div', { className: 'emu-grp', role: 'group', 'aria-label': 'Recording Helpers' }, [
        mkIconBtn('btnFlMetro',   'metro',   'Metronome (⌘M)', 'emu-fl-btn', () => { if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro(); syncToolbarState(); }),
        createEl('button', { type: 'button', id: 'btnFlCountIn', className: 'emu-btn emu-fl-btn emu-countin-btn', 'aria-pressed': 'false', title: 'Countdown before recording', textContent: '321', onClick: toggleCountIn }),
        mkIconBtn('btnFlOverdub', 'overdub', 'Blend Recording (Overdub)', 'emu-fl-btn', () => { clickEl('#btnOverdub'); syncToolbarState(); }),
        mkIconBtn('btnFlLoop',    'loop',    'Loop Recording', 'emu-fl-btn', () => { if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop(); syncToolbarState(); }),
        mkIconBtn('btnFlKbd',     'kbd',     'Typing Keyboard to Piano Keyboard', 'emu-fl-btn', () => { clickEl('#btnMidiKbd'); syncToolbarState(); }),
      ]),
      flPos,
      createEl('div', { className: 'emu-fl-tools', role: 'group', 'aria-label': 'Playlist Tools' }, toolBtns),
      winCluster,
    ]);
  }

  /* ── 6. REAPER 7 Main Action Toolbar & Transport ── */
  function buildReaperSection() {
    const rprBpmVal = createEl('span', { id: 'reaperBpmVal', textContent: getTempoText() + ' BPM' });
    const rprBpmBtn = createEl('button', {
      type: 'button',
      id: 'reaperBpm',
      className: 'emu-rpr-num num',
      title: 'Project Tempo (BPM) — click to edit',
      onClick: () => editEmuTempo(rprBpmBtn, rprBpmVal),
    }, [rprBpmVal]);

    const rprSigVal = createEl('span', { id: 'reaperSigVal', textContent: getTimeSigText() });
    const rprSigBtn = createEl('button', {
      type: 'button',
      id: 'reaperSig',
      className: 'emu-rpr-num num',
      title: 'Time Signature — click to edit',
      onClick: () => editEmuMeter(rprSigBtn, rprSigVal),
    }, [rprSigVal]);

    const btnRipple = createEl('button', {
      type: 'button',
      id: 'btnRprRipple',
      className: 'emu-btn emu-rpr-btn',
      'aria-pressed': 'false',
      title: 'Cycle Ripple Editing (⌥P: Off / Per-Track / All Tracks)',
      textContent: 'Ripple: Off',
      onClick: () => {
        const idx = REAPER_RIPPLE_MODES.indexOf(toolState.reaperRipple);
        const next = REAPER_RIPPLE_MODES[(idx + 1) % REAPER_RIPPLE_MODES.length];
        setToolState({ reaperRipple: next });
        if (typeof HX.toast === 'function') HX.toast('Ripple Edit: ' + next);
      },
    });

    const lcd = createEl('div', { id: 'reaperLcd', className: 'emu-rpr-lcd', 'aria-label': 'REAPER Transport Readout' }, [
      createEl('span', { id: 'reaperPos', className: 'emu-rpr-pos num', textContent: '1.1.00', title: 'Edit / Play Cursor (Measures.Beats.Hundredths)' }),
      rprBpmBtn,
      rprSigBtn,
      createEl('span', { className: 'emu-rpr-rate num', textContent: '48kHz', title: 'Audio Sample Rate' }),
    ]);

    return createEl('div', { className: 'emu-bar-section emu-bar-reaper', 'aria-label': 'REAPER Main Toolbar and Transport' }, [
      createEl('div', { className: 'emu-grp', role: 'group', 'aria-label': 'Action Toolbar' }, [
        mkIconBtn('btnRprMetro', 'metro', 'Metronome (⇧⌥M)', 'emu-rpr-btn', () => { if (!clickEl('#btnMetro') && typeof HX.toggleMetro === 'function') HX.toggleMetro(); syncToolbarState(); }),
        createEl('button', {
          type: 'button',
          id: 'btnRprXfade',
          className: 'emu-btn emu-rpr-btn' + (toolState.reaperAutoXfade ? ' on' : ''),
          'aria-pressed': String(!!toolState.reaperAutoXfade),
          title: 'Auto-Crossfade Media Items (⌥X)',
          textContent: 'X-Fade',
          onClick: () => setToolState({ reaperAutoXfade: !toolState.reaperAutoXfade }),
        }),
        btnRipple,
        createEl('button', {
          type: 'button',
          id: 'btnRprSnap',
          className: 'emu-btn emu-rpr-btn',
          'aria-pressed': 'true',
          title: 'Snap to Grid (⌥S)',
          textContent: 'Snap',
          onClick: () => {
            if (!clickEl('#gridSnapBtn') && HX.arrange && typeof HX.arrange.toggleSnap === 'function') HX.arrange.toggleSnap();
            syncToolbarState();
          },
        }),
        createEl('button', {
          type: 'button',
          id: 'btnRprLock',
          className: 'emu-btn emu-rpr-btn',
          'aria-pressed': 'false',
          title: 'Item Locking (L)',
          textContent: 'Lock',
          onClick: () => setToolState({ reaperLock: !toolState.reaperLock }),
        }),
        createEl('button', {
          type: 'button',
          id: 'btnRprEnv',
          className: 'emu-btn emu-rpr-btn',
          'aria-pressed': 'false',
          title: 'Toggle Track Envelopes',
          textContent: 'Env',
          onClick: () => {
            if (typeof HX.toggleAutomation === 'function') HX.toggleAutomation();
            else clickEl('#btnAutoArm');
            syncToolbarState();
          },
        }),
      ]),
      createEl('span', { className: 'emu-sep', 'aria-hidden': 'true' }),
      createEl('div', { className: 'emu-grp', role: 'group', 'aria-label': 'REAPER Transport' }, [
        mkIconBtn('btnRprStart',  'rew-start', 'Go to Start of Project (Home)', 'emu-rpr-btn', () => { if (!clickEl('#btnStart') && typeof HX.seek === 'function') HX.seek(0); }),
        mkIconBtn('btnRprRew',    'rew',       'Rewind 1 Measure', 'emu-rpr-btn', () => stepPlayheadBars(-1)),
        mkIconBtn('btnRprPlay',   'play',      'Play / Stop (Space)', 'emu-rpr-btn emu-tr-play', () => { if (!clickEl('#btnPlay') && typeof HX.toggle === 'function') HX.toggle(); syncToolbarState(); }),
        mkIconBtn('btnRprStop',   'stop',      'Stop', 'emu-rpr-btn', () => { if (!clickEl('#btnStop') && typeof HX.stop === 'function') HX.stop(); syncToolbarState(); }),
        mkIconBtn('btnRprFfw',    'ffw',       'Forward 1 Measure', 'emu-rpr-btn', () => stepPlayheadBars(1)),
        mkIconBtn('btnRprRec',    'rec',       'Record (⌘R)', 'emu-rpr-btn emu-tr-rec', () => { if (!clickEl('#btnRec') && typeof HX.toggleRec === 'function') HX.toggleRec(); syncToolbarState(); }),
        mkIconBtn('btnRprRepeat', 'loop',      'Toggle Repeat (R)', 'emu-rpr-btn', () => { if (!clickEl('#btnLoop') && typeof HX.toggleLoop === 'function') HX.toggleLoop(); syncToolbarState(); }),
      ]),
      lcd,
      createEl('div', { className: 'emu-grp emu-rpr-right', role: 'group', 'aria-label': 'REAPER Docker Views' }, [
        createEl('button', {
          type: 'button',
          id: 'btnRprMixer',
          className: 'emu-btn emu-rpr-btn',
          'aria-pressed': 'false',
          title: 'Toggle Mixer (⌘M)',
          textContent: 'Mixer',
          onClick: () => {
            const nextView = HX.S && HX.S.ui && HX.S.ui.view === 'mixer' ? 'arrange' : 'mixer';
            if (typeof HX.setView === 'function') HX.setView(nextView);
            syncToolbarState();
          },
        }),
        createEl('button', {
          type: 'button',
          id: 'btnRprFx',
          className: 'emu-btn emu-rpr-btn',
          'aria-pressed': 'false',
          title: 'Track FX Chain',
          textContent: 'FX',
          onClick: () => toggleBottomTab('devices'),
        }),
        createEl('button', {
          type: 'button',
          id: 'btnRprMedia',
          className: 'emu-btn emu-rpr-btn',
          'aria-pressed': 'false',
          title: 'Media Explorer (⌘⌥X)',
          textContent: 'Media',
          onClick: () => {
            if (!clickEl('#togBrowser') && typeof HX.toggleBrowser === 'function') HX.toggleBrowser();
            syncToolbarState();
          },
        }),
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
      const curEmu = get();
      if (curEmu === 'logic' || logicTracksBarEl) ensureLogicTracksBar();
      if (curEmu === 'logic' || logicInspectorEl) ensureLogicInspectorPane();
      if (curEmu === 'gb' || gbSmartDeckEl) syncGbSmartDeck();
      return toolbarEl;
    }

    const appEl = query('#app');
    const host = appEl || query('#main') || query('.main');
    if (!host) return null;

    const bar = createEl('div', {
      id: 'emulatorToolbar',
      className: 'emu-toolbar',
      role: 'toolbar',
      'aria-label': 'DAW Emulator Control Bar',
      hidden: isDefault(),
    }, [
      buildAbletonSection(),
      buildPtSection(),
      buildLogicSection(),
      buildGbSection(),
      buildFlSection(),
      buildReaperSection(),
    ]);

    const topbarEl = query('.topbar');
    const sidecolEl = query('#sidecol');
    const mainEl = query('#main');
    if (topbarEl && topbarEl.parentNode === host) {
      host.insertBefore(bar, topbarEl.nextSibling);
    } else if (sidecolEl && sidecolEl.parentNode === host) {
      host.insertBefore(bar, sidecolEl);
    } else if (mainEl && mainEl.parentNode === host) {
      host.insertBefore(bar, mainEl);
    } else if (host.firstChild) {
      host.insertBefore(bar, host.firstChild);
    } else {
      host.appendChild(bar);
    }

    toolbarEl = bar;
    ensureLogicTracksBar();
    ensureLogicInspectorPane();
    syncGbSmartDeck();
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

  function syncBottomPanelContext() {
    const cur = get();
    const devRoot = query('#devices');
    if (devRoot && devRoot.dataset) {
      const bTab = (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices';
      devRoot.dataset.emuBottomTab = bTab;
      if (cur === 'logic' || cur === 'gb') {
        devRoot.dataset.emuPanel = 'smart-controls';
      } else if (cur === 'pt') {
        devRoot.dataset.emuPanel = 'inserts';
      } else {
        delete devRoot.dataset.emuPanel;
      }
    }
    const devTabBtn = query('#devices .dev-head .seg button[data-b="devices"]');
    if (devTabBtn) {
      const label = (cur === 'logic' || cur === 'gb')
        ? 'Smart Controls'
        : (cur === 'pt' ? 'Inserts' : (cur === 'reaper' ? 'FX Chain' : 'Devices'));
      setTextIfChanged(devTabBtn, label);
    }
    const clipTabBtn = query('#devices .dev-head .seg button[data-b="clip"]');
    if (clipTabBtn) {
      const clipLbl = (cur === 'logic' || cur === 'gb')
        ? 'Editors'
        : (cur === 'fl' ? 'Piano Roll' : (cur === 'reaper' ? 'MIDI Editor' : 'Clip'));
      setTextIfChanged(clipTabBtn, clipLbl);
    }
  }

  function installGbViewGuard() {
    if (typeof HX.setView !== 'function' || HX.setView._emuGbGuarded) return;
    const origSetView = HX.setView;
    const guarded = function (v) {
      if (get() === 'gb' && (v === 'mixer' || v === 'session')) {
        return origSetView.call(this, 'arrange');
      }
      return origSetView.apply(this, arguments);
    };
    guarded._emuGbGuarded = true;
    HX.setView = guarded;
  }

  let flRackEl = null;
  const flRackSteps = Object.create(null);

  function getFlStepsForTrack(t, idx) {
    if (!flRackSteps[t.id]) {
      const arr = new Array(16).fill(false);
      if (idx === 0) [0, 4, 8, 12].forEach((i) => { arr[i] = true; });
      else if (idx === 1) [2, 6, 10, 14].forEach((i) => { arr[i] = true; });
      else if (idx === 3) [4, 12].forEach((i) => { arr[i] = true; });
      else if (idx === 4) [0, 2, 4, 6, 8, 10, 12, 14].forEach((i) => { arr[i] = true; });
      flRackSteps[t.id] = arr;
    }
    return flRackSteps[t.id];
  }

  /* keep FL Channel Rack pan knobs turning live while a pan is dragged (rack rows only rebuild on session changes) */
  if (typeof HX.on === 'function') {
    HX.on('param', (op) => {
      if (!op || op.param !== 'pan' || !flRackEl || flRackEl.hidden) return;
      const k = flRackEl.querySelector('.fl-rack-pan[data-track-id="' + String(op.trackId).replace(/"/g, '') + '"]');
      const tr = k && typeof HX.track === 'function' ? HX.track(op.trackId) : null;
      if (!k || !tr) return;
      const v = typeof tr.pan === 'number' ? tr.pan : 0;
      k.style.setProperty('--fl-pan', String(v));
      k.setAttribute('aria-valuenow', String(v));
    });
  }

  function syncFlChannelRack() {
    const cur = get();
    const curView = (HX.S && HX.S.ui && HX.S.ui.view) || '';
    const host = query('#viewSession');
    if (!host) return;
    const show = cur === 'fl' && curView === 'session';
    if (host.classList) host.classList.toggle('has-fl-rack', show);
    if (!show) {
      if (flRackEl) flRackEl.hidden = true;
      return;
    }
    if (!flRackEl || flRackEl.parentNode !== host) {
      flRackEl = query('#flChannelRackPane') || createEl('div', {
        id: 'flChannelRackPane',
        className: 'emu-fl-rack',
        role: 'region',
        'aria-label': 'FL-style Channel Rack',
      });
      if (flRackEl.parentNode !== host) host.appendChild(flRackEl);
    }
    flRackEl.hidden = false;
    const tracks = (HX.S && HX.S.session && Array.isArray(HX.S.session.tracks)) ? HX.S.session.tracks : [];
    const selId = (HX.S && HX.S.ui && HX.S.ui.trackId) || '';
    const patNum = (toolState.flPattern || 1);

    flRackEl.innerHTML = '';
    const flSwingVal = Number(toolState.flSwing || 0);
    const flGroupVal = String(toolState.flGroup || 'All');
    const swingLbl = createEl('span', { className: 'fl-rack-swing-lbl', textContent: 'Swing ' + flSwingVal + '%' });
    const swingSlider = createEl('input', {
      type: 'range',
      className: 'fl-rack-swing',
      min: '0',
      max: '100',
      step: '1',
      value: String(flSwingVal),
      'aria-label': 'Channel Rack Swing',
      onInput: (ev) => {
        const v = parseInt(ev.target.value, 10) || 0;
        toolState.flSwing = v;
        swingLbl.textContent = 'Swing ' + v + '%';
      },
    });
    const grpSel = createEl('select', {
      className: 'fl-rack-group-sel',
      'aria-label': 'Channel Rack filter group',
      onChange: (ev) => {
        toolState.flGroup = ev.target.value;
        syncFlChannelRack();
      },
    }, ['All', 'Audio', 'MIDI / Synth'].map((g) => createEl('option', { value: g, selected: g === flGroupVal, textContent: g })));
    const hdr = createEl('div', { className: 'fl-rack-hdr' }, [
      createEl('span', { className: 'fl-rack-title', textContent: 'Channel rack — Pattern ' + patNum }),
      grpSel,
      createEl('div', { className: 'fl-rack-swing-wrap' }, [swingLbl, swingSlider]),
      createEl('div', { className: 'fl-rack-hdr-ctls' }, [
        createEl('button', {
          type: 'button', className: 'fl-rack-btn', textContent: '− Pat',
          onClick: () => { toolState.flPattern = Math.max(1, (toolState.flPattern || 1) - 1); syncFlChannelRack(); },
        }),
        createEl('span', { className: 'fl-rack-pat-badge', textContent: 'PAT ' + patNum }),
        createEl('button', {
          type: 'button', className: 'fl-rack-btn', textContent: '+ Pat',
          onClick: () => { toolState.flPattern = Math.min(16, (toolState.flPattern || 1) + 1); syncFlChannelRack(); },
        }),
        createEl('button', {
          type: 'button', className: 'fl-rack-btn', textContent: 'Piano Roll (F7)',
          onClick: () => toggleBottomTab('clip'),
        }),
        createEl('button', {
          type: 'button', className: 'fl-rack-btn primary', textContent: '+ Channel',
          onClick: () => { if (typeof HX.addTrack === 'function') HX.addTrack('midi'); },
        }),
      ]),
    ]);
    flRackEl.appendChild(hdr);

    const list = createEl('div', { className: 'fl-rack-rows' });
    tracks.forEach((t, idx) => {
      if (!t || t.isMaster || t.isReturn) return;
      if (flGroupVal === 'Audio' && t.kind === 'midi') return;
      if (flGroupVal === 'MIDI / Synth' && t.kind !== 'midi') return;
      const steps = getFlStepsForTrack(t, idx);
      const isSel = t.id === selId;
      const led = createEl('button', {
        type: 'button',
        className: 'fl-rack-led' + (!t.mute ? ' on' : ''),
        title: (t.mute ? 'Unmute ' : 'Mute ') + t.name,
        'aria-pressed': String(!t.mute),
        onClick: () => { if (typeof HX.edit === 'function') HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name); syncFlChannelRack(); },
      });
      const vol = createEl('input', {
        type: 'range', className: 'fl-rack-vol', min: '0', max: '1', step: '0.01',
        value: String(HX.dbToPos ? HX.dbToPos(t.faderDb) : 0.75),
        'aria-label': t.name + ' volume',
        onInput: (ev) => {
          const db = HX.posToDb ? Math.round(HX.posToDb(parseFloat(ev.target.value)) * 10) / 10 : 0;
          if (typeof HX.edit === 'function') HX.edit({ trackId: t.id, param: 'fader' }, db, t.name + ' volume');
        },
      });
      const panVal = typeof t.pan === 'number' ? t.pan : 0;
      const panKnob = createEl('span', {
        className: 'fl-rack-pan', role: 'slider', tabindex: '0',
        'aria-label': t.name + ' pan', 'aria-valuemin': '-1', 'aria-valuemax': '1', 'aria-valuenow': String(panVal),
        'data-track-id': t.id,
        title: 'Pan ' + (HX.fmtPan ? HX.fmtPan(panVal) : panVal) + ' · drag up/down, double-click = centre',
      });
      panKnob.style.setProperty('--fl-pan', String(panVal));
      if (typeof HX.bindDrag === 'function') {
        HX.bindDrag(panKnob, () => ({ trackId: t.id, param: 'pan' }), { min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0, label: (op, v) => t.name + ' pan ' + (HX.fmtPan ? HX.fmtPan(v) : v) });
      }
      const mixNum = createEl('span', { className: 'fl-rack-mixnum', title: 'Mixer Track ' + (idx + 1), textContent: String(idx + 1) });
      const chBtn = createEl('button', {
        type: 'button',
        className: 'fl-rack-ch' + (isSel ? ' sel' : ''),
        textContent: t.name || ('Channel ' + (idx + 1)),
        onClick: () => { if (typeof HX.select === 'function') HX.select(t.id); syncFlChannelRack(); },
      });
      chBtn.style.borderLeftColor = t.color || '#ffaa5c';

      const stepGrid = createEl('div', { className: 'fl-rack-steps', role: 'group', 'aria-label': t.name + ' 16-step sequencer' });
      for (let s = 0; s < 16; s++) {
        const beatGrp = Math.floor(s / 4) % 2 === 1 ? ' alt' : '';
        const sb = createEl('button', {
          type: 'button',
          className: 'fl-step' + beatGrp + (steps[s] ? ' on' : ''),
          'aria-label': t.name + ' step ' + (s + 1),
          'aria-pressed': String(!!steps[s]),
          onClick: () => { steps[s] = !steps[s]; sb.classList.toggle('on', steps[s]); sb.setAttribute('aria-pressed', String(steps[s])); },
        });
        stepGrid.appendChild(sb);
      }

      list.appendChild(createEl('div', { className: 'fl-rack-row' + (isSel ? ' sel' : '') }, [
        led, panKnob, vol, mixNum, chBtn, stepGrid,
      ]));
    });
    flRackEl.appendChild(list);
  }

  function syncToolbarState() {
    const bar = toolbarEl || query('#emulatorToolbar');
    if (!bar) return;
    const cur = get();
    bar.hidden = cur === 'default';
    if (bar.dataset) bar.dataset.emulator = cur;

    const ltb = logicTracksBarEl || query('#logicTracksBar');
    if (ltb) {
      const inMixer = !!(HX.S && HX.S.ui && HX.S.ui.view === 'mixer');
      ltb.hidden = cur !== 'logic' || inMixer;
    }

    const arrTop = query('.arr-top');
    if (cur === 'default') {
      if (arrTop && arrTop.dataset) delete arrTop.dataset.loop;
      syncGbSmartDeck();
      syncBottomPanelContext();
      syncLogicInspector();
      return;
    }

    const btnPlay = query('#btnPlay');
    const playing = !!(HX.T && HX.T.playing) || !!(btnPlay && btnPlay.classList && btnPlay.classList.contains('on'));
    const btnRec = query('#btnRec');
    const recording = !!(HX.T && HX.T.rec) || !!(btnRec && btnRec.classList && btnRec.classList.contains('on'));
    const btnLoop = query('#btnLoop');
    const loopOn = !!(HX.S && HX.S.session && HX.S.session.loop && HX.S.session.loop.on)
      || !!(HX.S && HX.S.transport && HX.S.transport.loop)
      || !!(btnLoop && btnLoop.classList && btnLoop.classList.contains('on'));
    const btnMetro = query('#btnMetro');
    const metroOn = !!(HX.T && HX.T.metro) || !!(btnMetro && btnMetro.classList && btnMetro.classList.contains('on'));
    const ciSel = query('#topCountIn');
    const ciVal = ciSel ? String(ciSel.value || '0') : String((HX.S && HX.S.ui && HX.S.ui.countIn) || '0');
    const ciOn = ciVal !== '0';
    const togBr = query('#togBrowser');
    const brOn = !!(togBr && togBr.classList && togBr.classList.contains('on'));
    const togDev = query('#togDevices');
    const appEl = query('#app');
    const bottomOn = (HX.S && HX.S.ui && typeof HX.S.ui.bottomOpen === 'boolean')
      ? !!HX.S.ui.bottomOpen
      : (togDev && togDev.classList && togDev.classList.contains('on'))
        || !!(appEl && appEl.classList && !appEl.classList.contains('bottom-min') && !togDev);
    const bottomTab = (HX.S && HX.S.ui && HX.S.ui.bottom) || 'devices';
    const snapBtn = query('#gridSnapBtn');
    const snapOn = snapBtn ? snapBtn.classList.contains('on') : !!(HX.S && HX.S.ui && HX.S.ui.snap !== false);
    const curView = (HX.S && HX.S.ui && HX.S.ui.view) || 'arrange';

    if (arrTop && arrTop.dataset) {
      if (cur === 'logic' || cur === 'gb') arrTop.dataset.loop = loopOn ? '1' : '0';
      else delete arrTop.dataset.loop;
    }

    if (cur === 'pt') {
      if (typeof bar.querySelectorAll === 'function') {
        bar.querySelectorAll('[data-pt-mode]').forEach((b) => {
          setBtnState(b, b.dataset.ptMode === toolState.ptMode);
        });
        bar.querySelectorAll('[data-pt-tool]').forEach((b) => {
          const t = b.dataset.ptTool;
          const on = t === toolState.ptTool
            || (toolState.ptTool === 'smart' && (t === 'trim' || t === 'selector' || t === 'grabber'));
          setBtnState(b, on);
        });
        bar.querySelectorAll('[data-pt-zoom-preset]').forEach((b) => {
          b.classList.toggle('on', Number(b.dataset.ptZoomPreset) === toolState.ptZoomPreset);
        });
      }
      setBtnState(query('#btnPtFocus'), !!toolState.ptKeyboardFocus);
      setBtnState(query('#btnPtFollow'), !!toolState.ptInsertionFollowsPlayback);
      setBtnState(query('#btnPtTabTrans'), !!toolState.ptTabToTransient);
      setBtnState(query('#btnPtLinkEdit'), !!toolState.ptLinkTimelineEdit);
      setBtnState(query('#btnPtPlay'), playing);
      setBtnState(query('#btnPtRec'), recording);
      setBtnState(query('#btnPtLoop'), loopOn);
      setBtnState(query('#btnPtCountIn'), ciOn);
      setBtnState(query('#btnPtClick'), metroOn);
      const ptGrid = query('#ptGridVal');
      const tripBtn = query('#gridTripletBtn');
      const divSel = query('#gridDivSel');
      let gridText = '1/16';
      if (snapBtn && snapBtn.classList && !snapBtn.classList.contains('on')) gridText = 'Off';
      else if (divSel && divSel.options && divSel.selectedIndex >= 0) {
        const lbl = (divSel.options[divSel.selectedIndex].textContent || divSel.value || '1/16').trim();
        gridText = lbl + (tripBtn && tripBtn.classList && tripBtn.classList.contains('on') ? 'T' : '');
      }
      setTextIfChanged(ptGrid, gridText);
    } else if (cur === 'logic') {
      const logicMain = query('#logicMainTool');
      if (logicMain && logicMain.value !== toolState.logicMainTool) logicMain.value = toolState.logicMainTool;
      const logicCmd = query('#logicCmdTool');
      if (logicCmd && logicCmd.value !== toolState.logicCmdTool) logicCmd.value = toolState.logicCmdTool;
      setBtnState(query('#btnLogicLibrary'), brOn);
      setBtnState(query('#btnLogicInspector'), !!toolState.logicInspectorOpen);
      setBtnState(query('#btnLogicQuickHelp'), !!toolState.logicQuickHelp);
      setBtnState(query('#btnLogicSmartCtl'), bottomOn && bottomTab === 'devices');
      setBtnState(query('#btnLogicMixer'), curView === 'mixer');
      setBtnState(query('#btnLogicEditor'), bottomOn && bottomTab === 'clip');
      setBtnState(query('#btnLogicPlay'), playing);
      setBtnState(query('#btnLogicRec'), recording);
      setBtnState(query('#btnLogicCycle'), loopOn);
      const btnOvdb = query('#btnOverdub');
      setBtnState(query('#btnLogicReplace'), !!(btnOvdb && btnOvdb.classList && btnOvdb.classList.contains('on')));
      const anySolo = !!(HX.S && HX.S.session && Array.isArray(HX.S.session.tracks) && HX.S.session.tracks.some((t) => t && t.solo));
      setBtnState(query('#btnLogicSolo'), anySolo);
      setBtnState(query('#btnLogicTuner'), !!toolState.logicTuner);
      setBtnState(query('#btnLogicCountIn'), ciOn);
      setBtnState(query('#btnLogicMetro'), metroOn);
      setBtnState(query('#btnLogicSnap'), snapOn);
      const masterTrack = HX.S && HX.S.session && HX.S.session.master;
      if (masterTrack && typeof masterTrack.faderDb === 'number') {
        const mPct = String(dbToVolPct(masterTrack.faderDb));
        const lVol = query('#logicMasterVol');
        if (lVol && document.activeElement !== lVol && lVol.value !== mPct) lVol.value = mPct;
      }
    } else if (cur === 'ableton') {
      const inSession = curView === 'session';
      setBtnState(query('#btnAblDraw'), !!toolState.abletonDraw);
      setBtnState(query('#btnAblAuto'), !!toolState.abletonAuto);
      setBtnState(query('#btnAblSession'), inSession);
      setBtnState(query('#btnAblArrange'), !inSession);
      setBtnState(query('#btnAblPlay'), playing);
      setBtnState(query('#btnAblRec'), recording);
      setBtnState(query('#btnAblLoop'), loopOn);
      setBtnState(query('#btnAblMetro'), metroOn);
      const btnFollow = query('#btnFollow');
      setBtnState(query('#btnAblFollow'), !!(btnFollow && btnFollow.classList && btnFollow.classList.contains('on')));
      const btnLink = query('#btnLink');
      setBtnState(query('#btnAblLink'), !!(btnLink && btnLink.classList && btnLink.classList.contains('on')));
      const btnOverdub = query('#btnOverdub');
      setBtnState(query('#btnAblOverdub'), !!(btnOverdub && btnOverdub.classList && btnOverdub.classList.contains('on')));
      const btnPunchIn = query('#btnPunchIn');
      setBtnState(query('#btnAblPunchIn'), !!(btnPunchIn && btnPunchIn.classList && btnPunchIn.classList.contains('on')));
      const btnPunchOut = query('#btnPunchOut');
      setBtnState(query('#btnAblPunchOut'), !!(btnPunchOut && btnPunchOut.classList && btnPunchOut.classList.contains('on')));
      const btnMidiKbd = query('#btnMidiKbd');
      setBtnState(query('#btnAblKbd'), !!(btnMidiKbd && btnMidiKbd.classList && btnMidiKbd.classList.contains('on')));
      const btnKeyMap = query('#btnKeyMap');
      setBtnState(query('#btnAblKey'), !!(btnKeyMap && btnKeyMap.classList && btnKeyMap.classList.contains('on')));
      const btnMidiMap = query('#btnMidiMap');
      setBtnState(query('#btnAblMidi'), !!(btnMidiMap && btnMidiMap.classList && btnMidiMap.classList.contains('on')));
      const ablGrid = query('#ablGridLabel');
      const tripBtn = query('#gridTripletBtn');
      const divSel = query('#gridDivSel');
      let gridText = '1/16';
      if (snapBtn && snapBtn.classList && !snapBtn.classList.contains('on')) gridText = 'Off';
      else if (divSel && divSel.options && divSel.selectedIndex >= 0) {
        const lbl = (divSel.options[divSel.selectedIndex].textContent || divSel.value || '1/16').trim();
        gridText = lbl + (tripBtn && tripBtn.classList && tripBtn.classList.contains('on') ? 'T' : '');
      }
      setTextIfChanged(ablGrid, gridText === 'Off' ? 'Grid Off' : gridText);
    } else if (cur === 'gb') {
      setBtnState(query('#btnGbLibrary'), brOn);
      const eb = HX.emulatorBehaviors;
      const qhOn = (eb && typeof eb.isGbQuickHelpOpen === 'function')
        ? !!eb.isGbQuickHelpOpen()
        : !!toolState.gbQuickHelp;
      setBtnState(query('#btnGbQuickHelp'), qhOn);
      setBtnState(query('#btnGbSmartCtl'), bottomOn && bottomTab === 'devices');
      setBtnState(query('#btnGbEditor'), bottomOn && bottomTab === 'clip');
      setBtnState(query('#btnGbPlay'), playing);
      setBtnState(query('#btnGbRec'), recording);
      setBtnState(query('#btnGbCycle'), loopOn);
      setBtnState(query('#btnGbCountIn'), ciOn);
      setBtnState(query('#btnGbMetro'), metroOn);
      setBtnState(query('#btnGbTuner'), !!toolState.gbTuner);
      const masterTrack = HX.S && HX.S.session && HX.S.session.master;
      if (masterTrack && typeof masterTrack.faderDb === 'number') {
        const mPct = String(dbToVolPct(masterTrack.faderDb));
        const gVol = query('#gbMasterVol');
        if (gVol && document.activeElement !== gVol && gVol.value !== mPct) gVol.value = mPct;
      }
      const gbScopeTrack = query('#btnGbScopeTrack');
      const gbScopeMaster = query('#btnGbScopeMaster');
      if (gbScopeTrack || gbScopeMaster) {
        const masterId = HX.S && HX.S.session && HX.S.session.master ? HX.S.session.master.id : null;
        const onMaster = masterId && HX.S && HX.S.ui && HX.S.ui.trackId === masterId
          ? true
          : toolState.gbSmartControlsTab === 'master';
        setBtnState(gbScopeTrack, !onMaster);
        setBtnState(gbScopeMaster, !!onMaster);
      }
      setBtnState(query('#btnGbTabControls'), toolState.gbSmartControlsView === 'controls');
      setBtnState(query('#btnGbTabEq'), toolState.gbSmartControlsView === 'eq');
    } else if (cur === 'fl') {
      const flHintMap = {
        arrange: 'FL-style · Playlist',
        session: 'FL-style · Channel Rack',
        mixer: 'FL-style · Mixer',
        review: 'FL-style · Mix Review',
        dj: 'FL-style · Performance',
        looper: 'FL-style · Looper',
        modular: 'FL-style · Patcher',
      };
      setTextIfChanged(query('#flHintText'), flHintMap[curView] || 'FL-style · Playlist');
      const btnOverdub = query('#btnOverdub');
      const btnMidiKbd = query('#btnMidiKbd');
      setBtnState(query('#btnFlPat'), toolState.flMode === 'pat');
      setBtnState(query('#btnFlSong'), toolState.flMode !== 'pat');
      setBtnState(query('#btnFlPlay'), playing);
      setBtnState(query('#btnFlRec'), recording);
      setBtnState(query('#btnFlMetro'), metroOn);
      setBtnState(query('#btnFlCountIn'), ciOn);
      setBtnState(query('#btnFlOverdub'), !!(btnOverdub && btnOverdub.classList && btnOverdub.classList.contains('on')));
      setBtnState(query('#btnFlLoop'), loopOn);
      setBtnState(query('#btnFlKbd'), !!(btnMidiKbd && btnMidiKbd.classList && btnMidiKbd.classList.contains('on')));
      setBtnState(query('#btnFlPlaylist'), curView === 'arrange');
      setBtnState(query('#btnFlRack'), curView === 'session');
      setBtnState(query('#btnFlPianoRoll'), bottomOn && bottomTab === 'clip');
      setBtnState(query('#btnFlBrowser'), brOn);
      setBtnState(query('#btnFlMixer'), curView === 'mixer');
      if (typeof bar.querySelectorAll === 'function') {
        bar.querySelectorAll('[data-fl-tool]').forEach((b) => {
          setBtnState(b, b.dataset.flTool === toolState.flTool);
        });
      }
    } else if (cur === 'reaper') {
      setBtnState(query('#btnRprMetro'), metroOn);
      setBtnState(query('#btnRprXfade'), !!toolState.reaperAutoXfade);
      const rprRip = query('#btnRprRipple');
      if (rprRip) {
        setTextIfChanged(rprRip, 'Ripple: ' + (toolState.reaperRipple || 'Off'));
        setBtnState(rprRip, toolState.reaperRipple && toolState.reaperRipple !== 'Off');
      }
      setBtnState(query('#btnRprSnap'), snapOn);
      setBtnState(query('#btnRprLock'), !!toolState.reaperLock);
      setBtnState(query('#btnRprEnv'), !!(HX.auto && HX.auto.mode));
      setBtnState(query('#btnRprPlay'), playing);
      setBtnState(query('#btnRprRec'), recording);
      setBtnState(query('#btnRprRepeat'), loopOn);
      setBtnState(query('#btnRprMixer'), curView === 'mixer');
      setBtnState(query('#btnRprFx'), bottomOn && bottomTab === 'devices');
      setBtnState(query('#btnRprMedia'), brOn);
    }

    if (cur === 'gb' || gbSmartDeckEl) syncGbSmartDeck();
    syncBottomPanelContext();
    if (cur === 'logic' || logicInspectorEl) syncLogicInspector();
    if (cur === 'fl' || flRackEl) syncFlChannelRack();
    if (cur === 'pt') syncPtCounters();
  }

  function syncUI() {
    const cur = get();
    const def = getDef(cur);

    ensureMenuItems();

    const btn = query('#btnEmulatorMenu');
    if (btn) {
      btn.textContent = cur === 'default'
        ? 'Layout ▾'
        : 'Layout: ' + def.shortName + ' ▾';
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
        pill.textContent = def.name;
        if (pill.dataset) pill.dataset.emulator = cur;
      } else {
        pill.textContent = '';
        if (pill.dataset) delete pill.dataset.emulator;
      }
    }

    ensureToolbar();
    syncToolbarState();
    syncAppbar();
  }

  function isFullyOnScreen(el) {
    if (!el || el.hidden || typeof el.getClientRects !== 'function' || !el.getClientRects().length) return false;
    if (typeof getComputedStyle === 'function' && getComputedStyle(el).visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    const vw = typeof rootWin.innerWidth === 'number' && rootWin.innerWidth > 0 ? rootWin.innerWidth : Infinity;
    return r.left >= -1 && r.right <= vw + 1;
  }

  /* The views a layout's own control bar switches (and that are on screen right now), e.g. { arrange: '#btnAblArrange' } */
  function ownViewSwitches(id) {
    const emu = validId(id != null ? id : get());
    const map = emu === 'default' ? {} : (EMU_OWN_VIEW_SWITCHES[emu] || {});
    const out = {};
    Object.keys(map).forEach((view) => {
      if (isFullyOnScreen(query(map[view]))) out[view] = map[view];
    });
    return out;
  }

  /* HypnoDAW view tabs: hide the ones the layout's own control bar already has */
  function syncAppbarViewTabs() {
    const tabs = query('#emuViewTabs');
    if (!tabs || typeof tabs.querySelectorAll !== 'function') return;
    const cur = get();
    const own = ownViewSwitches(cur);
    tabs.querySelectorAll('button[data-view]').forEach((b) => {
      if (!b.dataset) return;
      if (own[b.dataset.view]) b.dataset.emuOwned = cur;
      else delete b.dataset.emuOwned;
    });
  }

  /* Create / View / Options go into the app bar's More ▾ folder while a layout is on, and back next to
     File and Edit in HypnoDAW Native. Assistant ▾ stays on the bar in every layout. */
  function syncAppbarFolders() {
    if (typeof document === 'undefined' || !document || typeof document.createComment !== 'function') return;
    const nav = query('#appNav');
    if (!nav || typeof nav.appendChild !== 'function') return;
    const emuOn = get() !== 'default';
    let changed = false;
    APPBAR_FOLDED_MENUS.forEach((id) => {
      const wrap = query('#' + id);
      if (!wrap || !wrap.dataset) return;
      const marker = appbarFoldMarkers[id];
      if (emuOn && !marker) {
        const parent = wrap.parentNode;
        if (!parent || typeof parent.insertBefore !== 'function') return;
        const m = document.createComment('hx-folded:' + id);
        parent.insertBefore(m, wrap);
        appbarFoldMarkers[id] = m;
        wrap.dataset.hxMore = '1';
        wrap.classList.add('emu-folded-menu');
        bindFoldedMenuClamp(wrap);
        nav.appendChild(wrap);
        changed = true;
      } else if (!emuOn && marker) {
        delete wrap.dataset.hxMore;
        wrap.classList.remove('emu-folded-menu');
        if (marker.parentNode) {
          marker.parentNode.insertBefore(wrap, marker);
          marker.parentNode.removeChild(marker);
        }
        delete appbarFoldMarkers[id];
        changed = true;
      }
    });
    const asst = query('#assistantMenuWrap');
    if (asst && asst.dataset) {
      const pinned = asst.dataset.pin === '1';
      if (emuOn && !pinned) { asst.dataset.pin = '1'; changed = true; }
      else if (!emuOn && pinned) { delete asst.dataset.pin; changed = true; }
    }
    if (changed && nav._hxOverflow && typeof nav._hxOverflow.reflow === 'function') {
      try { nav._hxOverflow.reflow(); } catch (_) {}
    }
  }

  /* A menu opened from the More ▾ folder is placed before its items finish filling in (they can make it
     wider), so pull it back inside the window once it has its final size. */
  function clampOpenPop(pop) {
    if (!pop || pop.hidden || typeof pop.getBoundingClientRect !== 'function') return;
    const vw = rootWin.innerWidth || 0;
    const vh = rootWin.innerHeight || 0;
    if (!vw || !vh) return;
    const r = pop.getBoundingClientRect();
    if (r.right > vw - 8 || r.left < 8) {
      pop.style.left = Math.max(8, Math.round(vw - r.width - 8)) + 'px';
      pop.style.right = 'auto';
    }
    if (r.bottom > vh - 8) {
      pop.style.maxHeight = Math.max(120, Math.floor(vh - Math.max(8, r.top) - 8)) + 'px';
      pop.style.overflowY = 'auto';
    }
  }

  function bindFoldedMenuClamp(wrap) {
    if (!wrap || wrap._hxFoldClamp || typeof wrap.querySelector !== 'function') return;
    const btn = wrap.querySelector('.top-menu-btn');
    const popId = btn && btn.getAttribute ? btn.getAttribute('aria-controls') : '';
    if (!btn || !popId || typeof btn.addEventListener !== 'function') return;
    wrap._hxFoldClamp = true;
    const raf = typeof rootWin.requestAnimationFrame === 'function' ? rootWin.requestAnimationFrame.bind(rootWin) : (fn) => setTimeout(fn, 0);
    btn.addEventListener('click', () => {
      if (!wrap.classList.contains('emu-folded-menu')) return;
      raf(() => clampOpenPop(query('#' + popId)));
    });
  }

  let appbarResyncQueued = false;
  function queueAppbarResync() {
    if (appbarResyncQueued) return;
    appbarResyncQueued = true;
    const run = () => { appbarResyncQueued = false; syncAppbarViewTabs(); };
    if (typeof rootWin.requestAnimationFrame === 'function') rootWin.requestAnimationFrame(run);
    else setTimeout(run, 0);
  }

  let appbarToolbarRO = null;
  function syncAppbar() {
    syncAppbarFolders();
    syncAppbarViewTabs();
    /* the layout's control bar can drop buttons when its size changes (named sizes, window width) */
    if (!appbarToolbarRO && toolbarEl && typeof rootWin.ResizeObserver === 'function') {
      appbarToolbarRO = new rootWin.ResizeObserver(queueAppbarResync);
      appbarToolbarRO.observe(toolbarEl);
    }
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
    if (next === prev && toolbarEl && o.force !== true) {
      return next;
    }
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
    closeEmuNotepad();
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
    } else {
      if (def.keymap && typeof HX.setKeymap === 'function') {
        HX.setKeymap(def.keymap);
      }
      if (o.keepWorkspace !== true) {
        applyWorkspaceDefaults(next);
      }
    }

    installGbViewGuard();

    // GB-style has no Mixer or Session view: switch cleanly to Arrange
    if (next === 'gb' && HX.S && HX.S.ui && (HX.S.ui.view === 'mixer' || HX.S.ui.view === 'session')) {
      if (typeof HX.setView === 'function') HX.setView('arrange');
      else clickEl('#viewTabs [data-view="arrange"]');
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
          ? 'DAW Emulator: HypnoDAW (Default)'
          : 'DAW Emulator: ' + def.name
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
      const t = ev.target;
      if (notepadPopEl && !notepadPopEl.hidden) {
        if (!t || !t.closest || (!t.closest('#emuNotepadPop') && !t.closest('#btnLogicNotes') && !t.closest('#btnGbNotes'))) {
          closeEmuNotepad();
        }
      }
      if (!pop || pop.hidden) return;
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
      if (ev.key === 'Escape' && notepadPopEl && !notepadPopEl.hidden) {
        closeEmuNotepad();
        return;
      }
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
      HX.on('bottom', () => {
        syncToolbarState();
        syncBottomPanelContext();
      });
      HX.on('devices', () => {
        syncGbSmartDeck();
        syncBottomPanelContext();
        syncLogicInspector();
      });
      HX.on('select', syncToolbarState);
      HX.on('session', syncToolbarState);
      HX.on('session-light', syncLogicInspector);
      HX.on('mode', () => {
        if (isNoEngineActive() && pop && !pop.hidden) closeMenu(false);
        syncToolbarState();
      });
    }
    if (typeof HX.onFrame === 'function') {
      let _lastFrameSig = '';
      HX.onFrame((beat) => {
        if (isDefault()) return;
        const cur = get();
        const ts = HX.S && HX.S.ui && HX.S.ui.timeSel;
        const playing = !!(HX.T && HX.T.playing);
        const sig = cur + '|' + (playing ? '1' : '0') + '|' + (typeof beat === 'number' ? Math.round(beat * 16) : -1)
          + '|' + (ts ? (ts.start + ':' + ts.end) : '')
          + '|' + (HX.S && HX.S.session ? (HX.S.session.tempo + ':' + (HX.S.session.key || '')) : '');
        if (!playing && sig === _lastFrameSig) return;
        _lastFrameSig = sig;
        syncPtCounters();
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
    installGbViewGuard();
    bindEvents();
    /* Reloading with a saved layout preset opens the same panels as switching to it (workspaceFor) */
    if (cur !== 'default') applyWorkspaceDefaults(cur);
    syncUI();
    if (cur !== 'default') {
      const def = getDef(cur);
      if (def.keymap && typeof HX.setKeymap === 'function') {
        HX.setKeymap(def.keymap);
      }
    }
  }

  function toggleLogicInspector() {
    const nextOpen = !toolState.logicInspectorOpen;
    setToolState({ logicInspectorOpen: nextOpen });
    syncLogicInspector();
    return nextOpen;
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
    workspaceFor,
    rememberThemeChoice,
    ownViewSwitches,
    syncAppbar,
    ensureToolbar,
    ensureMenuItems,
    syncUI,
    syncToolbarState,
    syncPtCounters,
    syncLogicInspector,
    toggleLogicInspector,
    syncGbSmartDeck,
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
