/* Hypnomix · keyboard shortcuts table and help overlay (single source of truth). */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;

  /* Every shortcut the DAW page binds, grouped for the '?' help overlay.
     `binds` lists canonical key tokens used by the drift test to verify that
     every key handled in app.js, arrange.js, clips.js, groups.js and browser.js
     is documented here. */
  HX.SHORTCUTS = [
    /* Transport */
    { group: 'Transport', label: 'Play / stop', keys: 'Space', binds: ['Space'] },
    { group: 'Transport', label: 'Stop twice → start', keys: 'Space Space', binds: ['Space'] },
    { group: 'Transport', label: 'Go to start', keys: 'Home / ↩', binds: ['Home', 'Enter'] },
    { group: 'Transport', label: 'Go to end', keys: 'End', binds: ['End'] },
    { group: 'Transport', label: 'Move by bar', keys: '← →', binds: ['ArrowLeft', 'ArrowRight'] },
    { group: 'Transport', label: 'Move by 4 bars', keys: '⇧← ⇧→', binds: ['Shift+ArrowLeft', 'Shift+ArrowRight'] },
    { group: 'Transport', label: 'Loop on/off', keys: 'L', binds: ['L'] },
    { group: 'Transport', label: 'Loop to selected clip', keys: '⌘L', binds: ['Mod+L'] },
    { group: 'Transport', label: 'Record arm', keys: 'F9', binds: ['F9'] },
    { group: 'Transport', label: 'Metronome', keys: 'O  (K)', binds: ['O', 'K'] },
    { group: 'Transport', label: 'Tap tempo', keys: 'T', binds: ['T'] },

    /* Editing */
    { group: 'Editing', label: 'Undo / redo', keys: '⌘Z  ⇧⌘Z  (⌘Y)', binds: ['Mod+Z', 'Mod+Shift+Z', 'Mod+Y'] },
    { group: 'Editing', label: 'Save the session', keys: '⌘S', binds: ['Mod+S'] },
    { group: 'Editing', label: 'Save As (new snapshot)', keys: '⇧⌘S', binds: ['Mod+Shift+S'] },
    { group: 'Editing', label: 'Insert audio track', keys: '⌘T', binds: ['Mod+T'] },
    { group: 'Editing', label: 'Insert MIDI track', keys: '⇧⌘T', binds: ['Mod+Shift+T'] },
    { group: 'Editing', label: 'Add track menu', keys: '⌥⌘N', binds: ['Mod+Alt+N'] },
    { group: 'Editing', label: 'Rename selected track', keys: '⌘R', binds: ['Mod+R'] },
    { group: 'Editing', label: 'Split clip at playhead', keys: '⌘E', binds: ['Mod+E'] },
    { group: 'Editing', label: 'Insert silence (loop or clip span)', keys: '⌘I', binds: ['Mod+I'] },
    { group: 'Editing', label: 'Duplicate time (loop or clip span)', keys: '⇧⌘D', binds: ['Mod+Shift+D'] },
    { group: 'Editing', label: 'Delete time (loop or clip span)', keys: '⇧⌘⌫', binds: ['Mod+Shift+Backspace', 'Mod+Shift+Delete'] },
    { group: 'Editing', label: 'Cut time (loop or clip span)', keys: '⇧⌘X', binds: ['Mod+Shift+X'] },
    { group: 'Editing', label: 'Paste time (from Cut Time)', keys: '⇧⌘V', binds: ['Mod+Shift+V'] },
    { group: 'Editing', label: 'Crossfade adjacent clips', keys: '⌥⌘F', binds: ['Mod+Alt+F'] },
    { group: 'Editing', label: 'Crossfade shape', keys: '⇧⌥⌘F', binds: ['Mod+Shift+Alt+F'] },
    { group: 'Editing', label: 'Mute / unmute clip', keys: '0', binds: ['0'] },
    { group: 'Editing', label: 'Delete clip', keys: '⌫', binds: ['Delete', 'Backspace'] },
    { group: 'Editing', label: 'Group selected tracks', keys: '⌘G', binds: ['Mod+G'] },
    { group: 'Editing', label: 'Select track above / below', keys: '↑ ↓', binds: ['ArrowUp', 'ArrowDown'] },
    { group: 'Editing', label: 'Mute / solo selected track', keys: 'M  S', binds: ['M', 'S'] },
    { group: 'Editing', label: 'Solo only this track', keys: '⌥-click S', binds: [] },
    { group: 'Editing', label: 'Select one more / a range', keys: '⌘-click  ⇧-click', binds: [] },
    { group: 'Editing', label: 'Drag without snapping', keys: '⌘-drag', binds: [] },
    { group: 'Editing', label: 'Import audio', keys: 'drop files', binds: [] },

    /* Views */
    { group: 'Views', label: 'Arrange · Session · Mixer · Review · Record', keys: '⌘1 ⌘2 ⌘3 ⌘4 ⌘5', binds: ['Mod+1', 'Mod+2', 'Mod+3', 'Mod+4', 'Mod+5'] },
    { group: 'Views', label: 'Switch Arrange / Session', keys: 'Tab  (⌥Tab)', binds: ['Tab', 'Alt+Tab'] },
    { group: 'Views', label: 'Zoom in / out in time', keys: '+ −  (pinch, ⌘-scroll)', binds: ['+', '=', '-', '_'] },
    { group: 'Views', label: 'Zoom to fit the song', keys: 'Z', binds: ['Z'] },
    { group: 'Views', label: 'Move in time', keys: '⇧-scroll', binds: [] },
    { group: 'Views', label: 'All tracks taller / shorter', keys: '⌥+ ⌥−  (⌥-scroll)', binds: ['Alt+=', 'Alt+-'] },
    { group: 'Views', label: 'One track taller / shorter', keys: 'drag its header’s lower edge', binds: [] },
    { group: 'Views', label: 'Grid narrower / wider', keys: '⌥1 ⌥2', binds: ['Alt+1', 'Alt+2'] },
    { group: 'Views', label: 'Triplet grid · Snap on/off', keys: '⌥3 ⌥4', binds: ['Alt+3', 'Alt+4'] },
    { group: 'Views', label: 'Follow playhead', keys: 'F', binds: ['F'] },
    { group: 'Views', label: 'Hide / show the Devices / Clip panel', keys: '⌘⌥P', binds: ['Mod+Alt+P'] },
    { group: 'Views', label: 'Light / dark theme', keys: '⇧T', binds: ['Shift+T'] },
    { group: 'Views', label: 'Keyboard shortcuts', keys: '?', binds: ['?'] },
    { group: 'Views', label: 'Close overlay / dialog', keys: 'Esc', binds: ['Escape'] },

    /* Browser */
    { group: 'Browser', label: 'Browser search', keys: '⌘F', binds: ['Mod+F'] },
    { group: 'Browser', label: 'Clear browser search', keys: 'Esc', binds: ['Escape'] },
    { group: 'Browser', label: 'Hide / show browser', keys: '⌘⌥B', binds: ['Mod+Alt+B'] },

    /* Assistant */
    { group: 'Assistant', label: 'Palette + chat', keys: '⌘K', binds: ['Mod+K'] },
    { group: 'Assistant', label: 'Approve / cancel newest card', keys: '⏎  Esc', binds: ['Enter', 'Escape'] },
    { group: 'Assistant', label: 'Hide / show the Assistant', keys: '⌘J', binds: ['Mod+J'] },
    { group: 'Assistant', label: 'Assistant full height / beside devices', keys: '⌘⇧J', binds: ['Mod+Shift+J'] },

    /* Session view */
    { group: 'Session', label: 'Launch scene', keys: '1 – 8', binds: ['1', '2', '3', '4', '5', '6', '7', '8'] },
    { group: 'Session', label: 'Into the clip slots', keys: 'Tab', binds: ['Tab'] },
    { group: 'Session', label: 'Move between slots', keys: '← → ↑ ↓', binds: ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'] },
    { group: 'Session', label: 'Launch the focused slot', keys: '⏎  Space', binds: ['Enter', 'Space'] },
    { group: 'Session', label: 'Clear the focused slot', keys: '⌫', binds: ['Delete', 'Backspace'] },
    { group: 'Session', label: 'Pick a region chip, then put it in a slot', keys: '⏎  then ⏎', binds: ['Enter'] },
    { group: 'Session', label: 'Let go of a picked region', keys: 'Esc', binds: ['Escape'] },

    /* Piano roll (the Clip tab of a MIDI clip; these keys work while the piano roll has the focus) */
    { group: 'Piano roll', label: 'Move a note · change its length', keys: 'drag · drag its right edge', binds: [] },
    { group: 'Piano roll', label: 'Draw a note', keys: 'drag on the empty grid', binds: [] },
    { group: 'Piano roll', label: 'Transpose · by an octave', keys: '↑ ↓  ⇧↑ ⇧↓', binds: [] },
    { group: 'Piano roll', label: 'Delete notes', keys: '⌫', binds: [] },
    { group: 'Piano roll', label: 'Duplicate notes', keys: '⌘D', binds: [] },
    { group: 'Piano roll', label: 'Select all notes', keys: '⌘A', binds: [] },
    { group: 'Piano roll', label: 'Velocity', keys: '⌥-drag up / down', binds: [] },
    { group: 'Piano roll', label: 'No snapping', keys: '⌘-drag', binds: [] },

    /* Automation lane (with a lane header focused) */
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
  ];

  let prevFocus = null;
  const typing = () => { const a = document.activeElement; return !!(a && (/INPUT|TEXTAREA|SELECT/.test(a.tagName) || a.isContentEditable)); };

  HX.hideHelp = function () {
    const o = HX.$('#helpOverlay');
    if (!o || o.hidden) return;
    o.hidden = true;
    const back = prevFocus;
    prevFocus = null;
    try { if (back && back.focus) back.focus(); } catch (e) {}
  };

  HX.showHelp = function () {
    const o = HX.$('#helpOverlay');
    if (!o) return;
    if (!o.hidden) return;
    prevFocus = document.activeElement;
    const cols = h('div.cols');
    let lastGroup = null;
    HX.SHORTCUTS.forEach((item) => {
      if (item.group !== lastGroup) {
        lastGroup = item.group;
        cols.append(h('div.grp.label', null, item.group));
      }
      cols.append(h('div.k', null, h('span', null, item.label), h('kbd', null, item.keys)));
    });
    const closeBtn = h('button.btn.help-close', { type: 'button', 'aria-label': 'Close shortcuts', onclick: HX.hideHelp }, 'Close');
    const dialog = h('div.help', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Keyboard shortcuts', tabindex: '-1' },
      h('h3', null, 'Keyboard shortcuts', h('small', null, 'Esc to close'), closeBtn),
      cols);
    o.replaceChildren(dialog);
    o.hidden = false;
    HX.emit('help', o);
    o.onclick = (e) => { if (e.target === o) HX.hideHelp(); };
    /* the list takes the keyboard while it is open: Esc and ? close it whatever has the focus, and Tab goes round the
       list's own controls (Close, the tour button), never to the page behind it */
    o.onkeydown = (e) => {
      if (e.key === 'Escape' || (e.key === '?' && !typing())) { e.preventDefault(); e.stopPropagation(); HX.hideHelp(); return; }
      if (e.key !== 'Tab') return;
      e.preventDefault(); e.stopPropagation();
      const f = [...o.querySelectorAll('button, a[href], [tabindex]')].filter((x) => x !== dialog && !x.disabled && x.tabIndex >= 0);
      if (!f.length) { dialog.focus(); return; }
      const i = f.indexOf(document.activeElement);
      f[i < 0 ? (e.shiftKey ? f.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + f.length) % f.length].focus();
    };
    try { closeBtn.focus(); } catch (e) {}
  };
})();
