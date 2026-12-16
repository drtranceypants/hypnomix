/* Hypnomix · keyboard shortcuts table, DAW keymap presets, and help overlay (single source of truth). */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;

  const KEYMAP_STORAGE_KEY = 'hx_keymap';
  const DEFAULT_KEYMAP = 'ableton';
  const IS_MAC = typeof navigator === 'undefined'
    ? true
    : !/Win|Linux|X11/i.test((navigator.platform || '') + ' ' + (navigator.userAgent || ''));
  /* Safari and the desktop app's window (WebKit on a Mac): Option+Tab is the browser's own key for moving the
     focus to every button and link (plain Tab skips them there unless a system setting is changed). The app must
     never take that key, or no button can be reached from the keyboard. Chrome, Edge and Firefox are not WebKit
     here: their Tab already reaches every control, and ⌥Tab stays a view shortcut in them. */
  const OPTION_TAB_MOVES_FOCUS = IS_MAC && typeof navigator !== 'undefined'
    && /AppleWebKit/i.test(navigator.userAgent || '')
    && !/Chrome|Chromium|CriOS|Edg|OPR|FxiOS|Android/i.test(navigator.userAgent || '');
  HX.optionTabMovesFocus = () => OPTION_TAB_MOVES_FOCUS;
  const isOptionTab = (e) => !!(e && e.key === 'Tab' && e.altKey && !e.metaKey && !e.ctrlKey);
  if (OPTION_TAB_MOVES_FOCUS && typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    /* The page's key handler (js/app.js) also switches the view on Tab, with or without Option, when the focus is
       on the arrangement itself (HX.tabTogglesView). While Option+Tab is the key being handled, that answer is
       "no", so the press goes to the browser and the focus moves. The answer goes back to normal as soon as
       that one key press has been handled. */
    let optionTabDown = false;
    const optionTabDone = () => { optionTabDown = false; };
    window.addEventListener('keydown', (e) => {
      optionTabDown = isOptionTab(e);
      if (optionTabDown) setTimeout(optionTabDone, 0);
    }, true);
    const tabToggles = HX.tabTogglesView;
    if (typeof tabToggles === 'function') {
      HX.tabTogglesView = (el, popOpen) => (optionTabDown ? false : tabToggles(el, popOpen));
    }
  }

  function prettyKey(s) {
    if (IS_MAC || !s) return s;
    return String(s)
      .replace(/([⌘⌃⌥⇧]+)(?=-)/g, (_, mods) => {
        const parts = [];
        if (mods.includes('⌘') || mods.includes('⌃')) parts.push('Ctrl');
        if (mods.includes('⌥')) parts.push('Alt');
        if (mods.includes('⇧')) parts.push('Shift');
        return parts.join('+');
      })
      .replace(/[⌘⌃⌥⇧]+/g, (mods) => {
        const parts = [];
        if (mods.includes('⌘') || mods.includes('⌃')) parts.push('Ctrl');
        if (mods.includes('⌥')) parts.push('Alt');
        if (mods.includes('⇧')) parts.push('Shift');
        return parts.join('+') + '+';
      })
      .replace(/\+\+/g, '+')
      .replace(/⌫/g, 'Backspace')
      .replace(/⏎/g, 'Enter')
      .replace(/↩/g, 'Enter');
  }
  HX.prettyKey = prettyKey;

  /* 8 DAW keymap presets mapping canonical Studio actions to each DAW's standard hotkeys. */
  HX.keymaps = {
    ableton: {
      id: 'ableton',
      name: 'Ableton Live',
      actions: {
        play: { keys: 'Space', binds: ['Space'] },
        record: { keys: 'F9', binds: ['F9'] },
        loop: { keys: 'L', binds: ['L'] },
        metronome: { keys: 'O  (K)', binds: ['O', 'K'] },
        split: { keys: '⌘E', binds: ['Mod+E'] },
        mute: { keys: 'M  (0)', binds: ['M', '0'] },
        solo: { keys: 'S', binds: ['S'] },
        undo: { keys: '⌘Z', binds: ['Mod+Z'] },
        redo: { keys: '⇧⌘Z  (⌘Y)', binds: ['Mod+Shift+Z', 'Mod+Y'] },
        save: { keys: '⌘S', binds: ['Mod+S'] },
        switchView: { keys: 'Tab  (⌥Tab)', binds: ['Tab', 'Alt+Tab'] },
        addAudioTrack: { keys: '⌘T', binds: ['Mod+T'] },
        addMidiTrack: { keys: '⇧⌘T', binds: ['Mod+Shift+T'] },
        rename: { keys: '⌘R', binds: ['Mod+R'] },
        group: { keys: '⌘G', binds: ['Mod+G'] },
        deleteClip: { keys: '⌫', binds: ['Delete', 'Backspace'] },
        browser: { keys: '⌘⌥B', binds: ['Mod+Alt+B'] },
        help: { keys: '?', binds: ['?'] },
      },
    },
    logic: {
      id: 'logic',
      name: 'Logic-style',
      actions: {
        play: { keys: 'Space', binds: ['Space'] },
        record: { keys: 'R', binds: ['R'] },
        loop: { keys: 'C', binds: ['C'] },
        metronome: { keys: 'K', binds: ['K'] },
        split: { keys: '⌘T', binds: ['Mod+T'] },
        mute: { keys: 'M', binds: ['M'] },
        solo: { keys: 'S', binds: ['S'] },
        undo: { keys: '⌘Z', binds: ['Mod+Z'] },
        redo: { keys: '⇧⌘Z', binds: ['Mod+Shift+Z'] },
        save: { keys: '⌘S', binds: ['Mod+S'] },
        switchView: { keys: 'X', binds: ['X'] },
        addAudioTrack: { keys: '⌥⌘A', binds: ['Mod+Alt+A'] },
        addMidiTrack: { keys: '⌥⌘S', binds: ['Mod+Alt+S'] },
        rename: { keys: '⇧↩', binds: ['Shift+Enter'] },
        group: { keys: '⇧⌘G', binds: ['Mod+Shift+G'] },
        deleteClip: { keys: '⌫', binds: ['Delete', 'Backspace'] },
        browser: { keys: 'Y', binds: ['Y'] },
        help: { keys: '?', binds: ['?'] },
      },
    },
    gb: {
      id: 'gb',
      name: 'GB-style',
      actions: {
        play: { keys: 'Space', binds: ['Space'] },
        record: { keys: 'R', binds: ['R'] },
        loop: { keys: 'C', binds: ['C'] },
        metronome: { keys: 'K', binds: ['K'] },
        split: { keys: '⌘T', binds: ['Mod+T'] },
        mute: { keys: 'M', binds: ['M'] },
        solo: { keys: 'S', binds: ['S'] },
        undo: { keys: '⌘Z', binds: ['Mod+Z'] },
        redo: { keys: '⇧⌘Z', binds: ['Mod+Shift+Z'] },
        save: { keys: '⌘S', binds: ['Mod+S'] },
        switchView: { keys: '', binds: [] },
        addAudioTrack: { keys: '⌥⌘N', binds: ['Mod+Alt+N'] },
        addMidiTrack: { keys: '⌥⌘S', binds: ['Mod+Alt+S'] },
        rename: { keys: '⇧↩', binds: ['Shift+Enter'] },
        group: { keys: '', binds: [] },
        deleteClip: { keys: '⌫', binds: ['Delete', 'Backspace'] },
        browser: { keys: 'Y', binds: ['Y'] },
        help: { keys: '?', binds: ['?'] },
      },
    },
    pt: {
      id: 'pt',
      name: 'PT-style',
      actions: {
        play: { keys: 'Space', binds: ['Space'] },
        record: { keys: 'F12', binds: ['F12'] },
        loop: { keys: '⇧⌘L', binds: ['Mod+Shift+L'] },
        metronome: { keys: 'Num 7', binds: ['Numpad7', '7'] },
        split: { keys: '⌘E', binds: ['Mod+E'] },
        mute: { keys: '⇧M', binds: ['Shift+M'] },
        solo: { keys: '⇧S', binds: ['Shift+S'] },
        undo: { keys: '⌘Z', binds: ['Mod+Z'] },
        redo: { keys: '⇧⌘Z', binds: ['Mod+Shift+Z'] },
        save: { keys: '⌘S', binds: ['Mod+S'] },
        switchView: { keys: '⌘=', binds: ['Mod+='] },
        addAudioTrack: { keys: '⇧⌘N', binds: ['Mod+Shift+N'] },
        addMidiTrack: { keys: '⇧⌥⌘N', binds: ['Mod+Shift+Alt+N'] },
        rename: { keys: '⇧↩', binds: ['Shift+Enter'] },
        group: { keys: '⌘G', binds: ['Mod+G'] },
        deleteClip: { keys: '⌫', binds: ['Delete', 'Backspace'] },
        browser: { keys: '⌥;', binds: ['Alt+;'] },
        help: { keys: '?', binds: ['?'] },
      },
    },
    flstudio: {
      id: 'flstudio',
      name: 'FL-style',
      actions: {
        play: { keys: 'Space', binds: ['Space'] },
        record: { keys: 'R', binds: ['R'] },
        loop: { keys: 'L', binds: ['L'] },
        metronome: { keys: '⌘M', binds: ['Mod+M'] },
        split: { keys: 'C', binds: ['C'] },
        mute: { keys: 'M', binds: ['M'] },
        solo: { keys: 'S', binds: ['S'] },
        undo: { keys: '⌘Z', binds: ['Mod+Z'] },
        redo: { keys: '⌥⌘Z', binds: ['Mod+Alt+Z'] },
        save: { keys: '⌘S', binds: ['Mod+S'] },
        switchView: { keys: 'F9', binds: ['F9'] },
        addAudioTrack: { keys: '⌘T', binds: ['Mod+T'] },
        addMidiTrack: { keys: '⇧⌘T', binds: ['Mod+Shift+T'] },
        rename: { keys: 'F2', binds: ['F2'] },
        group: { keys: '⇧G', binds: ['Shift+G'] },
        deleteClip: { keys: '⌫', binds: ['Delete', 'Backspace'] },
        browser: { keys: '⌥F8', binds: ['Alt+F8'] },
        help: { keys: '?', binds: ['?'] },
      },
    },
    reaper: {
      id: 'reaper',
      name: 'REAPER',
      actions: {
        play: { keys: 'Space', binds: ['Space'] },
        record: { keys: '⌘R', binds: ['Mod+R'] },
        loop: { keys: 'R', binds: ['R'] },
        metronome: { keys: '⇧⌥M', binds: ['Shift+Alt+M'] },
        split: { keys: 'S', binds: ['S'] },
        mute: { keys: 'F5', binds: ['F5'] },
        solo: { keys: 'F6', binds: ['F6'] },
        undo: { keys: '⌘Z', binds: ['Mod+Z'] },
        redo: { keys: '⇧⌘Z', binds: ['Mod+Shift+Z'] },
        save: { keys: '⌘S', binds: ['Mod+S'] },
        switchView: { keys: '⌘M', binds: ['Mod+M'] },
        addAudioTrack: { keys: '⌘T', binds: ['Mod+T'] },
        addMidiTrack: { keys: '⇧⌘T', binds: ['Mod+Shift+T'] },
        rename: { keys: 'F2', binds: ['F2'] },
        group: { keys: 'G', binds: ['G'] },
        deleteClip: { keys: '⌫', binds: ['Delete', 'Backspace'] },
        browser: { keys: '⌘⌥X', binds: ['Mod+Alt+X'] },
        help: { keys: '?', binds: ['?'] },
      },
    },
    steinberg: {
      id: 'steinberg',
      name: 'Steinberg-style',
      actions: {
        play: { keys: 'Space', binds: ['Space'] },
        record: { keys: '*', binds: ['*'] },
        loop: { keys: '/', binds: ['/'] },
        metronome: { keys: 'C', binds: ['C'] },
        split: { keys: '⌥X', binds: ['Alt+X'] },
        mute: { keys: 'M', binds: ['M'] },
        solo: { keys: 'S', binds: ['S'] },
        undo: { keys: '⌘Z', binds: ['Mod+Z'] },
        redo: { keys: '⇧⌘Z', binds: ['Mod+Shift+Z'] },
        save: { keys: '⌘S', binds: ['Mod+S'] },
        switchView: { keys: 'F3', binds: ['F3'] },
        addAudioTrack: { keys: '⌘T', binds: ['Mod+T'] },
        addMidiTrack: { keys: '⇧⌘T', binds: ['Mod+Shift+T'] },
        rename: { keys: '⇧⏎', binds: ['Shift+Enter'] },
        group: { keys: '⌘G', binds: ['Mod+G'] },
        deleteClip: { keys: '⌫', binds: ['Delete', 'Backspace'] },
        browser: { keys: 'F5', binds: ['F5'] },
        help: { keys: '?', binds: ['?'] },
      },
    },
    studioone: {
      id: 'studioone',
      name: 'S1-style',
      actions: {
        play: { keys: 'Space', binds: ['Space'] },
        record: { keys: '*', binds: ['*'] },
        loop: { keys: '/', binds: ['/'] },
        metronome: { keys: 'C', binds: ['C'] },
        split: { keys: '⌥X', binds: ['Alt+X'] },
        mute: { keys: 'M', binds: ['M'] },
        solo: { keys: 'S', binds: ['S'] },
        undo: { keys: '⌘Z', binds: ['Mod+Z'] },
        redo: { keys: '⌘Y', binds: ['Mod+Y'] },
        save: { keys: '⌘S', binds: ['Mod+S'] },
        switchView: { keys: 'F3', binds: ['F3'] },
        addAudioTrack: { keys: 'T', binds: ['T'] },
        addMidiTrack: { keys: '⇧T', binds: ['Shift+T'] },
        rename: { keys: '⇧⏎', binds: ['Shift+Enter'] },
        group: { keys: '⌘G', binds: ['Mod+G'] },
        deleteClip: { keys: '⌫', binds: ['Delete', 'Backspace'] },
        browser: { keys: 'F5', binds: ['F5'] },
        help: { keys: '?', binds: ['?'] },
      },
    },
  };

  let activeKeymap = DEFAULT_KEYMAP;
  try {
    const saved = typeof localStorage !== 'undefined' && localStorage.getItem(KEYMAP_STORAGE_KEY);
    if (saved && HX.keymaps[saved]) activeKeymap = saved;
  } catch (e) {}

  HX.getKeymap = function () { return activeKeymap; };

  /* the physical key behind each plain punctuation mark (US layout names, the same on every keyboard) */
  const PUNCT_CODES = {
    ';': 'Semicolon', '=': 'Equal', '-': 'Minus', ',': 'Comma', '.': 'Period', '/': 'Slash',
    '[': 'BracketLeft', ']': 'BracketRight', '\\': 'Backslash', "'": 'Quote', '`': 'Backquote',
  };
  const CODE_PUNCT = {};
  Object.keys(PUNCT_CODES).forEach((ch) => { CODE_PUNCT[PUNCT_CODES[ch]] = ch; });

  HX.matchKeyToken = function (e, token) {
    if (!e || !token || typeof token !== 'string') return false;
    let parts, keyPart;
    if (token === '+') { parts = []; keyPart = '+'; }
    else if (token.length > 2 && token.slice(-2) === '++') {   // "Mod++": the key itself is the plus sign
      parts = token.slice(0, -2).split('+');
      keyPart = '+';
    } else {
      parts = token.split('+');
      keyPart = parts.pop();
    }
    if (!keyPart) return false;
    let needMod = false, needShift = false, needAlt = false;
    for (let i = 0; i < parts.length; i++) {
      if (parts[i] === 'Mod') needMod = true;
      else if (parts[i] === 'Shift') needShift = true;
      else if (parts[i] === 'Alt') needAlt = true;
    }
    /* On Windows and Linux the AltGr key (used to type letters such as @ € ą ń on many keyboards) reports
       itself as Ctrl+Alt: typing with it must not fire the Ctrl+Alt shortcuts. */
    const altGr = !IS_MAC && typeof e.getModifierState === 'function' && !!e.getModifierState('AltGraph');
    const mod = !!(e.metaKey || (e.ctrlKey && !altGr));
    const alt = !!e.altKey && !altGr;
    const shift = !!e.shiftKey;
    if (mod !== needMod || alt !== needAlt) return false;
    if (keyPart === 'Space') return shift === needShift && e.key === ' ';
    if (/^Numpad/.test(keyPart)) {
      return shift === needShift && e.code === keyPart;
    }
    if (/^[A-Z]$/.test(keyPart)) {
      if (shift !== needShift) return false;
      if (alt && e.code === 'Key' + keyPart) return true;
      return typeof e.key === 'string' && e.key.toLowerCase() === keyPart.toLowerCase();
    }
    if (/^[0-9]$/.test(keyPart)) {
      if (shift !== needShift) return false;
      return e.key === keyPart || (alt && e.code === 'Digit' + keyPart);
    }
    /* Punctuation keys like ?, *, /, ;, = may implicitly require Shift on some layouts */
    if (/^[?*/;=]$/.test(keyPart)) {
      if (e.key === keyPart) return true;
      /* ⌥ on a Mac types another character (⌥; is …): go by the physical key */
      return alt && !!PUNCT_CODES[keyPart] && e.code === PUNCT_CODES[keyPart] && shift === needShift;
    }
    if (keyPart.length === 1) {
      /* any other symbol: a mark that needs Shift to type (! @ + _ …) matches with Shift held */
      if (e.key === keyPart) return shift === needShift || !needShift;
      return alt && !!PUNCT_CODES[keyPart] && e.code === PUNCT_CODES[keyPart] && shift === needShift;
    }
    return shift === needShift && e.key === keyPart;
  };

  const CUSTOM_BINDS_KEY = 'hx_custom_binds';
  function loadCustomBinds() {
    try {
      const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(CUSTOM_BINDS_KEY) : null;
      if (!raw) return {};
      return cleanCustomBinds(JSON.parse(raw));
    } catch (e) { return {}; }
  }
  /* Keep only well-formed entries ({ keys, binds: [token, …] }). A damaged saved value used to stop this
     whole file from loading (no shortcut list, no keymaps) because every entry is expected to list its keys. */
  function cleanCustomBinds(obj) {
    const out = {};
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return out;
    Object.keys(obj).forEach((k) => {
      const v = obj[k];
      if (!v || typeof v !== 'object' || !Array.isArray(v.binds)) return;
      const binds = v.binds.filter((b) => typeof b === 'string' && b.length > 0 && b.length <= 40);
      if (!binds.length) return;
      out[k] = { keys: String(v.keys || binds[0]), binds };
    });
    return out;
  }
  let customBinds = loadCustomBinds();
  function saveCustomBinds() {
    try {
      if (typeof localStorage !== 'undefined') {
        if (Object.keys(customBinds).length) localStorage.setItem(CUSTOM_BINDS_KEY, JSON.stringify(customBinds));
        else localStorage.removeItem(CUSTOM_BINDS_KEY);
      }
    } catch (e) {}
  }
  function eventToKeyToken(e) {
    if (!e || !e.key) return null;
    if (['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'AltGraph', 'Dead', 'Process', 'Unidentified',
      'NumLock', 'ScrollLock', 'Fn', 'FnLock', 'OS', 'Hyper', 'Super'].includes(e.key)) return null;
    if (e.isComposing || e.keyCode === 229) return null;
    let key = e.key;
    let fromCode = false;
    if (e.altKey) {
      /* ⌥ on a Mac changes the character (⌥L types ¬): name the physical key, or the shortcut never matches */
      const code = String(e.code || '');
      const m = /^Key([A-Z])$/.exec(code) || /^Digit([0-9])$/.exec(code);
      if (m) { key = m[1]; fromCode = true; }
      else if (CODE_PUNCT[code]) { key = CODE_PUNCT[code]; fromCode = true; }
    }
    const parts = [];
    if (e.metaKey || e.ctrlKey) parts.push('Mod');
    if (e.altKey) parts.push('Alt');
    if (e.shiftKey && (key.length > 1 || /^[a-zA-Z0-9]$/.test(key) || fromCode)) parts.push('Shift');
    let k = key === ' ' ? 'Space' : (key.length === 1 ? key.toUpperCase() : key);
    parts.push(k);
    const token = parts.join('+');
    const sym = (parts.includes('Mod') ? '⌘' : '') + (parts.includes('Alt') ? '⌥' : '') + (parts.includes('Shift') ? '⇧' : '')
      + (k === 'Backspace' ? '⌫' : k === 'Enter' ? '↩' : k === 'Escape' ? 'Esc' : k);
    return { token, keys: sym };
  }
  HX.getCustomBinds = function () { return Object.assign({}, customBinds); };
  HX.rebindAction = function (action, token, displayKeys) {
    if (!action || !token) return { ok: false, conflict: null };
    const km = HX.keymaps[activeKeymap] || HX.keymaps[DEFAULT_KEYMAP];
    let conflict = null;
    if (km && km.actions) {
      Object.keys(km.actions).forEach((other) => {
        if (other === action) return;
        const spec = customBinds[other] || km.actions[other];
        if (spec && Array.isArray(spec.binds) && spec.binds.includes(token)) conflict = other;
      });
    }
    if (!conflict) {
      /* shortcuts that cannot be changed (no action name) can clash too: name the one already on this key */
      const fixed = HX.SHORTCUTS.find((item) => !item.action && !(item.actions && item.actions.length)
        && Array.isArray(item.binds) && item.binds.includes(token));
      if (fixed) conflict = fixed.label;
    }
    customBinds[action] = { keys: displayKeys || token, binds: [token] };
    saveCustomBinds();
    syncShortcutsToKeymap();
    if (HX.emit) HX.emit('keymap', activeKeymap);
    return { ok: true, conflict };
  };
  HX.resetActionBind = function (action) {
    if (action && customBinds[action]) {
      delete customBinds[action];
      saveCustomBinds();
      syncShortcutsToKeymap();
      if (HX.emit) HX.emit('keymap', activeKeymap);
    }
  };
  HX.resetAllCustomBinds = function () {
    customBinds = {};
    saveCustomBinds();
    syncShortcutsToKeymap();
    if (HX.emit) HX.emit('keymap', activeKeymap);
  };
  HX.exportKeymapJson = function () {
    return JSON.stringify({ version: 1, keymap: activeKeymap, customBinds }, null, 2);
  };
  HX.importKeymapJson = function (raw) {
    try {
      const obj = typeof raw === 'string' ? JSON.parse(raw) : raw;
      if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return false;
      const hasKeymap = typeof obj.keymap === 'string' && !!HX.keymaps[obj.keymap];
      const hasBinds = !!obj.customBinds && typeof obj.customBinds === 'object' && !Array.isArray(obj.customBinds);
      /* some other JSON (not a keymap): say so instead of reporting a successful import that changed nothing */
      if (!hasKeymap && !hasBinds) return false;
      if (hasKeymap) HX.setKeymap(obj.keymap);
      if (hasBinds) {
        customBinds = cleanCustomBinds(obj.customBinds);
        saveCustomBinds();
        syncShortcutsToKeymap();
        if (HX.emit) HX.emit('keymap', activeKeymap);
      }
      return true;
    } catch (e) { return false; }
  };

  HX.matchAction = function (e, action) {
    if (OPTION_TAB_MOVES_FOCUS && isOptionTab(e)) return false;   // WebKit's focus key: no shortcut may take it
    const km = HX.keymaps[activeKeymap] || HX.keymaps[DEFAULT_KEYMAP];
    const spec = customBinds[action] || (km && km.actions && km.actions[action]);
    if (!spec || !Array.isArray(spec.binds)) return false;
    if (action === 'switchView' && e && e.key === 'Tab' && !e.altKey && !e.shiftKey && !e.metaKey && !e.ctrlKey && e.target) {
      const target = (typeof document !== 'undefined' && document.activeElement) ? document.activeElement : e.target;
      if (HX.tabTogglesView && !HX.tabTogglesView(target, !!(HX.modalOpen && HX.modalOpen()))) return false;
    }
    for (let i = 0; i < spec.binds.length; i++) {
      if (HX.matchKeyToken(e, spec.binds[i])) return true;
    }
    return false;
  };

  /* Every shortcut the DAW page binds, grouped for the '?' help overlay.
     `binds` lists canonical key tokens used by the drift test to verify that
     every key handled in app.js, arrange.js, clips.js, groups.js and browser.js
     is documented here. Entries with `action` or `actions` update dynamically
     when the active DAW keymap preset changes. */
  HX.SHORTCUTS = [
    /* Transport */
    { group: 'Transport', label: 'Play / stop', action: 'play', keys: 'Space', binds: ['Space'] },
    { group: 'Transport', label: 'Stop twice → start', keys: 'Space Space', binds: ['Space'] },
    { group: 'Transport', label: 'Go to start', keys: 'Home / ↩', binds: ['Home', 'Enter'] },
    { group: 'Transport', label: 'Go to end', keys: 'End', binds: ['End'] },
    { group: 'Transport', label: 'Move by bar', keys: '← →', binds: ['ArrowLeft', 'ArrowRight'] },
    { group: 'Transport', label: 'Move by 4 bars', keys: '⇧← ⇧→', binds: ['Shift+ArrowLeft', 'Shift+ArrowRight'] },
    { group: 'Transport', label: 'Loop on/off', action: 'loop', keys: 'L', binds: ['L'] },
    { group: 'Transport', label: 'Loop to selected clip', keys: '⌘L', binds: ['Mod+L'] },
    { group: 'Transport', label: 'Record arm', action: 'record', keys: 'F9', binds: ['F9'] },
    { group: 'Transport', label: 'Metronome', action: 'metronome', keys: 'O  (K)', binds: ['O', 'K'] },
    { group: 'Transport', label: 'Tap tempo', keys: 'T', binds: ['T'] },
    { group: 'Transport', label: 'MIDI Panic (All Notes Off)', keys: '⇧Esc', binds: ['Shift+Escape'] },
    { group: 'Transport', label: 'Computer MIDI Keyboard', keys: 'M', binds: ['M'] },

    /* Editing */
    { group: 'Editing', label: 'Undo / redo', actions: ['undo', 'redo'], keys: '⌘Z  ⇧⌘Z  (⌘Y)', binds: ['Mod+Z', 'Mod+Shift+Z', 'Mod+Y'] },
    { group: 'Editing', label: 'New Set…', keys: '⌘N', binds: ['Mod+N'] },
    { group: 'Editing', label: 'Open Set…', keys: '⌘O', binds: ['Mod+O'] },
    { group: 'Editing', label: 'Save the session', action: 'save', keys: '⌘S', binds: ['Mod+S'] },
    { group: 'Editing', label: 'Save As (new snapshot)', keys: '⇧⌘S', binds: ['Mod+Shift+S'] },
    { group: 'Editing', label: 'Export audio / stems', keys: '⇧⌘R', binds: ['Mod+Shift+R'] },
    { group: 'Editing', label: 'Insert audio track', action: 'addAudioTrack', keys: '⌘T', binds: ['Mod+T'] },
    { group: 'Editing', label: 'Insert MIDI track', action: 'addMidiTrack', keys: '⇧⌘T', binds: ['Mod+Shift+T'] },
    { group: 'Editing', label: 'Insert return / bus track', keys: '⌥⌘T', binds: ['Mod+Alt+T'] },
    { group: 'Editing', label: 'Add track menu', keys: '⌥⌘N', binds: ['Mod+Alt+N'] },
    { group: 'Editing', label: 'Rename selected track', action: 'rename', keys: '⌘R', binds: ['Mod+R'] },
    { group: 'Editing', label: 'Copy / cut / paste clip (Arrangement & Session)', keys: '⌘C  ⌘X  ⌘V', binds: ['Mod+C', 'Mod+X', 'Mod+V'] },
    { group: 'Editing', label: 'Select all clips', keys: '⌘A', binds: ['Mod+A'] },
    { group: 'Editing', label: 'Split clip at playhead', action: 'split', keys: '⌘E', binds: ['Mod+E'] },
    { group: 'Editing', label: 'Duplicate clip', keys: '⌘D', binds: ['Mod+D'] },
    { group: 'Editing', label: 'Consolidate clip / range', keys: '⌘J', binds: ['Mod+J'] },
    { group: 'Editing', label: 'Insert silence (loop or clip span)', keys: '⌘I', binds: ['Mod+I'] },
    { group: 'Editing', label: 'Duplicate time (loop or clip span)', keys: '⇧⌘D', binds: ['Mod+Shift+D'] },
    { group: 'Editing', label: 'Delete time (loop or clip span)', keys: '⇧⌘⌫', binds: ['Mod+Shift+Backspace', 'Mod+Shift+Delete'] },
    { group: 'Editing', label: 'Cut time (loop or clip span)', keys: '⇧⌘X', binds: ['Mod+Shift+X'] },
    { group: 'Editing', label: 'Paste time (from Cut Time)', keys: '⇧⌘V', binds: ['Mod+Shift+V'] },
    { group: 'Editing', label: 'Crossfade adjacent clips', keys: '⌥⌘F', binds: ['Mod+Alt+F'] },
    { group: 'Editing', label: 'Crossfade shape', keys: '⇧⌥⌘F', binds: ['Mod+Shift+Alt+F'] },
    { group: 'Editing', label: 'Mute / unmute clip', keys: '0  (or M button)', binds: ['0'] },
    { group: 'Editing', label: 'Reverse selected audio clip (Arrangement & Clip Inspector)', keys: 'R', binds: ['R'] },
    { group: 'Editing', label: 'Slip audio inside clip (canvas slip edit)', keys: '⌘⌥-drag clip', binds: [] },
    { group: 'Editing', label: 'Time-stretch audio clip edge', keys: '⇧-drag clip edge', binds: [] },
    { group: 'Editing', label: 'Insert empty MIDI clip', keys: '⇧⌘M', binds: ['Mod+Shift+M'] },
    { group: 'Editing', label: 'Quantise selected clip to grid', keys: '⌘U', binds: ['Mod+U'] },
    { group: 'Editing', label: 'Quantise Settings dialog (Grid · Start/End · Amount)', keys: '⇧⌘U', binds: ['Mod+Shift+U'] },
    { group: 'Editing', label: 'Nudge selected clip (fine with ⌥)', keys: '← →  ⌥← ⌥→', binds: [] },
    { group: 'Editing', label: 'Delete clip', action: 'deleteClip', keys: '⌫', binds: ['Delete', 'Backspace'] },
    { group: 'Editing', label: 'Group selected tracks', action: 'group', keys: '⌘G', binds: ['Mod+G'] },
    { group: 'Editing', label: 'Ungroup selected tracks', keys: '⇧⌘G', binds: ['Mod+Shift+G'] },
    { group: 'Editing', label: 'AI Stem Split / Audio-to-MIDI', keys: 'right-click audio clip', binds: [] },
    { group: 'Editing', label: 'Freeze / unfreeze track (audio & MIDI)', keys: '❄ button (Mixer)', binds: [] },
    { group: 'Editing', label: 'Select track above / below', keys: '↑ ↓', binds: ['ArrowUp', 'ArrowDown'] },
    { group: 'Editing', label: 'Mute / solo selected track (hold S to peek)', actions: ['mute', 'solo'], keys: 'M  S', binds: ['M', 'S'] },
    { group: 'Editing', label: 'Adjust focused fader / pan / send (fine with ⇧, reset Home / ⌫)', keys: '↑ ↓  ⇧↑ ⇧↓  Home ⌫', binds: [] },
    { group: 'Editing', label: 'Reset focused peak-hold readout', keys: '⏎  Space', binds: [] },
    { group: 'Editing', label: 'Solo only this track', keys: '⌥-click S', binds: [] },
    { group: 'Editing', label: 'Select one more / a range', keys: '⌘-click  ⇧-click', binds: [] },
    { group: 'Editing', label: 'Drag without snapping', keys: '⌘-drag', binds: [] },
    { group: 'Editing', label: 'Draw mode (Piano roll & automation)', keys: 'B', binds: ['B'] },
    { group: 'Editing', label: 'Import audio', keys: 'drop files', binds: [] },

    /* Views */
    { group: 'Views', label: 'Arrange · Session · Mixer · Review · Record · DJ · Compose · Remix · Looper', keys: '⌘1 ⌘2 ⌘3 ⌘4 ⌘5 ⌘6 ⌘7 ⌘8 ⌘9', binds: ['Mod+1', 'Mod+2', 'Mod+3', 'Mod+4', 'Mod+5', 'Mod+6', 'Mod+7', 'Mod+8', 'Mod+9'] },
    { group: 'Views', label: 'Switch Arrange / Session', action: 'switchView', keys: 'Tab  (⌥Tab)', binds: ['Tab', 'Alt+Tab'] },
    { group: 'Views', label: 'Zoom in / out in time', keys: '+ −  (pinch, ⌘-scroll)', binds: ['+', '=', '-', '_'] },
    { group: 'Views', label: 'Zoom to selection / fit the song', keys: 'Z', binds: ['Z'] },
    { group: 'Views', label: 'Restore previous zoom level', keys: 'X', binds: ['X'] },
    { group: 'Views', label: 'Toggle compact Arrangement Mixer drawer', keys: '⌥⌘M', binds: ['Mod+Alt+M'] },
    { group: 'Views', label: 'UI size: Comfortable or Compact', keys: 'Preferences', binds: [] },
    { group: 'Views', label: 'Move in time', keys: '⇧-scroll', binds: [] },
    { group: 'Views', label: 'All tracks taller / shorter', keys: '⌥+ ⌥−  (⌥-scroll)', binds: ['Alt+=', 'Alt+-'] },
    { group: 'Views', label: 'One track taller / shorter', keys: 'drag its header’s lower edge', binds: [] },
    { group: 'Views', label: 'Grid narrower / wider', keys: '⌥1 ⌥2', binds: ['Alt+1', 'Alt+2'] },
    { group: 'Views', label: 'Triplet grid · Snap on/off', keys: '⌥3 ⌥4', binds: ['Alt+3', 'Alt+4'] },
    { group: 'Views', label: 'Follow playhead', keys: 'F', binds: ['F'] },
    { group: 'Views', label: 'Hide / show the Devices / Clip panel', keys: '⌘⌥P', binds: ['Mod+Alt+P'] },
    { group: 'Views', label: 'Switch whole song A | B (original / with fixes)', keys: '⌥⇧`', binds: ['Alt+Shift+Backquote'] },
    { group: 'Views', label: 'Control Surface Companion', keys: '⌥⇧P', binds: ['Alt+Shift+P'] },
    { group: 'Views', label: 'Command Palette (Quick Action Search)', keys: '⇧⌘P', binds: ['Mod+Shift+P'] },
    { group: 'Views', label: 'DAW Emulator Mode', keys: '⇧⌘E', binds: ['Mod+Shift+E'] },
    { group: 'Views', label: 'Generative AI Studio sidebar', keys: '⌥⌘G', binds: ['Mod+Alt+G'] },
    { group: 'Views', label: 'Light / dark theme', keys: '⇧T', binds: ['Shift+T'] },
    { group: 'Views', label: 'Keyboard shortcuts', action: 'help', keys: '?', binds: ['?'] },
    { group: 'Views', label: 'Close overlay / dialog', keys: 'Esc', binds: ['Escape'] },

    /* Studio Tools */
    { group: 'Studio Tools', label: 'Polyrhythmic Step Sequencer', keys: '⌥⇧Q', binds: ['Alt+Shift+Q'] },
    { group: 'Studio Tools', label: 'Reference Track A/B Deck', keys: '⌥⇧R', binds: ['Alt+Shift+R'] },
    { group: 'Studio Tools', label: 'Master Analyzer & Loudness Studio', keys: '⌥⇧M', binds: ['Alt+Shift+M'] },
    { group: 'Studio Tools', label: 'Chromatic Tuner & Signal Generator', keys: '⌥⇧U', binds: ['Alt+Shift+U'] },
    { group: 'Studio Tools', label: 'Delay & Reverb BPM Calculator', keys: '⌥⇧D', binds: ['Alt+Shift+D'] },
    { group: 'Studio Tools', label: 'Camelot Wheel & Harmonic Compass', keys: '⌥⇧K', binds: ['Alt+Shift+K'] },
    { group: 'Studio Tools', label: 'Arrangement Sections Track', keys: '⌥⇧A', binds: ['Alt+Shift+A'] },
    { group: 'Studio Tools', label: 'VCA Faders & Gain Staging', keys: '⌥⇧G', binds: ['Alt+Shift+G'] },
    { group: 'Studio Tools', label: 'Mix Notes & Timestamped Markers', keys: '⌥⇧N', binds: ['Alt+Shift+N'] },
    { group: 'Studio Tools', label: 'Track Freeze Manager', keys: '⌥⇧F', binds: ['Alt+Shift+F'] },
    { group: 'Studio Tools', label: 'Track Auto-Organizer & Hygiene', keys: '⌥⇧O', binds: ['Alt+Shift+O'] },
    { group: 'Studio Tools', label: 'BPM Speed Trainer & Practice Loop', keys: '⌥⇧B', binds: ['Alt+Shift+B'] },
    { group: 'Studio Tools', label: 'Mix Snapshots A/B/C/D', keys: '⌥⇧X', binds: ['Alt+Shift+X'] },
    { group: 'Studio Tools', label: 'Frequency & EQ Reference', keys: '⌥⇧E', binds: ['Alt+Shift+E'] },
    { group: 'Studio Tools', label: 'Monitor Translation & Mono Check', keys: '⌥⇧L', binds: ['Alt+Shift+L'] },
    { group: 'Studio Tools', label: 'Session Diagnostics & Latency Manager', keys: '⌥⇧I', binds: ['Alt+Shift+I'] },
    { group: 'Studio Tools', label: 'Send & Sidechain Routing Matrix', keys: '⌥⇧Y', binds: ['Alt+Shift+Y'] },
    { group: 'Studio Tools', label: 'Chord Pads & Progression Builder', keys: '⌥⇧C', binds: ['Alt+Shift+C'] },
    { group: 'Studio Tools', label: 'Tap Tempo & Metronome Studio', keys: '⌥⇧J', binds: ['Alt+Shift+J'] },
    { group: 'Studio Tools', label: 'Gain Staging & Headroom Assistant', keys: '⌥⇧W', binds: ['Alt+Shift+W'] },
    { group: 'Studio Tools', label: 'MIDI Humanize, Strum & Scale-Snap', keys: '⌥⇧Z', binds: ['Alt+Shift+Z'] },
    { group: 'Studio Tools', label: 'Strip Silence & Dynamic Split', keys: '⌃X', binds: ['Ctrl+X'] },

    /* Browser */
    { group: 'Browser', label: 'Browser search', keys: '⌘F  /', binds: ['Mod+F', '/'] },
    { group: 'Browser', label: 'Move through browser items', keys: '↑ ↓  Home End', binds: [] },
    { group: 'Browser', label: 'Add / load item · preview sound', keys: '⏎ · Space', binds: [] },
    { group: 'Browser', label: 'Insert plug-in onto track', keys: 'double-click · drag to Devices', binds: [] },
    { group: 'Browser', label: 'Hot-Swap Mode (audition replacements in-place)', keys: 'Q', binds: ['Q'] },
    { group: 'Browser', label: 'Tag / untag focused item in Color Collections 1–7', keys: '1 – 7', binds: ['1', '2', '3', '4', '5', '6', '7'] },
    { group: 'Browser', label: 'Clear search / close pop-out', keys: 'Esc', binds: ['Escape'] },
    { group: 'Browser', label: 'Hide / show browser', action: 'browser', keys: '⌘⌥B', binds: ['Mod+Alt+B'] },

    /* Assistant */
    { group: 'Assistant', label: 'Palette + chat', keys: '⌘K', binds: ['Mod+K'] },
    { group: 'Assistant', label: 'Voice Mode (talk to Assistant)', keys: '⌥⇧V', binds: ['Alt+Shift+V'] },
    { group: 'Assistant', label: 'Approve / cancel newest card', keys: '⏎  Esc', binds: ['Enter', 'Escape'] },
    { group: 'Assistant', label: 'Hide / show the Assistant', keys: '⌥⌘A', binds: ['Mod+Alt+A'] },
    { group: 'Assistant', label: 'HypnoJam (AI Jam Track)', keys: 'Create ▾ → AI Jam Track', binds: [] },

    /* Session view */
    { group: 'Session', label: 'Launch scene', keys: '1 – 8', binds: ['1', '2', '3', '4', '5', '6', '7', '8'] },
    { group: 'Session', label: 'Into the clip slots', keys: 'Tab', binds: ['Tab'] },
    { group: 'Session', label: 'Move between slots', keys: '← → ↑ ↓', binds: ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'] },
    { group: 'Session', label: 'Launch the focused slot', keys: '⏎  Space', binds: ['Enter', 'Space'] },
    { group: 'Session', label: 'Mute / deactivate selected clip', keys: '0', binds: [] },
    { group: 'Session', label: 'Toggle clip Follow Actions', keys: '⇧⏎', binds: [] },
    { group: 'Session', label: 'Global launch quantise (1/16 · 1/8 · 1/4 · 1 Bar · None)', keys: '⌥⇧6 – ⌥⇧0', binds: [] },
    { group: 'Session', label: 'Reorder scene up / down', keys: '⌃↑ ⌃↓', binds: [] },
    { group: 'Session', label: 'Toggle Stop Button on empty slot', keys: '⌘E', binds: ['Mod+E'] },
    { group: 'Session', label: 'Clear the focused slot', keys: '⌫', binds: ['Delete', 'Backspace'] },
    { group: 'Session', label: 'Pick a region chip, then put it in a slot', keys: '⏎  then ⏎', binds: ['Enter'] },
    { group: 'Session', label: 'Let go of a picked region', keys: 'Esc', binds: ['Escape'] },

    /* Remix Mode & Modular Rack */
    { group: 'Remix & Modular', label: 'Open Song Remixer (Remix Mode)', keys: '⌘8', binds: [] },
    { group: 'Remix & Modular', label: 'Open Modular Rack Plug-in (Full / Half-Screen)', keys: 'Tools → Modular Rack', binds: [] },
    { group: 'Remix & Modular', label: 'Modular: Play audition keyboard (QWERTY)', keys: 'A–K / W–U', binds: [] },
    { group: 'Remix & Modular', label: 'Modular: Audition octave down / up', keys: 'Z  X', binds: [] },
    { group: 'Remix & Modular', label: 'Modular: Undo / redo cable patch', keys: '⌘Z  ⇧⌘Z', binds: [] },
    { group: 'Remix & Modular', label: 'Modular: Unplug patch cable', keys: 'right-click / double-click jack', binds: [] },

    /* Looper */
    { group: 'Looper', label: 'Open 32-track Loop Station', keys: '⌘9', binds: [] },
    { group: 'Looper', label: 'Record / overdub / play tracks 1–8', keys: '1 – 8', binds: [] },
    { group: 'Looper', label: 'Stop tracks 1–8', keys: '⇧1 – ⇧8', binds: [] },
    { group: 'Looper', label: 'Clear focused loop track', keys: '⌫', binds: [] },
    { group: 'Looper', label: 'Edit focused drum pad sound', keys: 'E  (or ⇧-click)', binds: [] },
    { group: 'Looper', label: 'Pad-controller Guided Tour', keys: '? Tour button', binds: [] },

    /* Piano roll (the Clip tab of a MIDI clip; these keys work while the piano roll has the focus) */
    { group: 'Piano roll', label: 'Move a note · change its length', keys: 'drag · drag its right edge', binds: [] },
    { group: 'Piano roll', label: 'Draw a note', keys: 'drag on empty grid (or click in Draw mode · B)', binds: [] },
    { group: 'Piano roll', label: 'Quantise notes to grid · Quantise Settings dialog', keys: '⌘U  ⇧⌘U', binds: [] },
    { group: 'Piano roll', label: 'Chop / split note at cursor (or drag vertically)', keys: 'E', binds: ['E'] },
    { group: 'Piano roll', label: 'Transpose · by an octave', keys: '↑ ↓  ⇧↑ ⇧↓', binds: [] },
    { group: 'Piano roll', label: 'Delete notes', keys: '⌫', binds: [] },
    { group: 'Piano roll', label: 'Duplicate notes', keys: '⌘D', binds: [] },
    { group: 'Piano roll', label: 'Select all notes', keys: '⌘A', binds: [] },
    { group: 'Piano roll', label: 'Velocity', keys: '⌥-drag up / down', binds: [] },
    { group: 'Piano roll', label: 'No snapping', keys: '⌘-drag', binds: [] },

    /* Automation */
    { group: 'Automation', label: 'Toggle global automation mode (⇧A from any view; hold A to peek)', keys: 'A  (⇧A)', binds: ['A'] },
    { group: 'Automation', label: 'Pick the previous / next point', keys: '← →', binds: [] },
    { group: 'Automation', label: 'Move the picked point (finer with ⇧)', keys: '↑ ↓  ⇧↑ ⇧↓', binds: [] },
    { group: 'Automation', label: 'Add a point at the playhead', keys: 'A  +', binds: [] },
    { group: 'Automation', label: 'Remove the picked point', keys: '⌫', binds: [] },
    { group: 'Automation', label: 'Lane on / off (play · manual)', keys: 'P', binds: [] },

    /* Clip gain envelope (with the envelope focused) */
    { group: 'Clip envelope', label: 'Pick the previous / next point', keys: '← →', binds: [] },
    { group: 'Clip envelope', label: 'Nudge the point 0.5 dB (0.1 dB with ⇧)', keys: '↑ ↓  ⇧↑ ⇧↓', binds: [] },
    { group: 'Clip envelope', label: 'Remove the point', keys: '⌫', binds: [] },

    /* Warp markers (with a marker focused) */
    { group: 'Warp markers', label: 'Move a marker 10 ms (1 ms with ⌥)', keys: '← →  ⌥← ⌥→', binds: [] },
    { group: 'Warp markers', label: 'Remove a marker', keys: '⌫', binds: [] },

    /* History list (with the list focused) */
    { group: 'History', label: 'Move through the steps', keys: '↑ ↓  Home End', binds: [] },
    { group: 'History', label: 'Jump to the step', keys: '⏎  Space', binds: [] },

    /* Review */
    { group: 'Review', label: 'Next / previous finding', keys: 'J K', binds: ['J', 'K'] },
    { group: 'Review', label: 'Approve · skip · change', keys: 'Y N C  (or A S C)', binds: ['Y', 'N', 'C'] },
    { group: 'Review', label: 'A/B', keys: 'B', binds: ['B'] },
    { group: 'Review', label: 'Play from finding', keys: 'P', binds: ['P'] },

    /* Interface */
    { group: 'Interface', label: 'MIDI Map mode (Live-style keymap)', keys: '⌘M', binds: ['Mod+M'] },
    { group: 'Interface', label: 'Key Map mode', keys: '⌥⌘K', binds: ['Mod+Alt+K'] },
    { group: 'Interface', label: 'Studio Settings / Preferences', keys: '⌘,', binds: ['Mod+,'] },
    { group: 'Interface', label: 'Low-Latency Monitoring Mode', keys: '⌥L', binds: ['Alt+L'] },
    { group: 'Interface', label: 'UI size: Comfortable or Compact', keys: 'Preferences', binds: [] },
  ];

  function syncShortcutsToKeymap() {
    const km = HX.keymaps[activeKeymap] || HX.keymaps[DEFAULT_KEYMAP];
    if (!km || !km.actions) return;
    HX.SHORTCUTS.forEach((item) => {
      if (item.action && (customBinds[item.action] || km.actions[item.action])) {
        const spec = customBinds[item.action] || km.actions[item.action];
        if (!spec || !Array.isArray(spec.binds)) return;
        item.keys = spec.keys;
        item.binds = spec.binds.slice();
      } else if (item.actions && item.actions.length) {
        const ks = [], bs = [];
        item.actions.forEach((a) => {
          const spec = customBinds[a] || km.actions[a];
          if (spec && Array.isArray(spec.binds)) {
            ks.push(spec.keys);
            spec.binds.forEach((b) => bs.push(b));
          }
        });
        if (ks.length) {
          item.keys = ks.join('  ');
          item.binds = bs;
        }
      }
      /* where Option+Tab belongs to the browser, the shortcut list does not offer it */
      if (OPTION_TAB_MOVES_FOCUS && Array.isArray(item.binds) && item.binds.includes('Alt+Tab') && item.binds.length > 1) {
        item.binds = item.binds.filter((b) => b !== 'Alt+Tab');
        item.keys = String(item.keys || '').replace(/\s*\(⌥Tab\)/, '').replace(/\s*⌥Tab/, '').trim() || item.keys;
      }
    });
  }
  syncShortcutsToKeymap();

  let capturingAction = null;
  function renderShortcutCols(cols, filterText) {
    if (cols.replaceChildren) cols.replaceChildren(); else cols.innerHTML = '';
    const q = String(filterText || '').trim().toLowerCase();
    let lastGroup = null;
    HX.SHORTCUTS.forEach((item) => {
      if (q) {
        const hay = (item.group + ' ' + item.label + ' ' + item.keys + ' ' + prettyKey(item.keys)).toLowerCase();
        if (!hay.includes(q)) return;
      }
      if (item.group !== lastGroup) {
        lastGroup = item.group;
        cols.append(h('div.grp.label', null, item.group));
      }
      const isCustom = !!(item.action && customBinds[item.action]);
      const kbd = h('kbd' + (item.action ? '.rebindable' : '') + (isCustom ? '.custom' : ''), {
        title: item.action ? 'Click to rebind shortcut (Esc to cancel)' : null,
        onclick: item.action ? (ev) => {
          ev.stopPropagation();
          if (capturingAction && capturingAction !== item.action) {
            cols.querySelectorAll('kbd.capturing').forEach((prevEl) => {
              prevEl.classList.remove('capturing');
              if (prevEl.dataset && prevEl.dataset.origText != null) prevEl.textContent = prevEl.dataset.origText;
            });
          }
          capturingAction = item.action;
          if (kbd.dataset) kbd.dataset.origText = kbd.textContent;
          kbd.textContent = 'Press keys…';
          kbd.classList.add('capturing');
        } : null,
      }, prettyKey(item.keys));
      cols.append(h('div.k', null, h('span', null, item.label), kbd));
    });
  }

  HX.setKeymap = function (id) {
    if (!id || !HX.keymaps[id]) return false;
    activeKeymap = id;
    try {
      if (typeof localStorage !== 'undefined') localStorage.setItem(KEYMAP_STORAGE_KEY, id);
    } catch (e) {}
    syncShortcutsToKeymap();
    const o = HX.$('#helpOverlay');
    if (o && !o.hidden) {
      const cols = o.querySelector('.cols');
      const searchEl = o.querySelector('#kbSearch');
      if (cols) renderShortcutCols(cols, searchEl ? searchEl.value : '');
      const sel = o.querySelector('#keymapSel');
      if (sel && sel.value !== id) sel.value = id;
    }
    if (HX.emit) HX.emit('keymap', id);
    return true;
  };

  let prevFocus = null;
  const typing = () => { const a = document.activeElement; return !!(a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName) || a.isContentEditable)); };

  HX.hideHelp = function () {
    const o = HX.$('#helpOverlay');
    if (!o || o.hidden) return;
    /* a hidden list must not keep the keyboard focus (Safari 15 leaves it on the hidden search box, and then
       every single-key shortcut acts as if a text field were in use) */
    const act = document.activeElement;
    const hadFocus = !!(act && o.contains(act));
    o.hidden = true;
    capturingAction = null;
    if (hadFocus) { try { act.blur(); } catch (e) {} }
    const back = prevFocus;
    prevFocus = null;
    try { if (back && back.isConnected !== false && back.focus) back.focus(); } catch (e) {}
  };

  HX.showHelp = function () {
    const o = HX.$('#helpOverlay');
    if (!o) return;
    if (!o.hidden) return;
    prevFocus = document.activeElement;
    syncShortcutsToKeymap();
    const cols = h('div.cols');
    renderShortcutCols(cols, '');
    const keymapSel = h('select#keymapSel', {
      'aria-label': 'DAW keymap preset',
      onchange: (e) => HX.setKeymap(e.target.value),
    }, Object.keys(HX.keymaps).map((id) => {
      const opt = h('option', { value: id }, HX.keymaps[id].name);
      if (id === activeKeymap) opt.selected = true;
      return opt;
    }));
    keymapSel.value = activeKeymap;
    const searchInp = h('input#kbSearch.kb-search', {
      type: 'search',
      placeholder: 'Search shortcuts… (press / or click · click any key to rebind)',
      'aria-label': 'Filter keyboard shortcuts',
      oninput: (e) => renderShortcutCols(cols, e.target.value),
    });
    const resetBindsBtn = h('button.btn', {
      type: 'button',
      title: 'Reset all custom key bindings to preset defaults',
      onclick: () => {
        HX.resetAllCustomBinds();
        renderShortcutCols(cols, searchInp.value);
        if (HX.toast) HX.toast('Custom shortcuts reset');
      },
    }, 'Reset Custom');
    const expBindsBtn = h('button.btn', {
      type: 'button',
      title: 'Copy keymap JSON to clipboard',
      onclick: () => {
        const txt = HX.exportKeymapJson();
        const done = (ok) => {
          if (HX.toast) HX.toast(ok ? 'Keymap JSON copied' : 'Could not copy the keymap: the clipboard is not available here', ok ? 1800 : 3600);
        };
        /* the older copy command, for app windows and browsers without the clipboard API */
        const legacyCopy = () => {
          let ok = false;
          const ta = h('textarea', { 'aria-hidden': 'true', tabindex: '-1', style: { position: 'fixed', left: '-9999px', top: '0', opacity: '0' } });
          ta.value = txt;
          const backTo = document.activeElement;
          o.append(ta);
          try { ta.focus(); ta.select(); ok = !!(document.execCommand && document.execCommand('copy')); } catch (err) { ok = false; }
          ta.remove();
          try { if (backTo && backTo.focus) backTo.focus(); } catch (err) {}
          return ok;
        };
        if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(() => done(true)).catch(() => done(legacyCopy()));
        } else done(legacyCopy());
      },
    }, 'Export');
    const impBindsBtn = h('button.btn', {
      type: 'button',
      title: 'Import keymap JSON',
      onclick: async () => {
        if (typeof HX.promptDialog !== 'function') return;
        const raw = await HX.promptDialog({ title: 'Import Keymap', label: 'Paste HypnoMix Keymap JSON:', multiline: true, okLabel: 'Import' });
        if (!raw) return;
        if (HX.importKeymapJson(raw)) {
          keymapSel.value = activeKeymap;
          renderShortcutCols(cols, searchInp.value);
          if (HX.toast) HX.toast('Imported keymap');
        } else if (HX.toast) HX.toast('Invalid keymap JSON');
      },
    }, 'Import');
    const customPanel = h('div.kb-custom-panel', null, searchInp, resetBindsBtn, expBindsBtn, impBindsBtn);
    customPanel.hidden = true;
    const customDetails = h('details.kb-custom-details', {
      ontoggle: () => {
        customPanel.hidden = !customDetails.open;
        if (customPanel.removeAttribute && customDetails.open) customPanel.removeAttribute('hidden');
      },
    }, h('summary.kb-custom-sum', null, 'Search, Rebind & Export…'), customPanel);
    const presetRow = h('div.help-keymap', null,
      h('label', { for: 'keymapSel' }, 'Keymap preset'),
      keymapSel,
      customDetails);
    const closeBtn = h('button.btn.help-close', { type: 'button', 'aria-label': 'Close shortcuts', onclick: HX.hideHelp }, 'Close');
    const dialog = h('div.help', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Keyboard shortcuts', tabindex: '-1' },
      h('h3', null, 'Keyboard shortcuts', h('small', null, 'Esc to close'), closeBtn),
      presetRow,
      cols);
    o.replaceChildren(dialog);
    o.hidden = false;
    capturingAction = null;
    HX.emit('help', o);
    o.onclick = (e) => { if (e.target === o) HX.hideHelp(); };
    /* the list takes the keyboard while it is open: Esc and ? close it whatever has the focus, and Tab goes round the
       list's own controls (Close, keymap picker, the tour button), never to the page behind it */
    o.onkeydown = (e) => {
      if (capturingAction) {
        e.preventDefault();
        e.stopPropagation();
        if (e.key === 'Escape') {
          capturingAction = null;
          renderShortcutCols(cols, searchInp.value);
          return;
        }
        const parsed = eventToKeyToken(e);
        if (!parsed) return;
        const act = capturingAction;
        capturingAction = null;
        const res = HX.rebindAction(act, parsed.token, parsed.keys);
        renderShortcutCols(cols, searchInp.value);
        if (HX.toast) {
          const shown = prettyKey(parsed.keys);
          HX.toast(res.conflict
            ? 'Bound ' + shown + ' (also used by ' + res.conflict + ')'
            : 'Bound ' + act + ' → ' + shown);
        }
        return;
      }
      if (e.key === '/' && !typing()) {
        e.preventDefault();
        e.stopPropagation();
        customDetails.open = true;
        customPanel.hidden = false;
        try { searchInp.focus(); } catch (err) {}
        return;
      }
      if (e.key === 'Escape' || (e.key === '?' && !typing())) { e.preventDefault(); e.stopPropagation(); HX.hideHelp(); return; }
      if (e.key !== 'Tab') return;
      e.preventDefault(); e.stopPropagation();
      const f = [...o.querySelectorAll('button, input, a[href], select, [tabindex]')].filter((x) => {
        if (x === dialog || x.disabled || x.hidden || x.tabIndex < 0) return false;
        if (customPanel.hidden && (x === searchInp || x === resetBindsBtn || x === expBindsBtn || x === impBindsBtn)) return false;
        return true;
      });
      if (!f.length) { dialog.focus(); return; }
      const i = f.indexOf(document.activeElement);
      f[i < 0 ? (e.shiftKey ? f.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
    };
    try { closeBtn.focus(); } catch (e) {}
  };
})();
