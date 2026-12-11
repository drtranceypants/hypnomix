/* HypnoMix Studio · Universal DAW Command Palette (⇧⌘P).
   Instant fuzzy search across DAW actions, views, layout emulators, themes,
   saved custom workspaces, session tracks, arrangement locators, and plugins.
   100% keyboard-accessible (↑/↓/Enter/Esc), focus-trapped, Safari 15.6.1 safe. */
(function () {
  'use strict';
  const rootWin = typeof window !== 'undefined' ? window : globalThis;
  const HX = rootWin.HX || (rootWin.HX = {});
  const RECENT_KEY = 'hx_cmd_palette_recent';
  const MAX_RECENT = 6;
  const MAX_RESULTS = 42;

  let overlay = null;
  let inputEl = null;
  let listEl = null;
  let countEl = null;
  let prevFocus = null;
  let curItems = [];
  let activeIdx = 0;

  function loadRecent() {
    try {
      if (typeof localStorage === 'undefined') return [];
      const raw = localStorage.getItem(RECENT_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr.filter((x) => typeof x === 'string') : [];
    } catch (_) { return []; }
  }

  function pushRecent(id) {
    if (!id) return;
    const list = loadRecent().filter((x) => x !== id);
    list.unshift(id);
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, MAX_RECENT)));
      }
    } catch (_) {}
  }

  function clickSel(sel) {
    if (typeof document === 'undefined' || !document.querySelector) return false;
    const el = document.querySelector(sel);
    if (!el || typeof el.click !== 'function') return false;
    el.click();
    return true;
  }

  function buildItems() {
    const items = [];
    const add = (id, cat, title, subtitle, keys, keywords, run) => {
      items.push({ id, cat, title, subtitle: subtitle || '', keys: keys || '', keywords: keywords || '', run });
    };

    /* 1. Views */
    const views = [
      ['arrange', 'Arrange View', 'Timeline, clips, automation & fades', '⌘1'],
      ['session', 'Session View', 'Clip launcher grid & scenes', '⌘2'],
      ['mixer', 'Mixer View', 'Channel strips, sends, inserts & master', '⌘3'],
      ['review', 'AI Mix Review', 'Scan, A/B & live fix mix issues', '⌘4'],
      ['dj', 'DJ Mode', 'Performance FX knobs, slow-mo & decks', ''],
      ['looper', 'Loop Station', 'RC-8 multi-track live looper', ''],
      ['modular', 'Modular Rack', 'Patchable analog/FM synth & FX rack', ''],
    ];
    views.forEach(([id, label, sub, k]) => {
      add('view:' + id, 'View', label, sub, k, 'view open switch ' + id, () => {
        if (typeof HX.setView === 'function') HX.setView(id);
      });
    });

    /* 2. Mode & DAW Layout Emulators */
    add('mode:simple', 'Layout', 'Switch to Simple Mode', 'Calm, beginner-friendly workspace with Quick-Start tools', '', 'beginner easy mode simple', () => {
      if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('simple');
    });
    add('mode:advanced', 'Layout', 'Switch to Advanced Mode', 'Full pro DAW workspace with every button & tool', '', 'pro full mode advanced', () => {
      if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced');
    });
    const emulators = [
      ['default', 'HypnoMix Native Layout', 'Default HypnoMix Studio chrome'],
      ['ableton', 'Ableton Live 12 Layout', 'Live 12 control bar, right track headers & Session/Arrange'],
      ['logic', 'Logic Pro Layout', 'Dual Channel Strip Inspector, glass LCD & Smart Controls'],
      ['pt', 'Pro Tools Layout', 'Edit/Mix tools, Smart Tool & dual-green counters'],
      ['gb', 'GarageBand Layout', 'Wood/metal chrome, Quick Help & Smart Controls'],
      ['fl', 'FL Studio Layout', 'PAT/SONG switch, Playlist tools & F5–F9 toolbar'],
      ['reaper', 'REAPER Layout', 'Action toolbar, Ripple Edit & compact TCP/MCP'],
    ];
    emulators.forEach(([id, label, sub]) => {
      add('emu:' + id, 'Layout', label, sub, '⇧⌘E', 'emulator daw layout skin ' + id, () => {
        if (HX.emulator && HX.emulator.set) HX.emulator.set(id);
      });
    });

    /* 3. Core DAW Actions */
    add('act:play', 'Transport', 'Play / Stop', 'Toggle transport playback', 'Space', 'transport start stop', () => {
      if (typeof HX.togglePlay === 'function') HX.togglePlay();
      else clickSel('#btnPlay');
    });
    add('act:loop', 'Transport', 'Toggle Loop', 'Enable or disable transport loop brace', 'L', 'cycle repeat', () => {
      if (typeof HX.toggleLoop === 'function') HX.toggleLoop();
      else clickSel('#btnLoop');
    });
    add('act:metro', 'Transport', 'Toggle Metronome', 'Enable or disable click track', 'O', 'click tempo', () => {
      clickSel('#btnMetronome');
    });
    add('act:capture', 'MIDI', 'Capture MIDI', 'Recover recently played MIDI notes without recording', '', 'retrospective record live 12', () => {
      if (HX.captureMidi && HX.captureMidi.capture) HX.captureMidi.capture({ autoCreateMidiTrack: true });
      else clickSel('#btnCaptureMidi');
    });
    add('act:addAudio', 'Track', 'Insert Audio Track', 'Add a new stereo audio track', '⌘T', 'new track audio', () => {
      if (typeof HX.addTrack === 'function') HX.addTrack('audio');
    });
    add('act:addMidi', 'Track', 'Insert MIDI Track', 'Add a new MIDI instrument track', '⇧⌘T', 'new track midi synth', () => {
      if (typeof HX.addTrack === 'function') HX.addTrack('midi');
    });
    add('act:addReturn', 'Track', 'Insert Return / Bus Track', 'Add a new aux return bus', '⌥⌘T', 'new return aux bus', () => {
      if (typeof HX.addTrack === 'function') HX.addTrack('return');
    });
    add('act:dupTrack', 'Track', 'Duplicate Selected Track', 'Clone selected track, clips & devices', '', 'clone track', () => {
      if (typeof HX.duplicateTrack === 'function') HX.duplicateTrack();
    });
    add('act:undo', 'Edit', 'Undo', 'Undo last edit', '⌘Z', 'revert history', () => {
      if (typeof HX.undo === 'function') HX.undo();
    });
    add('act:redo', 'Edit', 'Redo', 'Redo undone edit', '⇧⌘Z', 'history', () => {
      if (typeof HX.redo === 'function') HX.redo();
    });
    add('act:save', 'File', 'Save Session', 'Save current session state', '⌘S', 'file store', () => {
      if (typeof HX.saveSession === 'function') HX.saveSession();
    });
    add('act:saveAs', 'File', 'Save As (New Snapshot)', 'Save a new named snapshot', '⇧⌘S', 'file snapshot', () => {
      if (typeof HX.saveAsSession === 'function') HX.saveAsSession();
    });
    add('act:export', 'File', 'Export Audio / Stems…', 'Open Export dialog with WAV/FLAC/MP3 & Quick Presets', '⇧⌘R', 'render bounce mixdown stems', () => {
      if (HX.exportDialog && HX.exportDialog.open) HX.exportDialog.open();
    });
    add('act:newSet', 'File', 'New Set…', 'Create a fresh Live Set or template', '⌘N', 'new project template', () => {
      if (typeof HX.openNewSetDialog === 'function') HX.openNewSetDialog();
    });
    add('act:openSet', 'File', 'Open Set / Import Project…', 'Open existing set or import .als/.logicx/.rpp', '⌘O', 'load import ableton logic', () => {
      if (typeof HX.openOpenSetDialog === 'function') HX.openOpenSetDialog();
    });
    add('act:mono', 'Monitor', 'Toggle Master Mono Check', 'Sum Master output to Mono for phase check', '', 'stereo phase master', () => {
      if (typeof HX.toggleMonitorMono === 'function') HX.toggleMonitorMono();
    });
    add('act:dim', 'Monitor', 'Toggle Master Monitor Dim', 'Temporarily attenuate Master output level', '', 'quiet attenuate master', () => {
      if (typeof HX.toggleMonitorDim === 'function') HX.toggleMonitorDim();
    });
    add('act:cpu', 'Mixer', 'Toggle Track Performance Impact (CPU)', 'Show/hide per-track DSP load bars in Mixer', 'C', 'cpu meter dsp load live 12', () => {
      if (typeof HX.togglePerformanceImpact === 'function') HX.togglePerformanceImpact();
    });
    add('act:groove', 'Tools', 'Open Groove Drummer', 'Generate breathing multi-section drum parts & fills', '', 'drums beat pattern', () => {
      if (typeof HX.openGrooveDrummer === 'function') HX.openGrooveDrummer();
      else if (HX.grooveDrummer && HX.grooveDrummer.open) HX.grooveDrummer.open();
    });
    add('act:video', 'Tools', 'Toggle Video Reference Track', 'Open floating synced video player for scoring', '', 'movie film score picture', () => {
      if (HX.videoTrack && HX.videoTrack.toggle) HX.videoTrack.toggle();
    });
    add('act:settings', 'App', 'Open Settings…', 'Audio devices, buffer latency, MIDI, plug-ins & Look', '⌘,', 'preferences audio buffer', () => {
      if (HX.settings && HX.settings.open) HX.settings.open();
    });
    add('act:shortcuts', 'App', 'Keyboard Shortcuts & Rebind…', 'View, search, rebind, or export keyboard shortcuts', '?', 'keys hotkeys keymap', () => {
      if (typeof HX.showHelp === 'function') HX.showHelp();
    });
    add('act:themeBuilder', 'App', 'Customize Theme & Colors…', 'Open Theme Switcher, Density & Custom Color Builder', '', 'colors dark light appearance', () => {
      const btn = typeof document !== 'undefined' && document.querySelector ? document.querySelector('#btnTheme') : null;
      if (HX.themes && HX.themes.openPopover) HX.themes.openPopover(btn);
    });
    add('act:tuning', 'Music', 'Song Key & Tuning Systems (.scl)…', 'Change global scale, A4 reference pitch, or Scala tuning', '', 'scale microtonal 432hz scala', () => {
      clickSel('#btnSongKey');
    });

    /* 4. Themes & Saved Custom Workspaces */
    const themeList = (HX.themes && Array.isArray(HX.themes.THEMES)) ? HX.themes.THEMES : [];
    themeList.forEach((th) => {
      if (!th || !th.id) return;
      const thLabel = th.label || th.name || th.id;
      add('theme:' + th.id, 'Theme', 'Theme: ' + thLabel, 'Switch color theme', '', 'color skin appearance ' + th.id + ' ' + thLabel, () => {
        if (typeof HX.setTheme === 'function') HX.setTheme(th.id);
        else if (HX.themes && HX.themes.setTheme) HX.themes.setTheme(th.id);
      });
    });
    const workspaces = (HX.layoutMode && typeof HX.layoutMode.listWorkspaces === 'function')
      ? HX.layoutMode.listWorkspaces()
      : [];
    workspaces.forEach((ws) => {
      if (!ws || !ws.name) return;
      add('ws:' + ws.name, 'Workspace', 'Workspace: ' + ws.name, 'Load saved custom workspace preset', '', 'custom layout preset', () => {
        if (HX.layoutMode && HX.layoutMode.loadWorkspace) HX.layoutMode.loadWorkspace(ws.name);
      });
    });

    /* 5. Live Session Tracks & Locators */
    const sess = HX.S && HX.S.session;
    const tracks = (sess && Array.isArray(sess.tracks)) ? sess.tracks : [];
    tracks.forEach((t, idx) => {
      if (!t || !t.id) return;
      add('track:' + t.id, 'Track', 'Select Track: ' + (t.name || ('Track ' + (idx + 1))),
        (t.kind ? String(t.kind).toUpperCase() : 'AUDIO') + (t.mute ? ' · Muted' : '') + (t.solo ? ' · Solo' : ''),
        '', 'jump focus channel strip', () => {
          if (typeof HX.select === 'function') HX.select(t.id);
        });
    });
    const locs = (sess && Array.isArray(sess.locators)) ? sess.locators : [];
    locs.forEach((l) => {
      if (!l) return;
      const barNum = Math.floor((Number(l.beat) || 0) / 4) + 1;
      add('loc:' + (l.id || l.name), 'Locator', 'Jump to: ' + (l.name || ('Bar ' + barNum)),
        'Bar ' + barNum + ' (beat ' + (Number(l.beat) || 0) + ')', '', 'section marker locator', () => {
          if (HX.locators && typeof HX.locators.jump === 'function' && l.id) HX.locators.jump(l.id);
          else if (typeof HX.locate === 'function') HX.locate(Number(l.beat) || 0);
        });
    });

    /* 6. Browser Devices / Plugins (quick-add to selected track) */
    const br = HX.S && HX.S.browser;
    if (br && typeof br === 'object') {
      const seenDev = new Set();
      ['audio_fx', 'instruments', 'midi_fx', 'tools', 'plugins'].forEach((catKey) => {
        const arr = br[catKey];
        if (!Array.isArray(arr)) return;
        for (let i = 0; i < arr.length && seenDev.size < 60; i++) {
          const it = arr[i];
          if (!it || !it.name || seenDev.has(it.name)) continue;
          seenDev.add(it.name);
          add('dev:' + it.name, 'Add Device', 'Add ' + it.name,
            (it.cat || catKey.replace('_', ' ')) + ' → selected track', '', 'plugin effect synth insert', () => {
              const tid = (HX.S && HX.S.ui && HX.S.ui.trackId) || (tracks[0] && tracks[0].id);
              if (typeof HX.addDevice === 'function' && tid) {
                HX.addDevice(tid, it);
              } else if (typeof HX.toast === 'function') {
                HX.toast('Selected ' + it.name + ' (open Library to drag onto a track)', 2200);
              }
            });
        }
      });
    }

    return items;
  }

  function fuzzyScore(item, q) {
    if (!q) return 1;
    const title = String(item.title || '').toLowerCase();
    const hay = (title + ' ' + item.cat + ' ' + item.subtitle + ' ' + item.keywords).toLowerCase();
    if (title === q) return 1000;
    if (title.startsWith(q)) return 600;
    const idxTitle = title.indexOf(q);
    if (idxTitle >= 0) return 400 - idxTitle;
    const tokens = q.split(/\s+/).filter(Boolean);
    if (tokens.length > 1 && tokens.every((tk) => hay.includes(tk))) return 320;
    const idxHay = hay.indexOf(q);
    if (idxHay >= 0) return 220 - Math.min(100, idxHay);
    /* Subsequence fuzzy match on title */
    let ti = 0;
    for (let qi = 0; qi < q.length; qi++) {
      ti = title.indexOf(q[qi], ti);
      if (ti < 0) return 0;
      ti++;
    }
    return 90;
  }

  function search(query) {
    const q = String(query || '').trim().toLowerCase();
    const all = buildItems();
    if (!q) {
      const recentIds = loadRecent();
      const recentMap = new Map(recentIds.map((id, i) => [id, i]));
      const recents = [];
      const rest = [];
      all.forEach((it) => {
        if (recentMap.has(it.id)) recents.push(Object.assign({}, it, { cat: 'Recent', _rIdx: recentMap.get(it.id) }));
        else rest.push(it);
      });
      recents.sort((a, b) => a._rIdx - b._rIdx);
      return recents.concat(rest).slice(0, MAX_RESULTS);
    }
    const scored = [];
    for (let i = 0; i < all.length; i++) {
      const s = fuzzyScore(all[i], q);
      if (s > 0) scored.push({ item: all[i], s });
    }
    scored.sort((a, b) => b.s - a.s);
    return scored.slice(0, MAX_RESULTS).map((x) => x.item);
  }

  function renderList() {
    if (!listEl || typeof HX.h !== 'function') return;
    const h = HX.h;
    if (listEl.replaceChildren) listEl.replaceChildren();
    else listEl.innerHTML = '';
    if (countEl) countEl.textContent = curItems.length + (curItems.length === 1 ? ' command' : ' commands');
    if (!curItems.length) {
      listEl.append(h('div.cmdp-empty', null, 'No matching commands — try "ableton", "export", "mono", or a track name.'));
      return;
    }
    activeIdx = Math.max(0, Math.min(activeIdx, curItems.length - 1));
    curItems.forEach((it, idx) => {
      const row = h('button.cmdp-item' + (idx === activeIdx ? '.on' : ''), {
        type: 'button',
        role: 'option',
        'aria-selected': String(idx === activeIdx),
        'data-idx': String(idx),
        onmouseenter: () => setActive(idx, false),
        onclick: () => executeItem(it),
      },
        h('span.cmdp-cat', null, it.cat),
        h('span.cmdp-main', null,
          h('span.cmdp-title', null, it.title),
          it.subtitle ? h('span.cmdp-sub', null, it.subtitle) : null),
        it.keys ? h('kbd.cmdp-kbd', null, it.keys) : null);
      listEl.append(row);
    });
  }

  function setActive(idx, scrollIntoView) {
    if (!curItems.length) return;
    activeIdx = (idx + curItems.length) % curItems.length;
    if (!listEl || !listEl.querySelectorAll) return;
    const rows = listEl.querySelectorAll('.cmdp-item');
    rows.forEach((r, i) => {
      const on = i === activeIdx;
      if (r.classList) r.classList.toggle('on', on);
      if (r.setAttribute) r.setAttribute('aria-selected', String(on));
      if (on && scrollIntoView && typeof r.scrollIntoView === 'function') {
        try { r.scrollIntoView({ block: 'nearest' }); } catch (_) {}
      }
    });
  }

  function executeItem(it) {
    if (!it) return false;
    close(false);
    pushRecent(it.id);
    try {
      if (typeof it.run === 'function') it.run();
      return true;
    } catch (e) {
      if (HX.toast) HX.toast('Command error: ' + (e && e.message ? e.message : e), 2600);
      return false;
    }
  }

  function ensureOverlay() {
    if (overlay || typeof document === 'undefined' || !HX.h) return overlay;
    const h = HX.h;
    inputEl = h('input#cmdPaletteInput.cmdp-input', {
      type: 'search',
      placeholder: 'Type a command, layout, theme, track, locator, or plug-in…',
      'aria-label': 'Search DAW commands',
      autocomplete: 'off',
      spellcheck: 'false',
      oninput: () => {
        curItems = search(inputEl.value);
        activeIdx = 0;
        renderList();
      },
    });
    countEl = h('span.cmdp-count', null, '');
    listEl = h('div.cmdp-list', { role: 'listbox', 'aria-label': 'Matching DAW commands' });
    const dlg = h('div.cmdp-dlg', {
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': 'Command Palette',
      onclick: (e) => e && e.stopPropagation && e.stopPropagation(),
    },
      h('div.cmdp-head', null, inputEl, h('kbd.cmdp-hint', null, 'Esc')),
      listEl,
      h('div.cmdp-foot', null,
        h('span', null, '↑↓ Navigate · ↩ Run · Esc Close'),
        countEl));
    overlay = h('div.overlay.cmdp-ov#cmdPaletteOverlay', {
      hidden: true,
      onclick: () => close(true),
    }, dlg);
    overlay.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        e.preventDefault(); e.stopPropagation();
        close(true);
      } else if (e.key === 'ArrowDown') {
        e.preventDefault(); e.stopPropagation();
        setActive(activeIdx + 1, true);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault(); e.stopPropagation();
        setActive(activeIdx - 1, true);
      } else if (e.key === 'Enter') {
        e.preventDefault(); e.stopPropagation();
        if (curItems[activeIdx]) executeItem(curItems[activeIdx]);
      } else if (e.key === 'Tab') {
        e.preventDefault();
        setActive(activeIdx + (e.shiftKey ? -1 : 1), true);
      }
    });
    if (document.body) document.body.append(overlay);
    return overlay;
  }

  function isOpen() {
    return !!(overlay && !overlay.hidden);
  }

  function open(initialQuery) {
    ensureOverlay();
    if (!overlay) return false;
    prevFocus = typeof document !== 'undefined' ? document.activeElement : null;
    if (inputEl) inputEl.value = initialQuery != null ? String(initialQuery) : '';
    curItems = search(inputEl ? inputEl.value : '');
    activeIdx = 0;
    renderList();
    overlay.hidden = false;
    if (inputEl && typeof inputEl.focus === 'function') {
      try { inputEl.focus(); } catch (_) {}
    }
    return true;
  }

  function close(restoreFocus) {
    if (!overlay || overlay.hidden) return false;
    overlay.hidden = true;
    const back = prevFocus;
    prevFocus = null;
    if (restoreFocus !== false && back && typeof back.focus === 'function') {
      try { back.focus(); } catch (_) {}
    }
    return true;
  }

  function toggle() {
    return isOpen() ? close(true) : open('');
  }

  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', (e) => {
      const mod = !!(e.metaKey || e.ctrlKey);
      if (mod && e.shiftKey && !e.altKey && (e.key === 'P' || e.key === 'p' || e.code === 'KeyP')) {
        if (HX.noEngineScreen && HX.noEngineScreen()) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        toggle();
      }
    }, true);
    const bindMenuTrigger = () => {
      const btn = document.querySelector && document.querySelector('#btnHelpCmdPalette');
      if (btn && !btn._cmdpBound) {
        btn._cmdpBound = true;
        btn.addEventListener('click', () => {
          const pop = document.querySelector && document.querySelector('#helpPop');
          if (pop) pop.hidden = true;
          open('');
        });
      }
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindMenuTrigger);
    else bindMenuTrigger();
  }

  HX.commandPalette = {
    open,
    close,
    toggle,
    isOpen,
    buildItems,
    search,
    run: (id) => {
      const it = buildItems().find((x) => x.id === id);
      return it ? executeItem(it) : false;
    },
  };
})();
