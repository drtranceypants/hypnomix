/* Universal Right-Click "Ask AI About Selection" Modal
 * Lets producers right-click any clip, multi-clip selection, highlighted timeline section,
 * track header, or mixer channel and send a context-rich natural-language request directly
 * to the bottom AI Assistant (which executes the edit live and reports back).
 */
(() => {
  'use strict';
  const HX = (window.HX = window.HX || {});

  function h(tag, attrs, ...children) {
    if (typeof HX.h === 'function') return HX.h(tag, attrs, ...children);
    const parts = tag.split(/(?=[.#])/);
    const el = document.createElement(parts[0] || 'div');
    for (let i = 1; i < parts.length; i++) {
      if (parts[i][0] === '#') el.id = parts[i].slice(1);
      else if (parts[i][0] === '.') el.classList.add(parts[i].slice(1));
    }
    if (attrs) {
      Object.keys(attrs).forEach((k) => {
        const v = attrs[k];
        if (v == null || v === false) return;
        if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
        else el.setAttribute(k, v === true ? '' : String(v));
      });
    }
    children.flat(Infinity).forEach((c) => {
      if (c == null || c === false) return;
      el.append(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
    });
    return el;
  }

  function beatsPerBar() {
    const sess = (HX.S && HX.S.session) || {};
    const m = Array.isArray(sess.meter) ? sess.meter : [4, 4];
    const num = Math.max(1, Number(m[0]) || 4);
    const den = Math.max(1, Number(m[1]) || 4);
    return (num * 4) / den;
  }

  function beatToBar(beat) {
    const bpb = beatsPerBar();
    return Math.max(1, Math.floor((Number(beat) || 0) / bpb) + 1);
  }

  function safeLabel(s) {
    return String(s || '').replace(/[\r\n\[\]]+/g, ' ').trim().slice(0, 80);
  }

  function buildContextSummary(ctx) {
    const sess = (HX.S && HX.S.session) || {};
    const bpm = Math.round(Number(sess.tempo) || 120);
    const key = sess.key ? safeLabel(sess.key) + (sess.scale ? (' ' + safeLabel(sess.scale)) : '') : '';
    const badges = [];
    const lines = [];
    let title = 'Ask AI About Selection';
    let scopeKind = (ctx && ctx.kind) || 'song';

    if (ctx && ctx.kind === 'scene') {
      const sName = safeLabel(ctx.sceneName || ('Scene ' + ((Number(ctx.sceneIndex) || 0) + 1)));
      title = ctx.track && ctx.track.name
        ? ('Ask AI · ' + safeLabel(ctx.track.name) + ' · ' + sName)
        : ('Ask AI · Session Scene "' + sName + '"');
      badges.push('Session View');
      badges.push(sName);
      if (ctx.track && ctx.track.name) {
        const tName = safeLabel(ctx.track.name);
        badges.push('Track: ' + tName);
        lines.push('Target: Session View clip slot on track "' + tName + '" (id ' + safeLabel(ctx.track.id) + ') in scene "' + sName + '" (row ' + ((Number(ctx.sceneIndex) || 0) + 1) + ').');
      } else {
        lines.push('Target: Session View scene "' + sName + '" (row ' + ((Number(ctx.sceneIndex) || 0) + 1) + ').');
      }
    } else if (ctx && ctx.kind === 'section' && Number.isFinite(ctx.startBeat) && Number.isFinite(ctx.endBeat)) {
      const sb = beatToBar(ctx.startBeat);
      const eb = Math.max(sb, Math.ceil(ctx.endBeat / beatsPerBar()));
      title = ctx.sectionName
        ? ('Ask AI · ' + safeLabel(ctx.sectionName) + ' (Bars ' + sb + '–' + eb + ')')
        : ('Ask AI · Bars ' + sb + '–' + eb);
      badges.push('Bars ' + sb + '–' + eb);
      if (ctx.track && ctx.track.name) {
        badges.push('Track: ' + safeLabel(ctx.track.name));
        lines.push('Target: Track "' + safeLabel(ctx.track.name) + '" (id ' + safeLabel(ctx.track.id) + ') during Bars ' + sb + '–' + eb + ' (beats ' + ctx.startBeat.toFixed(2) + '–' + ctx.endBeat.toFixed(2) + ').');
      } else {
        const tCount = Array.isArray(sess.tracks) ? sess.tracks.length : 0;
        badges.push(tCount > 0 ? ('All ' + tCount + ' tracks') : 'Full Song');
        lines.push('Target: Selected song section Bars ' + sb + '–' + eb + ' (beats ' + ctx.startBeat.toFixed(2) + '–' + ctx.endBeat.toFixed(2) + ') across the session.');
      }
    } else if (ctx && ctx.kind === 'clips' && Array.isArray(ctx.clips) && ctx.clips.length > 0) {
      const uniqueTracks = [];
      let minB = Infinity;
      let maxB = -Infinity;
      const items = ctx.clips.filter((x) => x && typeof x === 'object');   /* a stale selection can hold empty slots */
      items.forEach((item) => {
        if (item.track && item.track.name && !uniqueTracks.includes(item.track.name)) {
          uniqueTracks.push(item.track.name);
        }
        if (item.clip) {
          const st = Number(item.clip.start) || 0;
          const en = st + Math.max(0.25, Number(item.clip.len) || 4);
          if (st < minB) minB = st;
          if (en > maxB) maxB = en;
        }
      });
      const sb = Number.isFinite(minB) ? beatToBar(minB) : 1;
      const eb = Number.isFinite(maxB) ? Math.max(sb, Math.ceil(maxB / beatsPerBar())) : sb;
      title = 'Ask AI · ' + ctx.clips.length + ' Selected Clips';
      badges.push(ctx.clips.length + ' clips');
      badges.push(uniqueTracks.length + ' track' + (uniqueTracks.length === 1 ? '' : 's'));
      badges.push('Bars ' + sb + '–' + eb);
      const clipNames = items.slice(0, 6).map((x) => '"' + safeLabel(x.clip && x.clip.name || 'Clip') + '" on ' + safeLabel(x.track && x.track.name || 'Track')).join(', ');
      lines.push('Target: ' + ctx.clips.length + ' selected clips (' + clipNames + (ctx.clips.length > 6 ? ', …' : '') + ') spanning Bars ' + sb + '–' + eb + '.');
    } else if (ctx && ctx.kind === 'clip' && ctx.clip) {
      const c = ctx.clip;
      const tr = ctx.track || {};
      const sb = beatToBar(c.start);
      const eb = Math.max(sb, Math.ceil(((Number(c.start) || 0) + Math.max(0.25, Number(c.len) || 4)) / beatsPerBar()));
      title = 'Ask AI · Clip "' + (c.name || 'Clip') + '"';
      badges.push(c.kind === 'midi' ? 'MIDI Clip' : 'Audio Clip');
      if (tr.name) badges.push(tr.name);
      badges.push('Bars ' + sb + '–' + eb);
      lines.push('Target: ' + (c.kind === 'midi' ? 'MIDI' : 'Audio') + ' clip "' + safeLabel(c.name || c.id) + '" (id ' + safeLabel(c.id) + ') on track "' + safeLabel(tr.name || tr.id || '') + '" at Bars ' + sb + '–' + eb + '.');
    } else if (ctx && ctx.kind === 'device' && ctx.device) {
      const d = ctx.device;
      const tr = ctx.track || {};
      title = 'Ask AI · ' + (d.name || 'Device') + (tr.name ? (' on ' + tr.name) : '');
      badges.push('Plug-in / Device');
      if (d.name) badges.push(d.name);
      if (tr.name) badges.push(tr.name);
      lines.push('Target: Device "' + safeLabel(d.name || 'Plug-in') + '" on track "' + safeLabel(tr.name || tr.id || '') + '".');
    } else if (ctx && ctx.kind === 'track' && ctx.track) {
      const tr = ctx.track;
      title = 'Ask AI · Track "' + (tr.name || 'Track') + '"';
      badges.push(tr.isMaster ? 'Master Bus' : tr.isReturn ? 'Return Bus' : (tr.kind === 'midi' ? 'MIDI Track' : 'Audio Track'));
      badges.push(tr.name || 'Track');
      lines.push('Target: Track "' + safeLabel(tr.name || tr.id) + '" (id ' + safeLabel(tr.id) + ', kind ' + safeLabel(tr.kind || 'audio') + ').');
    } else {
      title = 'Ask AI · Current Song';
      badges.push('Full Song');
      lines.push('Target: Current session.');
    }

    badges.push(bpm + ' BPM');
    if (key) badges.push(key);
    lines.push('Session context: ' + bpm + ' BPM' + (key ? (', Key ' + key) : '') + '.');

    return { title, badges, contextPrefix: lines.join(' '), scopeKind };
  }

  function quickPromptsFor(scopeKind) {
    if (scopeKind === 'clip' || scopeKind === 'clips') {
      return [
        'Chop & sample-flip this clip into a rhythmic variation',
        'Build a smooth reverb automation swell across this clip',
        'Add warm saturation & gentle sidechain pumping here',
        'Tighten timing, clean silence & polish levels on this clip',
      ];
    }
    if (scopeKind === 'device') {
      return [
        'Dial in a warm, balanced studio preset on this plug-in',
        'Automate a smooth intensity sweep on this effect into the chorus',
        'Subtly tighten tone & dynamics without losing natural feel',
        'Compare an alternate creative sound-design setting on this device',
      ];
    }
    if (scopeKind === 'track') {
      return [
        'Saturate & thicken this track with a smooth automation curve',
        'Add subtle lush vocal harmonies & hall reverb space',
        'Carve muddy low-mids and add studio presence EQ + compression',
        'Automate a gentle filter sweep into each chorus',
      ];
    }
    return [
      'Add gentle sidechain pumping to the song during this section',
      'Add a drum riser and pre-drop breakdown to just this section',
      'Layer a rhythmic shaker & subtle percussion in this section',
      'Build a lush indie-folk harmony & warm tape reverb swell here',
    ];
  }

  let activeBackdrop = null;
  let prevFocus = null;

  function closeModal() {
    if (activeBackdrop) {
      activeBackdrop.remove();
      activeBackdrop = null;
    }
    const back = prevFocus;
    prevFocus = null;
    if (back && back.isConnected !== false && typeof back.focus === 'function') {
      try { back.focus(); } catch (_) {}
    }
  }

  function dispatchToAssistant(contextPrefix, userPrompt) {
    const clean = String(userPrompt || '').trim();
    if (!clean) return;
    const fullPrompt = '[' + contextPrefix + ']\n' + clean;
    if (typeof HX.assistantAsk === 'function') {
      const res = HX.assistantAsk(fullPrompt);
      if (res !== false) closeModal();
      return;
    }
    if (HX.toast) HX.toast('AI Assistant is not available right now.', 2400);
  }

  function openAskAiSelection(ctx) {
    closeModal();
    prevFocus = document.activeElement;
    const info = buildContextSummary(ctx || {});
    const chips = quickPromptsFor(info.scopeKind);

    const textarea = h('textarea.hx-aai-input#hxAskAiInput', {
      rows: '3',
      placeholder: 'Describe what you want the AI to do to this selection (e.g. "add gentle pumping here", "build a reverb automation swell", "add a drum riser + breakdown", "layer a shaker")…',
      'aria-label': 'Ask AI instruction for selected area',
    });

    const sendBtn = h('button.btn.sm.prim#hxAskAiSend', {
      type: 'button',
      onclick: () => dispatchToAssistant(info.contextPrefix, textarea.value),
    }, '✦ Run in AI Assistant');

    const cancelBtn = h('button.btn.sm#hxAskAiCancel', {
      type: 'button',
      onclick: () => closeModal(),
    }, 'Cancel');

    textarea.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        if (textarea.value.trim()) dispatchToAssistant(info.contextPrefix, textarea.value);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        e.stopImmediatePropagation();
        closeModal();
      }
    });

    const card = h('div.hx-aai-card', {
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': info.title,
      onclick: (e) => e.stopPropagation(),
    },
      h('div.hx-aai-head', null,
        h('div.hx-aai-title-wrap', null,
          h('span.hx-aai-badge', null, '✦ Ask AI'),
          h('h3.hx-aai-title', null, info.title)),
        h('button.hx-aai-close', {
          type: 'button',
          'aria-label': 'Close Ask AI modal',
          onclick: () => closeModal(),
        }, '×')),
      h('div.hx-aai-ctx', null,
        ...info.badges.map((b) => h('span.hx-aai-pill', null, b))),
      textarea,
      h('div.hx-aai-chips-lbl', null, 'Quick ideas (click to run or edit):'),
      h('div.hx-aai-chips', null,
        ...chips.map((txt) =>
          h('button.hx-aai-chip', {
            type: 'button',
            onclick: () => {
              textarea.value = txt;
              textarea.focus();
            },
          }, txt))),
      h('div.hx-aai-foot', null,
        h('span.hx-aai-hint', null, 'Enter to run · Shift+Enter for newline · runs in the bottom AI Assistant'),
        h('div.hx-aai-acts', null, cancelBtn, sendBtn)));

    /* Tab stays inside the dialog (aria-modal): it never walks into the page behind the backdrop */
    card.addEventListener('keydown', (e) => {
      if (e.key !== 'Tab') return;
      const f = Array.prototype.filter.call(card.querySelectorAll('button, textarea, input, select, [tabindex]:not([tabindex="-1"])'), (el) => !el.disabled);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });

    /* only a click that starts AND ends on the backdrop closes: selecting text in the box and letting go
       outside the card makes a click on the backdrop too, and would throw away what was typed */
    let downOnBackdrop = false;
    const backdrop = h('div.hx-aai-backdrop#hxAskAiSelectionModal', {
      onpointerdown: (e) => { downOnBackdrop = e.target === backdrop; },
      onclick: (e) => { if (e.target === backdrop && downOnBackdrop) closeModal(); downOnBackdrop = false; },
    }, card);

    activeBackdrop = backdrop;
    document.body.append(backdrop);
    requestAnimationFrame(() => {
      if (activeBackdrop !== backdrop) return;   /* closed (or replaced) before the next frame */
      try { textarea.focus(); } catch (_) {}
    });
  }

  function onAskAiEscape(e) {
    /* our own dialog is open: Escape closes it wherever the focus is (also once the engine has gone away) */
    if (!activeBackdrop || !activeBackdrop.isConnected) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopImmediatePropagation();
      closeModal();
    }
  }
  document.addEventListener('keydown', onAskAiEscape);

  HX.askAIForSelection = openAskAiSelection;
  HX.closeAskAISelection = closeModal;

  function bindGlobalControlContextMenus() {
    const bind = (sel, buildItems, ariaLbl) => {
      const el = document.querySelector(sel);
      if (!el || el._hxCtxBound) return;
      el._hxCtxBound = true;
      el.addEventListener('contextmenu', (e) => {
        if (typeof HX.openContextMenu !== 'function') return;
        e.preventDefault();
        const items = buildItems().filter(Boolean);
        if (items.length) HX.openContextMenu(e.clientX, e.clientY, items, ariaLbl);
      });
    };

    bind('#tempoField', () => {
      const bpm = Math.round((Number(HX.S && HX.S.session && HX.S.session.tempo) || 120) * 10) / 10;
      const minB = (HX.tempo && Number(HX.tempo.MIN_BPM)) || 20;
      const maxB = (HX.tempo && Number(HX.tempo.MAX_BPM)) || 300;
      const halfB = Math.max(minB, Math.round((bpm / 2) * 10) / 10);
      const dblB = Math.min(maxB, Math.round((bpm * 2) * 10) / 10);
      return [
        { header: 'Tempo · ' + bpm + ' BPM' },
        HX.tempo && HX.tempo.setBpm && { label: 'Half-Time (½× · ' + halfB + ' BPM)', run: () => HX.tempo.setBpm(halfB) },
        HX.tempo && HX.tempo.setBpm && { label: 'Double-Time (2× · ' + dblB + ' BPM)', run: () => HX.tempo.setBpm(dblB) },
        { sep: true },
        HX.tapMetro && { label: 'Tap Tempo & Metronome Studio…', kbd: '⌥⇧J', run: () => HX.tapMetro.open() },
        HX.speedTrainer && { label: 'BPM Speed Trainer…', kbd: '⌥⇧B', run: () => HX.speedTrainer.open() },
        HX.tempoCalc && { label: 'Delay & Reverb BPM Calculator…', kbd: '⌥⇧D', run: () => HX.tempoCalc.open() },
      ];
    }, 'Tempo options');

    bind('#btnMetro', () => [
      { header: 'Metronome & Timing' },
      HX.tapMetro && { label: 'Tap Tempo & Metronome Studio…', kbd: '⌥⇧J', run: () => HX.tapMetro.open() },
      HX.speedTrainer && { label: 'BPM Speed Trainer…', kbd: '⌥⇧B', run: () => HX.speedTrainer.open() },
    ], 'Metronome options');

    bind('#topMasterMeter', () => [
      { header: 'Master Output & Loudness' },
      HX.masterAnalyzer && { label: 'Master Analyzer & Loudness Studio…', kbd: '⌥⇧M', run: () => HX.masterAnalyzer.open() },
      HX.gainStaging && { label: 'Gain Staging & Headroom…', kbd: '⌥⇧W', run: () => HX.gainStaging.open() },
      HX.monitorTranslate && { label: 'Monitor Translation & Mono Check…', kbd: '⌥⇧L', run: () => HX.monitorTranslate.open() },
      HX.refDeck && { label: 'Reference Track A/B Deck…', kbd: '⌥⇧R', run: () => HX.refDeck.open() },
      { sep: true },
      HX.resetPeaks && { label: 'Reset Peak Holds', run: () => HX.resetPeaks() },
      { label: '✦ Ask AI about Master Mix…', run: () => openAskAiSelection({ kind: 'song' }) },
    ], 'Master output options');

    bind('#btnSongKey', () => [
      { header: 'Key, Scale & Harmony' },
      HX.camelotWheel && { label: 'Camelot Wheel & Harmonic Compass…', kbd: '⌥⇧K', run: () => HX.camelotWheel.open() },
      HX.chordPads && { label: 'Chord Pads & Progression Builder…', kbd: '⌥⇧C', run: () => HX.chordPads.open() },
      HX.tunerGen && { label: 'Chromatic Tuner & Signal Generator…', kbd: '⌥⇧U', run: () => HX.tunerGen.open() },
    ], 'Song key options');

    bind('#tabRemix', () => [
      { header: 'Remix Studio' },
      { label: 'Open Song Remixer', kbd: '⌘8', run: () => HX.setView && HX.setView('remix') },
      HX.remixMode && HX.remixMode.scanSong && { label: 'Scan Song & Detect Sections', run: () => { HX.setView && HX.setView('remix'); HX.remixMode.scanSong(); } },
      { label: '✦ Ask AI to Remix Current Song…', run: () => openAskAiSelection({ kind: 'song' }) },
    ], 'Remix tab options');

    bind('#btnLoop', () => {
      const lp = HX.S && HX.S.session && HX.S.session.loop;
      return [
        { header: 'Loop & Sections' },
        HX.loopSelectedClips && { label: 'Loop Selected Clips', kbd: '⌘L', run: () => HX.loopSelectedClips() },
        HX.arrangeSections && { label: 'Arrangement Sections…', kbd: '⌥⇧A', run: () => HX.arrangeSections.open() },
        lp && lp.end > lp.start && {
          label: '✦ Ask AI about Loop Range…',
          run: () => openAskAiSelection({ kind: 'section', startBeat: lp.start, endBeat: lp.end, sectionName: 'Loop Range' }),
        },
      ];
    }, 'Loop options');
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindGlobalControlContextMenus);
  else bindGlobalControlContextMenus();
})();
