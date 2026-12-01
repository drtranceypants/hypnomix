/* Hypnomix · Mixer. Faders use Ardour's fader law (+6 dB top); meters are IEC-style, three hard colour zones,
   peak (light) over RMS (solid) when the engine computes RMS, with peak hold.
   Strips: colour (click the chip), order (drag the name sideways), delete (×, asks first), every send. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const INS_DEFAULT_SLOTS = 5;
  const raf = (fn) => (typeof requestAnimationFrame === 'function' ? requestAnimationFrame(fn) : fn());
  let root, refs = {}, showDelay = false, insPages = {}, hasAutoScrolled = false, currentInsSlots = INS_DEFAULT_SLOTS, mxRO = null;

  function scrollToFaders() {
    const mx = root && root.querySelector('.mx');
    if (!mx) return;
    mx.scrollTop = Math.max(0, mx.scrollHeight - mx.clientHeight);
  }

  function fillInserts(ins, t, maxSlots) {
    if (!ins || !t) return;
    ins.innerHTML = '';
    const show = () => { HX.select(t.id); S.ui.bottom = 'devices'; HX.emit('bottom'); };
    const totalDevs = t.devices.length;
    const cap = Math.max(2, maxSlots || INS_DEFAULT_SLOTS);
    const needPager = totalDevs >= cap;
    const perPage = needPager ? Math.max(1, cap - 2) : cap;
    const pages = Math.max(1, Math.ceil(totalDevs / perPage));
    const page = Math.min(pages - 1, Math.max(0, insPages[t.id] || 0));
    insPages[t.id] = page;
    const slice = t.devices.slice(page * perPage, (page + 1) * perPage);
    slice.forEach((d) => ins.append(h('div.ins' + (d.on ? '' : '.off'), { title: d.name, 'data-info': d.name + ' · click to show in the device chain', onclick: show }, h('i'), h('span.ins-lbl', null, d.name))));
    const addPluginHere = (e) => {
      e.stopPropagation();
      show();
      const anchor = e.currentTarget;
      if (HX.openDevicePicker) HX.openDevicePicker(t, anchor);
    };
    const addSlot = () => h('div.ins.empty', { onclick: addPluginHere, 'data-info': 'Add plugin to ' + t.name }, h('span.ins-lbl', null, '+ Add plugin'));
    if (needPager) {
      for (let i = slice.length; i < perPage; i++) ins.append(addSlot());
      ins.append(addSlot());
      const goPage = (delta) => (e) => {
        e.stopPropagation();
        insPages[t.id] = (page + delta + pages) % pages;
        fillInserts(ins, t, currentInsSlots);
      };
      ins.append(h('div.ins-pager', null,
        h('button.ins-pg-btn', { type: 'button', 'aria-label': 'Previous plugins page', 'data-info': 'Previous plugins page', onclick: goPage(-1) }, '‹'),
        h('button.ins-pg-ind', { type: 'button', 'aria-label': 'Plugins page ' + (page + 1) + ' of ' + pages, 'data-info': 'Page ' + (page + 1) + ' of ' + pages + ' (' + totalDevs + ' plugins) · click for next page', onclick: goPage(1) }, (page + 1) + '/' + pages),
        h('button.ins-pg-btn', { type: 'button', 'aria-label': 'Next plugins page', 'data-info': 'Next plugins page', onclick: goPage(1) }, '›')));
    } else {
      const empties = Math.max(1, cap - slice.length);
      for (let i = 0; i < empties; i++) ins.append(addSlot());
    }
  }

  function syncStripGrid() {
    const mxRow = root && root.querySelector('.mx-row');
    if (!mxRow || !mxRow.style || !mxRow.style.setProperty) return;
    if (mxRow.style.removeProperty) {
      mxRow.style.removeProperty('--sends-h');
      mxRow.style.removeProperty('--foot-h');
    }
    const sendsEls = mxRow.querySelectorAll('.s-sends');
    const footEls = mxRow.querySelectorAll('.s-foot');
    let maxSp = 0, maxFt = 0;
    sendsEls.forEach((el) => { if (el.offsetHeight > maxSp) maxSp = el.offsetHeight; });
    footEls.forEach((el) => { if (el.offsetHeight > maxFt) maxFt = el.offsetHeight; });
    if (maxSp > 0) mxRow.style.setProperty('--sends-h', maxSp + 'px');
    if (maxFt > 0) mxRow.style.setProperty('--foot-h', maxFt + 'px');
    const firstIns = mxRow.querySelector('.s-ins');
    if (firstIns && firstIns.clientHeight > 0) {
      const sc = typeof getComputedStyle === 'function' ? (parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ui-scale')) || 1) : 1;
      const avail = Math.max(0, firstIns.clientHeight - 12);
      const slotH = Math.max(22, Math.round(20 * sc) + 4);
      const slots = Math.max(2, Math.floor((avail + 4) / slotH));
      if (slots !== currentInsSlots) {
        currentInsSlots = slots;
        for (const id in refs) {
          const t = HX.track(id);
          if (t && refs[id].ins) fillInserts(refs[id].ins, t, currentInsSlots);
        }
      }
    }
  }

  HX.mountMixer = function () { root = HX.$('#viewMixer'); bindClearSolo(); render(); };
  HX.toggleTrackDelay = function (force) {
    showDelay = force === undefined ? !showDelay : !!force;
    S.ui.trackDelay = showDelay;
    const btn = HX.$('#btnTrackDelay');
    if (btn) { btn.classList.toggle('on', showDelay); btn.setAttribute('aria-pressed', String(showDelay)); }
    for (const id in refs) {
      if (refs[id].delayRow) refs[id].delayRow.hidden = !showDelay;
    }
    return showDelay;
  };

  /* ── A/B crossfader (equal-power law, -1.0 = full A, 0 = centre, +1.0 = full B) ── */
  HX.crossfaderGains = function (pos) {
    const x = Math.max(-1, Math.min(1, Number(pos) || 0));
    const t = (x + 1) / 2;
    return { a: Math.cos(t * Math.PI / 2), b: Math.sin(t * Math.PI / 2) };
  };
  HX.crossfaderTrackGain = function (track, pos) {
    if (!track || !track.crossfadeAssign) return 1;
    const x = pos != null ? pos : (S.session && S.session.crossfader != null ? S.session.crossfader : 0);
    const g = HX.crossfaderGains(x);
    if (track.crossfadeAssign === 'A') return g.a;
    if (track.crossfadeAssign === 'B') return g.b;
    return 1;
  };
  function fmtCrossfader(pos) {
    const x = Math.max(-1, Math.min(1, Number(pos) || 0));
    if (Math.abs(x) < 0.01) return 'C';
    return (x < 0 ? 'A ' : 'B ') + Math.round(Math.abs(x) * 100) + '%';
  }

  /* ── track freeze / unfreeze & bounce in place ── */
  HX.toggleFreeze = function (t) {
    if (!t || t.isMaster || t.isReturn) return;
    const next = !t.frozen;
    return HX.edit({ trackId: t.id, param: 'frozen' }, next, (next ? 'Freeze ' : 'Unfreeze ') + t.name);
  };

  HX.bounceTrackInPlace = async function (t, opts) {
    if (!t || t.isMaster || t.isReturn) return null;
    const sess = S.session;
    const sr = (sess && Number(sess.sampleRate)) || 48000;
    const bpm = (sess && Number(sess.bpm)) || 120;
    const toSec = (beats) => (typeof HX.beatsToSec === 'function' ? HX.beatsToSec(beats) : (beats * 60) / bpm);
    const clips = Array.isArray(t.clips) ? t.clips : [];
    let startBeats = 0;
    let endBeats = 0;
    if (clips.length) {
      startBeats = Math.min(...clips.map((c) => Math.max(0, Number(c && c.start) || 0)));
      endBeats = Math.max(...clips.map((c) => (Number(c && c.start) || 0) + Math.max(0.25, Number(c && c.len) || 0)));
    }
    const startSamples = Math.max(0, Math.round(toSec(startBeats) * sr));
    const fallbackSec = (sess && Number(sess.lengthSec)) || 8;
    const endSamples = Math.max(startSamples + 1, Math.round((endBeats > startBeats ? toSec(endBeats) : fallbackSec) * sr));
    const safeName = String(t.name || t.id || 'track').trim().replace(/[^\w.-]+/g, '_') || 'track';
    const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
    const baseDir = (sess && (sess.exportDir || sess.dir))
      ? String(sess.exportDir || sess.dir).replace(/\/+$/, '')
      : '~/Music/HypnoMix Exports';
    const suffix = opts && opts.flatten ? '_flat_' : '_bounce_';
    const outPath = baseDir + '/' + safeName + suffix + stamp + '.wav';
    const args = {
      track_id: String(t.id),
      path: outPath,
      start_samples: startSamples,
      end_samples: endSamples,
      bit_depth: 24,
      wait_ms: 60000,
    };

    if (HX.mcp && HX.mcp.connected && t.real) {
      if (HX.mcp.has && !HX.mcp.has('track_bounce')) {
        HX.toast && HX.toast('This engine does not support track_bounce yet', 3200);
        return null;
      }
      HX.toast && HX.toast((opts && opts.flatten ? 'Flattening ' : 'Bouncing ') + t.name + '…', 2400);
      try {
        const res = await HX.mcp.call('track_bounce', args);
        if (HX.liveEngine && typeof HX.liveEngine.refresh === 'function') {
          await HX.liveEngine.refresh().catch(() => {});
        }
        HX.toast && HX.toast((opts && opts.flatten ? 'Flattened ' : 'Bounced ') + t.name + ' → ' + outPath, 3200);
        return res;
      } catch (e) {
        HX.toast && HX.toast('Bounce failed: ' + e.message, 4000);
        throw e;
      }
    }

    HX.log && HX.log('mock', 'track_bounce ' + JSON.stringify(args));
    HX.toast && HX.toast((opts && opts.flatten ? 'Flattened ' : 'Bounced ') + t.name + ' in place (Demo)', 2400);
    return { ok: true, demo: true, track_id: String(t.id), path: outPath };
  };

  function syncTrackLatencyBadge(t, r) {
    if (!r || !r.latSlot) return;
    r.latSlot.innerHTML = '';
    const badge = (HX.lowLatency && typeof HX.lowLatency.trackBadge === 'function')
      ? HX.lowLatency.trackBadge(t)
      : null;
    if (badge) {
      r.latSlot.append(badge);
      r.latSlot.hidden = false;
    } else {
      r.latSlot.hidden = true;
    }
  }

  function setTrackMonitorMode(t, mode) {
    if (!t || t.isMaster || t.isReturn) return Promise.resolve();
    if (HX.cueMon && typeof HX.cueMon.setTrackMonitor === 'function') {
      return HX.cueMon.setTrackMonitor(t, mode).catch((err) => {
        HX.toast && HX.toast('Monitor: ' + err.message, 3000);
      });
    }
    t.monitor = mode;
    if (HX.mcp && HX.mcp.connected && (!HX.mcp.has || HX.mcp.has('track_set_monitoring'))) {
      return HX.mcp.call('track_set_monitoring', { track_id: String(t.id), mode })
        .then(() => HX.emit('param', { trackId: t.id, param: 'monitor', value: mode }))
        .catch((err) => { HX.toast && HX.toast('Monitor: ' + err.message, 3000); });
    }
    HX.log && HX.log('mock', 'track_set_monitoring ' + JSON.stringify({ track_id: String(t.id), mode }));
    HX.emit('param', { trackId: t.id, param: 'monitor', value: mode });
    return Promise.resolve({ trackId: t.id, mode });
  }

  /* ── pre/post fader send toggle (separate helper for clean merges) ── */
  function sendPosButton(t, s) {
    const post = s.postFader !== false;
    const btn = h('button.send-pos' + (post ? '' : '.pre'), {
      'aria-pressed': String(!post),
      'aria-label': 'Send to ' + s.name + ': ' + (post ? 'post-fader' : 'pre-fader'),
      'data-info': 'Pre / post fader send to ' + s.name + ' · click to toggle',
      onclick: (e) => {
        e.stopPropagation();
        const cur = t.sends.find((x) => x.index === s.index);
        const nextPost = !(cur && cur.postFader !== false);
        HX.edit({ trackId: t.id, param: 'sendPos', key: s.index }, nextPost, t.name + ' → ' + s.name + (nextPost ? ' post-fader' : ' pre-fader'));
      },
    }, post ? 'Post' : 'Pre');
    return btn;
  }

  /* ── clear all solos & unmute all ── */
  let clearSoloBound = false;
  let showIns = HX.prefs ? HX.prefs.get('mxShowIns', true) !== false : true;
  let showSends = HX.prefs ? HX.prefs.get('mxShowSends', true) !== false : true;
  let showXf = HX.prefs ? HX.prefs.get('mxShowXf', true) !== false : true;

  HX.unmuteAll = function () {
    if (!S.session) return;
    const muted = HX.allTracks().filter((t) => !t.isMaster && t.mute);
    if (!muted.length) return;
    const ops = muted.map((t) => ({ trackId: t.id, param: 'mute', before: true, after: false }));
    if (HX.commit) HX.commit('Unmute all tracks', ops);
    else muted.forEach((t) => HX.edit({ trackId: t.id, param: 'mute' }, false, 'Unmute ' + t.name));
    syncClearSolo();
  };
  function bindClearSolo() {
    const btn = HX.$('#btnClearSolo');
    if (btn && !clearSoloBound) {
      clearSoloBound = true;
      btn.addEventListener('click', () => HX.clearAllSolos());
    }
    syncClearSolo();
  }
  function syncClearSolo() {
    if (!S.session) return;
    const anySolo = HX.allTracks().some((t) => !t.isMaster && t.solo);
    const anyMute = HX.allTracks().some((t) => !t.isMaster && t.mute);
    ['#btnClearSolo', '#mxClearSolo', '#sesClearSolo'].forEach((sel) => {
      const b = HX.$(sel);
      if (!b) return;
      b.classList.toggle('on', anySolo);
      b.disabled = !anySolo;
      b.setAttribute('aria-pressed', String(anySolo));
    });
    ['#mxUnmuteAll', '#sesUnmuteAll'].forEach((sel) => {
      const b = HX.$(sel);
      if (!b) return;
      b.classList.toggle('on', anyMute);
      b.disabled = !anyMute;
      b.setAttribute('aria-pressed', String(anyMute));
    });
  }
  HX.syncMuteSoloButtons = syncClearSolo;

  function render() {
    if (!root) return;
    const prevMx = root.querySelector('.mx');
    const sx = prevMx ? prevMx.scrollLeft : root.scrollLeft;
    const sy = prevMx ? prevMx.scrollTop : null;
    const hadFilterFocus = document.activeElement && document.activeElement.id === 'mixTrackFilter';
    const selStart = hadFilterFocus ? document.activeElement.selectionStart : null;
    for (const id in refs) HX.unwatchVisible(refs[id].el);
    root.innerHTML = ''; refs = {};
    const filterInp = h('input.arr-filter#mixTrackFilter', {
      type: 'search',
      placeholder: 'Filter mixer tracks…',
      value: S.ui.trackFilter || '',
      'aria-label': 'Filter mixer tracks by name',
      'data-info': 'Filter visible mixer strips · Escape clears',
      oninput: (e) => HX.setTrackFilter && HX.setTrackFilter(e.target.value),
      onkeydown: (e) => {
        e.stopPropagation();
        if (e.key === 'Escape') { e.preventDefault(); e.target.value = ''; HX.setTrackFilter && HX.setTrackFilter(''); e.target.blur(); }
      },
    });
    const savedW = HX.prefs ? HX.prefs.get('mixStripW', null) : null;
    let fixedStripW = !!(savedW && savedW >= 80 && savedW <= 320);
    const defaultStripW = Math.round(Math.max(108, Math.min(168, 124 * (HX.getUiScaleValue ? HX.getUiScaleValue() : 1))));
    const curStripW = fixedStripW ? Math.round(savedW) : defaultStripW;
    root.classList.toggle('fixed-w', fixedStripW);
    if (fixedStripW && root.style && root.style.setProperty) root.style.setProperty('--mx-strip-w', curStripW + 'px');
    else if (root.style && root.style.removeProperty) root.style.removeProperty('--mx-strip-w');
    const widthVal = h('span.hx-width-val', null, curStripW + 'px');
    const resetMixWidth = () => {
      fixedStripW = false;
      root.classList.remove('fixed-w');
      if (root.style && root.style.removeProperty) root.style.removeProperty('--mx-strip-w');
      if (HX.prefs) HX.prefs.set('mixStripW', null);
      raf(syncFitWidth);
    };
    const widthSlider = h('input.hx-width-slider#mixWidthSlider', {
      type: 'range', min: '80', max: '320', step: '2', value: String(curStripW),
      'aria-label': 'Mixer track width',
      title: 'Drag to narrow or widen mixer tracks (80px–320px) · double-click or click Fit to fill window',
      'data-info': 'Narrow or widen mixer channel strips (80px–320px) · double-click or click Fit to fill window',
      oninput: (e) => {
        const w = Math.max(80, Math.min(320, parseInt(e.target.value, 10) || defaultStripW));
        fixedStripW = true;
        root.classList.add('fixed-w');
        if (root.style && root.style.setProperty) root.style.setProperty('--mx-strip-w', w + 'px');
        widthVal.textContent = w + 'px';
        if (HX.prefs) HX.prefs.set('mixStripW', w);
      },
      ondblclick: resetMixWidth,
    });
    const widthFitBtn = h('button.hx-width-fit#mixWidthFitBtn', {
      type: 'button',
      'aria-label': 'Fit all mixer channels to window width',
      'data-info': 'Fit all mixer channels evenly across the viewer width',
      onclick: (e) => { e.preventDefault(); e.stopPropagation(); resetMixWidth(); },
    }, 'Fit');
    const syncFitWidth = () => {
      if (fixedStripW) return;
      const first = root && root.querySelector('.strip:not(.master)');
      const w = first ? Math.round(first.getBoundingClientRect().width) : 0;
      if (w >= 60) {
        const clamped = Math.max(80, Math.min(320, w));
        widthSlider.value = String(clamped);
        widthVal.textContent = w + 'px';
      }
    };
    const widthCtl = h('div.hx-width-ctl', { role: 'group', 'aria-label': 'Mixer track width' }, h('span.hx-width-lbl', null, 'Track Width'), widthSlider, widthVal, widthFitBtn);
    root.classList.toggle('mx-hide-ins', !showIns);
    root.classList.toggle('mx-hide-sends', !showSends);
    root.classList.toggle('mx-hide-xf', !showXf);
    const secBtn = (label, active, info, onClick) => h('button.btn.ghost.mx-bar-btn.mx-sec-btn' + (active ? '.on' : ''), {
      type: 'button', 'aria-pressed': String(!!active), 'data-info': info, title: info, onclick: onClick,
    }, label);
    const insTog = secBtn('Inserts', showIns, 'Show/hide plugin insert slots on mixer strips', () => {
      showIns = !showIns;
      root.classList.toggle('mx-hide-ins', !showIns);
      insTog.classList.toggle('on', showIns); insTog.setAttribute('aria-pressed', String(showIns));
      HX.prefs && HX.prefs.set('mxShowIns', showIns);
      raf(syncStripGrid);
    });
    const sendsTog = secBtn('Sends', showSends, 'Show/hide Sends & Pan section on mixer strips', () => {
      showSends = !showSends;
      root.classList.toggle('mx-hide-sends', !showSends);
      sendsTog.classList.toggle('on', showSends); sendsTog.setAttribute('aria-pressed', String(showSends));
      HX.prefs && HX.prefs.set('mxShowSends', showSends);
      raf(syncStripGrid);
    });
    const ioTog = HX.ioRouting ? HX.ioRouting.renderToggleButton() : null;
    const dBtn = h('button.btn.ghost.mx-bar-btn.mx-sec-btn.mx-delay-tog' + (showDelay ? '.on' : ''), {
      id: 'btnTrackDelay',
      type: 'button',
      'aria-label': 'Track delay',
      'aria-pressed': String(showDelay),
      title: 'Show/hide per-track delay offset (-500 to +500 ms)',
      'data-info': 'Track delay (D) · show/hide per-track -500 to +500 ms delay offset',
      onclick: () => HX.toggleTrackDelay(),
    }, 'Delay');
    const xfTog = secBtn('X-Fade', showXf, 'Show/hide A/B crossfader assignments & master crossfader', () => {
      showXf = !showXf;
      root.classList.toggle('mx-hide-xf', !showXf);
      xfTog.classList.toggle('on', showXf); xfTog.setAttribute('aria-pressed', String(showXf));
      HX.prefs && HX.prefs.set('mxShowXf', showXf);
      raf(syncStripGrid);
    });
    const secGrp = h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Mixer sections' }, insTog, sendsTog, ioTog, dBtn, xfTog);

    const clearSoloBtn = h('button.btn.ghost.mx-bar-btn.mx-solo-clr#mxClearSolo', {
      type: 'button', title: 'Clear all soloed tracks', 'data-info': 'Clear Solo on all channels',
      onclick: () => HX.clearAllSolos && HX.clearAllSolos(),
    }, 'Clear Solo');
    const unmuteAllBtn = h('button.btn.ghost.mx-bar-btn.mx-mute-clr#mxUnmuteAll', {
      type: 'button', title: 'Unmute all muted tracks', 'data-info': 'Unmute all muted channels',
      onclick: () => HX.unmuteAll && HX.unmuteAll(),
    }, 'Unmute All');
    const safetyGrp = h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Mute and solo reset' }, clearSoloBtn, unmuteAllBtn);

    const addTrkBtn = h('button.btn.ghost.mx-bar-btn', {
      type: 'button', title: 'Insert a new audio track', 'data-info': 'Add a new Audio track to the session',
      onclick: () => HX.addTrack && HX.addTrack('audio'),
    }, '+ Track');
    const addRetBtn = h('button.btn.ghost.mx-bar-btn', {
      type: 'button', title: 'Insert a new Return / Bus channel', 'data-info': 'Add a new Return / Bus channel',
      onclick: () => HX.addTrack && HX.addTrack('bus'),
    }, '+ Return');
    const addGrp = h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Add channels' }, addTrkBtn, addRetBtn);

    const streamAddEl = (HX.streamOut && HX.streamOut.available() && !HX.streamOut.findBus()) ? HX.streamOut.renderAddButton() : null;
    const resetPkBtn = h('button.btn.ghost.mx-bar-btn', {
      type: 'button',
      'data-info': 'Reset peak holds on all mixer strips and Master',
      onclick: () => HX.resetPeaks && HX.resetPeaks(),
    }, 'Reset peaks');
    const mxBar = h('div.mx-bar', null,
      filterInp, widthCtl, secGrp, safetyGrp,
      h('div.hx-bar-spacer', { 'aria-hidden': 'true' }),
      addGrp, streamAddEl, resetPkBtn);
    const mxRow = h('div.mx-row');
    const mx = h('div.mx', null, mxRow);
    mx.addEventListener('wheel', (e) => {
      if (!e.shiftKey || e.ctrlKey || e.metaKey || e.altKey) return;
      const raw = (Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX) * (e.deltaMode === 1 ? 16 : 1);
      if (Math.abs(raw) < 0.01) return;
      e.preventDefault();
      const cur = parseInt(widthSlider.value, 10) || curStripW;
      const step = HX.clamp(Math.round(-raw * 0.22), -24, 24) || (raw < 0 ? 4 : -4);
      const w = Math.max(80, Math.min(320, cur + step));
      fixedStripW = true;
      root.classList.add('fixed-w');
      if (root.style && root.style.setProperty) root.style.setProperty('--mx-strip-w', w + 'px');
      widthSlider.value = String(w);
      widthVal.textContent = w + 'px';
      if (HX.prefs) HX.prefs.set('mixStripW', w);
    }, { passive: false });
    S.session.tracks.forEach((t, i) => {
      if (HX.groups && HX.groups.hidden(t)) return;
      if (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)) return;
      const el = strip(t, i + 1, null, 'tracks');
      if (HX.groups) HX.groups.decorateStrip(t, el);
      mxRow.append(el);
    });
    mxRow.append(h('div.mx-gap'));
    S.session.returns.forEach((t, i) => {
      if (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)) return;
      mxRow.append(strip(t, String.fromCharCode(65 + i), 'return', 'returns'));
    });
    mxRow.append(h('div.mx-gap'));
    mxRow.append(strip(S.session.master, 'M', 'master'));
    root.append(mxBar, mx);
    if (HX.bindToolbarOverflow) HX.bindToolbarOverflow(mxBar, { keepFirst: 2, label: 'More' });
    syncClearSolo();
    if (mxRO) { mxRO.disconnect(); mxRO = null; }
    if (typeof ResizeObserver !== 'undefined') {
      mxRO = new ResizeObserver(() => { syncStripGrid(); syncFitWidth(); });
      mxRO.observe(mx);
    }
    root._syncFitWidth = syncFitWidth;
    syncStripGrid();
    raf(syncFitWidth);
    mx.scrollLeft = sx;
    if (sy != null && hasAutoScrolled) {
      mx.scrollTop = sy;
    } else if (S.ui.view === 'mixer') {
      raf(() => { syncStripGrid(); scrollToFaders(); hasAutoScrolled = true; });
    }
    if (hadFilterFocus && filterInp.focus) {
      filterInp.focus();
      if (selStart != null && filterInp.setSelectionRange) {
        try { filterInp.setSelectionRange(selStart, selStart); } catch (e) {}
      }
    }
  }

  function knob(cls, info) {
    const k = h('div.knob.sm' + (cls || ''), { 'data-info': info });
    k._set = (v) => k.style.setProperty('--v', v);
    return k;
  }

  /* ── colour ── */
  let pop = null, popAnchor = null;
  function closePop() { if (pop) { pop.remove(); pop = null; } }
  document.addEventListener('pointerdown', (e) => { if (pop && !pop.contains(e.target)) closePop(); });
  /* Escape closes only the popover (app.js, loaded later, would also cancel the newest pending Assistant card);
     Tab and Shift+Tab wrap inside the popover so focus cannot wander behind it */
  document.addEventListener('keydown', (e) => {
    if (!pop || (HX.modalOpen() && document.querySelector('.hx-confirm, .connect-pop, #helpOverlay:not([hidden])')) || (HX.noEngineScreen && HX.noEngineScreen())) return;   // a dialog over it keeps its own keys
    if (e.key === 'Escape') {
      e.preventDefault(); e.stopImmediatePropagation();
      const a = popAnchor; closePop();
      if (a && a.isConnected) a.focus();
      return;
    }
    if (e.key === 'Tab') {
      e.preventDefault(); e.stopImmediatePropagation();
      const btns = [...pop.querySelectorAll('button')].filter((b) => !b.disabled);
      if (!btns.length) return;
      const i = btns.indexOf(document.activeElement);
      btns[i < 0 ? (e.shiftKey ? btns.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + btns.length) % btns.length].focus();
    }
  });
  HX.on('view', (v) => {
    closePop();
    if (v === 'mixer') {
      raf(() => { syncStripGrid(); scrollToFaders(); if (root && root._syncFitWidth) root._syncFitWidth(); hasAutoScrolled = true; });
    }
  });
  HX.on('theme', () => { if (S.ui.view === 'mixer') raf(syncStripGrid); });
  HX.assignTrackColorToClips = function (t) {
    if (!t || !Array.isArray(t.clips)) return Promise.resolve(0);
    const ops = t.clips
      .filter((c) => c.color !== t.color)
      .map((c) => ({ trackId: t.id, param: 'clipColor', key: c.id, before: c.color || null, after: t.color }));
    if (!ops.length) {
      if (HX.toast) HX.toast('All clips on ' + t.name + ' already match track colour');
      return Promise.resolve(0);
    }
    const p = HX.commit('Assign ' + t.name + ' colour to clips', ops);
    if (HX.arrange) HX.arrange.dirty = true;
    HX.emit('session-light');
    return Promise.resolve(p).then(() => ops.length);
  };
  function colourPicker(t, anchor) {
    closePop();
    const r = anchor.getBoundingClientRect();
    pop = h('div.hx-swatches', { style: { left: Math.min(r.left, innerWidth - 176) + 'px', top: r.bottom + 4 + 'px' } });
    HX.liveEngine.PALETTE.forEach((c) => pop.append(h('button', {
      style: { background: c }, 'data-info': c, 'aria-label': 'Colour ' + c, class: c === t.color ? 'on' : null,
      onclick: () => { closePop(); HX.edit({ trackId: t.id, param: 'color' }, c, t.name + ' colour'); },
    })));
    if (!t.isMaster && !t.isReturn) {
      pop.append(h('button.swatch-action', {
        type: 'button',
        'data-info': 'Apply ' + t.name + '\'s colour to every clip on this track in one undo step',
        onclick: () => { closePop(); HX.assignTrackColorToClips(t); },
      }, 'Assign Track Color to Clips'));
    }
    document.body.append(pop);
    const first = pop.querySelector('button.on') || pop.querySelector('button');
    if (first) first.focus();
    popAnchor = anchor;
  }

  /* ── order: drag a strip's name sideways ── */
  function bindReorder(handle, el, t, group) {
    if (!group) return;
    handle.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || e.target.closest('button,.chip')) return;
      e.preventDefault();
      const x0 = e.clientX;
      let on = false, mark = null, target = -1;
      const peers = () => HX.$$('.strip[data-group="' + group + '"]', root);
      const move = (ev) => {
        if (!on && Math.abs(ev.clientX - x0) < 6) return;
        if (!on) { on = true; el.classList.add('dragging'); mark = h('div.mx-drop'); root.append(mark); }
        const ps = peers();
        target = ps.length;
        for (let i = 0; i < ps.length; i++) { const b = ps[i].getBoundingClientRect(); if (ev.clientX < b.left + b.width / 2) { target = i; break; } }
        const ref = ps[target] ? ps[target].getBoundingClientRect() : ps[ps.length - 1].getBoundingClientRect();
        const rr = root.getBoundingClientRect();
        mark.style.left = ((ps[target] ? ref.left : ref.right) - rr.left + root.scrollLeft - 1) + 'px';
      };
      const up = () => {
        removeEventListener('pointermove', move); removeEventListener('pointerup', up); removeEventListener('pointercancel', up);
        if (!on) return;
        el.classList.remove('dragging'); mark && mark.remove();
        const arr = S.session[group];
        const from = arr.indexOf(t);
        let to = target > from ? target - 1 : target;
        if (to === from || to < 0) return;
        const ids = arr.map((x) => x.id); ids.splice(from, 1); ids.splice(to, 0, t.id);
        const all = group === 'tracks' ? [...ids, ...S.session.returns.map((x) => x.id)] : [...S.session.tracks.map((x) => x.id), ...ids];
        HX.edit({ trackId: '*', param: 'order' }, all, 'Move ' + t.name);
      };
      addEventListener('pointermove', move); addEventListener('pointerup', up); addEventListener('pointercancel', up);
    });
  }

  function strip(t, num, cls, group) {
    const r = {};
    const el = h('div.strip' + (cls ? '.' + cls : ''), { style: { '--c': t.color }, 'data-group': group || null, role: 'group', 'aria-label': t.name, onpointerdown: (e) => HX.selectPress(e, t.id) });
    r.el = el;
    r.chip = h('button.chip', { 'data-info': 'Track colour · click to choose', 'aria-label': 'Colour of ' + t.name, onclick: (e) => { e.stopPropagation(); colourPicker(t, r.chip); } });
    r.freezeBadge = !t.isMaster && !t.isReturn ? h('span.freeze-badge', { title: 'Frozen track', 'aria-label': 'Frozen', hidden: !t.frozen }, '❄') : null;
    const name = h('div.s-name', { 'data-info': t.name + (group ? ' · drag sideways to move' : '') },
      t.isMaster ? null : r.chip, h('span', { title: t.name }, t.name),
      r.freezeBadge,
      t.isMaster ? null : h('button.s-del', { 'data-info': 'Delete ' + t.name + ' (asks first)', 'aria-label': 'Delete ' + t.name, onclick: (e) => { e.stopPropagation(); HX.deleteTrack(t); } }, '×'));
    el.append(name);
    el.addEventListener('contextmenu', (e) => {
      if (e.target && e.target.closest && e.target.closest('input, select')) return;
      e.preventDefault();
      if (!HX.openContextMenu) return;
      HX.select(t.id);
      const curMon = String(t.monitor || 'auto').toLowerCase();
      HX.openContextMenu(e.clientX, e.clientY, [
        { header: t.name },
        !t.isMaster && { label: 'Rename Track', kbd: '⌘R', run: () => { const next = typeof prompt === 'function' ? prompt('Rename track:', t.name) : null; if (next && next.trim()) HX.edit({ trackId: t.id, param: 'name' }, next.trim(), 'Rename ' + t.name); } },
        { label: 'Add Plug-in / Device…', run: () => { const app = HX.$('#app'); if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom(); if (HX.openDevicePicker) HX.openDevicePicker(t, name); } },
        { sep: true },
        { label: 'Reset Volume to 0.0 dB', run: () => HX.edit({ trackId: t.id, param: 'fader' }, 0, t.name + ' volume 0.0 dB') },
        !t.isMaster && { label: 'Reset Pan to Center', run: () => HX.edit({ trackId: t.id, param: 'pan' }, 0, t.name + ' pan C') },
        !t.isMaster && { label: t.mute ? 'Unmute' : 'Mute', kbd: 'M', checked: !!t.mute, run: () => HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name) },
        !t.isMaster && { label: t.solo ? 'Unsolo' : 'Solo', kbd: 'S', checked: !!t.solo, run: () => HX.soloTrack && HX.soloTrack(t, false) },
        !t.isMaster && !t.isReturn && { sep: true },
        !t.isMaster && !t.isReturn && { label: t.frozen ? 'Unfreeze Track' : 'Freeze Track', checked: !!t.frozen, run: () => HX.toggleFreeze(t) },
        !t.isMaster && !t.isReturn && t.frozen && { label: 'Flatten Frozen Track', run: () => HX.bounceTrackInPlace(t, { flatten: true }) },
        !t.isMaster && !t.isReturn && { label: 'Bounce Track in Place', run: () => HX.bounceTrackInPlace(t) },
        !t.isMaster && !t.isReturn && { sep: true },
        !t.isMaster && !t.isReturn && { header: 'Input Monitoring' },
        !t.isMaster && !t.isReturn && { label: 'Input Monitoring: In', checked: curMon === 'input' || curMon === 'in', run: () => setTrackMonitorMode(t, 'input') },
        !t.isMaster && !t.isReturn && { label: 'Input Monitoring: Auto', checked: curMon === 'auto', run: () => setTrackMonitorMode(t, 'auto') },
        !t.isMaster && !t.isReturn && { label: 'Input Monitoring: Off', checked: curMon === 'disk' || curMon === 'off', run: () => setTrackMonitorMode(t, 'disk') },
        { sep: true },
        { label: 'Insert Audio Track', kbd: '⌘T', run: () => HX.addTrack && HX.addTrack('audio') },
        { label: 'Insert MIDI Track', kbd: '⇧⌘T', run: () => HX.addTrack && HX.addTrack('midi') },
        { label: 'Insert Return / Bus', kbd: '⌥⌘T', run: () => HX.addTrack && HX.addTrack('bus') },
        !t.isMaster && { sep: true },
        !t.isMaster && { swatches: HX.STUDIO_COLORS, active: t.color, onPick: (col) => HX.edit({ trackId: t.id, param: 'color' }, col, t.name + ' color') },
        !t.isMaster && !t.isReturn && { label: 'Assign Track Color to Clips', run: () => HX.assignTrackColorToClips(t) },
        !t.isMaster && { sep: true },
        !t.isMaster && { label: 'Delete Track', danger: true, run: () => HX.deleteTrack && HX.deleteTrack(t) },
      ], t.name + ' channel options');
    });
    bindReorder(name, el, t, group);
    // inserts: flexes to fill available space above Sends/Pan with dynamic paging
    const ins = h('div.s-sec.s-ins');
    r.ins = ins;
    fillInserts(ins, t, currentInsSlots);
    el.append(ins);
    // sends + pan (fixed-position block pinned right above the fader across all strips)
    const sp = h('div.s-sec.s-sends');
    r.sends = [];
    if (t.sends.length) {
      t.sends.forEach((s, si) => {
        const k = knob('', 'Send to ' + s.name + ' · drag, double-click = off');
        const v = h('span.mono.sv');
        const pos = sendPosButton(t, s);
        HX.bindDrag(k, () => ({ trackId: t.id, param: 'send', key: s.index }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.005, reset: -193, label: (o, val) => t.name + ' → ' + s.name + ' ' + HX.fmtDb(val) + ' dB' });
        sp.append(h('div.sendrow', null, h('span.label', { title: s.name }, String.fromCharCode(65 + si) + ' · ' + s.name), k), h('div.sendrow', null, pos, v));
        r.sends.push({ k, v, pos, index: s.index });
      });
    } else { const none = t.isMaster ? 'Stereo out' : t.isReturn ? 'Post fader' : 'No sends'; sp.append(h('div.sendrow', { style: { height: '20px' } }, h('span.label', { title: none }, t.isMaster ? 'Out 1/2' : '—'))); }
    if (!t.isMaster) {
      r.pan = knob('.bi', 'Pan · drag, double-click = centre');
      r.panV = h('span.mono.sv');
      HX.bindDrag(r.pan, () => ({ trackId: t.id, param: 'pan' }), { min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0, label: (o, v) => t.name + ' pan ' + HX.fmtPan(v) });
      sp.append(h('div.sendrow', null, h('span.label', null, 'Pan'), r.pan), h('div.sendrow', null, h('span'), r.panV));
    }
    el.append(sp);
    // I-O routing section (Ableton Live 12 style, shown when I-O toggle is active)
    if (HX.ioRouting && !t.isMaster) {
      const ioSec = HX.ioRouting.renderSection(t);
      if (ioSec) el.append(ioSec);
    } else if (t.isMaster && HX.cueMon && typeof HX.cueMon.renderMasterSection === 'function') {
      r.cueSec = HX.cueMon.renderMasterSection(t);
      if (r.cueSec) el.append(r.cueSec);
    }
    // fader + meter
    const scale = h('div.scale');
    [6, 0, -6, -12, -24, -48].forEach((d) => scale.append(h('span', { style: { top: (100 - HX.dbToPos(d) * 100).toFixed(2) + '%' } }, d > 0 ? '+' + d : String(d))));
    r.cap = h('div.cap');
    r.ghost = h('div.ghost');
    r.fader = h('div.fader', { 'data-info': t.name + ' volume · drag, shift = fine, double-click = 0 dB' }, h('div.track'), r.ghost, r.cap);
    r.meter = h('canvas.meter');
    const fw = h('div.fader-wrap', null, scale, r.fader, h('div', { style: { position: 'relative' } }, r.meter));
    el.append(fw);
    HX.bindDrag(r.fader, () => ({ trackId: t.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, get sens() { return 1 / Math.max(60, r.fader.clientHeight - 8); }, reset: 0, label: (o, v) => t.name + ' volume ' + HX.fmtDb(v) + ' dB' });
    // foot
    r.peak = h('div.peak', { 'data-info': 'Peak hold · click to reset', onclick: () => { t.meter.pk = -100; t.meter.clip = false; } }, '-∞');
    r.vol = h('span.val', { 'data-info': 'Volume (dB)' });
    HX.bindDrag(r.vol, () => ({ trackId: t.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: 0, label: (o, v) => t.name + ' volume ' + HX.fmtDb(v) + ' dB' });
    const row = h('div.row');
    let xfRow = null;
    if (!t.isMaster) {
      r.m = h('button.tog.m', { onclick: () => HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name), 'data-info': 'Mute', 'aria-label': 'Mute ' + t.name }, 'M');
      r.s = h('button.tog.s', { onclick: (e) => HX.soloTrack(t, !!e.altKey), 'data-info': 'Solo · Alt-click for exclusive solo', 'aria-label': 'Solo ' + t.name }, 'S');
      row.append(r.m, r.s);
      if (!t.isReturn) {
        r.r = h('button.tog.r', { onclick: () => HX.edit({ trackId: t.id, param: 'arm' }, !t.arm, (t.arm ? 'Disarm ' : 'Arm ') + t.name), 'data-info': 'Record arm', 'aria-label': 'Record arm ' + t.name }, '●');
        r.frz = h('button.tog.frz', { onclick: () => HX.toggleFreeze(t), 'data-info': 'Freeze / unfreeze track', 'aria-label': (t.frozen ? 'Unfreeze ' : 'Freeze ') + t.name, 'aria-pressed': String(!!t.frozen) }, '❄');
        row.append(r.r, r.frz);
      }
      r.xfA = h('button.tog.xf-a', {
        onclick: () => { const next = t.crossfadeAssign === 'A' ? null : 'A'; HX.edit({ trackId: t.id, param: 'crossfadeAssign' }, next, t.name + (next ? ' → Crossfader A' : ' unassigned from crossfader')); },
        'data-info': 'Assign ' + t.name + ' to crossfader A', 'aria-label': 'Crossfader A for ' + t.name, 'aria-pressed': String(t.crossfadeAssign === 'A'),
      }, 'A');
      r.xfB = h('button.tog.xf-b', {
        onclick: () => { const next = t.crossfadeAssign === 'B' ? null : 'B'; HX.edit({ trackId: t.id, param: 'crossfadeAssign' }, next, t.name + (next ? ' → Crossfader B' : ' unassigned from crossfader')); },
        'data-info': 'Assign ' + t.name + ' to crossfader B', 'aria-label': 'Crossfader B for ' + t.name, 'aria-pressed': String(t.crossfadeAssign === 'B'),
      }, 'B');
      xfRow = h('div.row.xf-assign', null, r.xfA, r.xfB);
    } else {
      const curXf = S.session && S.session.crossfader != null ? S.session.crossfader : 0;
      r.xfSlider = h('input.xf-slider', {
        type: 'range', min: '-1', max: '1', step: '0.01', value: String(curXf),
        'aria-label': 'Master A/B crossfader', 'data-info': 'Master A/B crossfader · double-click to centre',
        oninput: (e) => {
          const v = Math.max(-1, Math.min(1, parseFloat(e.target.value) || 0));
          HX.edit({ trackId: 'master', param: 'crossfader' }, v, 'Crossfader ' + fmtCrossfader(v));
        },
        ondblclick: () => HX.edit({ trackId: 'master', param: 'crossfader' }, 0, 'Crossfader C'),
      });
      r.xfVal = h('span.mono.xf-val', null, fmtCrossfader(curXf));
      xfRow = h('div.xf-master', null,
        h('div.xf-bar', null, h('span.xf-lbl', null, 'A'), r.xfSlider, h('span.xf-lbl', null, 'B')),
        r.xfVal);
    }
    if (!t.isMaster) {
      const delayInp = h('input.delay-inp', {
        type: 'number', min: '-500', max: '500', step: '1',
        value: String(t.delayMs || 0),
        'aria-label': 'Track delay (ms) for ' + t.name,
        'data-info': 'Track delay offset (-500 to +500 ms)',
        onclick: (e) => e.stopPropagation(),
        onpointerdown: (e) => e.stopPropagation(),
        onchange: () => {
          const raw = parseFloat(delayInp.value);
          const v = isFinite(raw) ? Math.max(-500, Math.min(500, Math.round(raw * 10) / 10)) : 0;
          delayInp.value = String(v);
          HX.edit({ trackId: t.id, param: 'trackDelay' }, v, t.name + ' delay ' + (v > 0 ? '+' : '') + v + ' ms');
        },
      });
      r.delayInp = delayInp;
      r.delayRow = h('div.s-delay', null, delayInp, h('span.unit', null, 'ms'));
      r.delayRow.hidden = !showDelay;
    }
    if (!t.isMaster && !t.isReturn && HX.cueMon && typeof HX.cueMon.renderMonitorPills === 'function') {
      r.monPills = HX.cueMon.renderMonitorPills(t);
      if (r.monPills && r.monPills.style) {
        r.monPills.style.width = '100%';
        r.monPills.style.maxWidth = '100%';
      }
    }
    if (!t.isReturn) {
      r.latSlot = h('div.s-lat', { hidden: true, style: { display: 'flex', justifyContent: 'center', minWidth: '0' } });
    }
    el.append(h('div.s-foot', null, r.peak, r.vol, r.latSlot || null, row, r.monPills || null, xfRow, r.delayRow || null, h('div.num-id', null, String(num))));
    if (HX.streamOut && HX.streamOut.isStreamBus(t)) HX.streamOut.mountStrip(t, el, r);
    HX.watchVisible(el);
    refs[t.id] = r; sync(t);
    return el;
  }

  function sync(t) {
    const r = refs[t.id]; if (!r) return;
    r.el.classList.toggle('sel', HX.isTrackSelected(t.id));
    r.el.style.setProperty('--c', t.color);
    const p = HX.dbToPos(t.faderDb);
    const capTop = (q) => 'calc(4px + ' + ((1 - q) * 100).toFixed(3) + '% - ' + ((1 - q) * 8).toFixed(2) + 'px)';
    r.cap.style.top = capTop(p);
    const g = HX.preview && HX.preview.target(t.id, 'fader');
    r.ghost.classList.toggle('on', g != null);
    if (g != null) r.ghost.style.top = capTop(HX.dbToPos(g));
    r.vol.textContent = HX.fmtDb(t.faderDb);
    HX.markHeld(r.fader, { trackId: t.id, param: 'fader' }); HX.markHeld(r.vol, { trackId: t.id, param: 'fader' });
    HX.markHeld(r.pan, { trackId: t.id, param: 'pan' });
    r.fader.classList.toggle('ai', !!(HX.preview && HX.preview.touches(t.id, 'vol')));
    r.vol.classList.toggle('ai', !!(HX.preview && HX.preview.touches(t.id, 'vol')));
    r.sends.forEach((x) => {
      const s = t.sends.find((s) => s.index === x.index); if (!s) return;
      HX.markHeld(x.k, { trackId: t.id, param: 'send', key: s.index });
      x.k._set(HX.dbToPos(s.db)); x.v.textContent = HX.fmtDb(s.db) + ' dB';
      x.k.style.setProperty('--c', HX.preview && HX.preview.touches(t.id, 'send') ? 'var(--ai)' : 'var(--acc)');
      if (x.pos) {
        const post = s.postFader !== false;
        x.pos.textContent = post ? 'Post' : 'Pre';
        x.pos.classList.toggle('pre', !post);
        x.pos.setAttribute('aria-pressed', String(!post));
        x.pos.setAttribute('aria-label', 'Send to ' + s.name + ': ' + (post ? 'post-fader' : 'pre-fader'));
      }
    });
    if (r.pan) { r.pan._set((t.pan + 1) / 2); r.panV.textContent = HX.fmtPan(t.pan); }
    r.m && (r.m.classList.toggle('on', t.mute), r.m.setAttribute('aria-pressed', String(!!t.mute)));
    if (r.s) {
      const isCueMode = !!(HX.cueMon && typeof HX.cueMon.getState === 'function' && HX.cueMon.getState().soloMode === 'cue');
      r.s.classList.toggle('on', !!t.solo);
      r.s.classList.toggle('cue-mode', isCueMode);
      r.s.setAttribute('aria-pressed', String(!!t.solo));
      r.s.textContent = isCueMode ? '🎧' : 'S';
      const soloTip = isCueMode
        ? 'Headphone Cue / PFL preview · click to audition in headphones · Alt-click for exclusive cue'
        : 'Solo · Alt-click for exclusive solo';
      r.s.setAttribute('data-info', soloTip);
      r.s.setAttribute('title', soloTip);
      r.s.setAttribute('aria-label', (isCueMode ? 'Headphone Cue ' : 'Solo ') + t.name);
    }
    r.r && (r.r.classList.toggle('on', t.arm), r.r.setAttribute('aria-pressed', String(!!t.arm)));
    if (r.monPills && typeof r.monPills._sync === 'function') r.monPills._sync(t);
    if (r.cueSec && typeof r.cueSec._sync === 'function') r.cueSec._sync();
    syncTrackLatencyBadge(t, r);
    r.el.classList.toggle('frozen', !!t.frozen);
    if (r.frz) {
      r.frz.classList.toggle('on', !!t.frozen);
      r.frz.setAttribute('aria-pressed', String(!!t.frozen));
      r.frz.setAttribute('aria-label', (t.frozen ? 'Unfreeze ' : 'Freeze ') + t.name);
    }
    if (r.freezeBadge) r.freezeBadge.hidden = !t.frozen;
    if (r.xfA) { r.xfA.classList.toggle('on', t.crossfadeAssign === 'A'); r.xfA.setAttribute('aria-pressed', String(t.crossfadeAssign === 'A')); }
    if (r.xfB) { r.xfB.classList.toggle('on', t.crossfadeAssign === 'B'); r.xfB.setAttribute('aria-pressed', String(t.crossfadeAssign === 'B')); }
    if (r.xfSlider) {
      const xf = S.session && S.session.crossfader != null ? S.session.crossfader : 0;
      r.xfSlider.value = String(xf);
      if (r.xfVal) r.xfVal.textContent = fmtCrossfader(xf);
    }
    if (r.delayInp) r.delayInp.value = String(t.delayMs || 0);
    if (r.delayRow) r.delayRow.hidden = !showDelay;
  }

  HX.on('param', (op) => {
    if (op.param === 'solo' || op.param === 'mute') syncClearSolo();
    if (op.param === 'devOn') return render();
    if (op.param === 'crossfader') { S.session && S.session.master && sync(S.session.master); return; }
    const t = HX.track(op.trackId); t && sync(t);
  });
  HX.on('select', () => HX.allTracks().forEach(sync));
  HX.on('preview', () => HX.allTracks().forEach(sync));
  HX.on('session', () => { syncClearSolo(); root && render(); });
  HX.on('session-light', syncClearSolo);
  HX.on('stream-out', () => { for (const id in refs) { const t = HX.track(id); if (t && refs[id].streamUpdate) refs[id].streamUpdate(t); } });
  HX.on('io-routing-vis', () => { root && render(); });
  HX.on('io-routing', () => { root && render(); });
  HX.on('cue-monitor', () => {
    if (!S.session) return;
    HX.allTracks().forEach(sync);
  });
  HX.on('low-latency', () => {
    if (!S.session) return;
    for (const id in refs) {
      const t = HX.track(id);
      if (t && refs[id].ins) fillInserts(refs[id].ins, t, currentInsSlots);
    }
    HX.allTracks().forEach(sync);
    raf(syncStripGrid);
  });

  /* a WeakMap: a strip that is re-built (every structural change) takes its canvas context with it */
  const ctxs = new WeakMap();
  HX.onFrame((beat, dt, now) => {
    if (S.ui.view !== 'mixer' || !root) return;
    for (const id in refs) {
      const r = refs[id], t = HX.track(id); if (!t) continue;
      if (!HX.isVisible(r.el)) continue;               // a strip scrolled out of view costs nothing
      const cv = r.meter, w = cv.clientWidth, hh = cv.clientHeight;
      let c = ctxs.get(cv);
      if (!c || cv._w !== w || cv._h !== hh) { c = HX.fitCanvas(cv, w, hh); ctxs.set(cv, c); cv._w = w; cv._h = hh; cv._ep = -1; }
      HX.drawMeterIfChanged(cv, c, w, hh, t.meter);
      const pk = t.meter.pk;
      const txt = pk < -70 ? '-∞' : (pk > 0 ? '+' : '') + pk.toFixed(1);
      if (r.peak.textContent !== txt) r.peak.textContent = txt;
      r.peak.classList.toggle('clip', pk > -0.1 || !!t.meter.clip);
      if (r.streamUpdate) r.streamUpdate(t);
    }
  });
})();
