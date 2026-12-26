/* Hypnomix · Mixer. Faders use Ardour's fader law (+6 dB top); meters are IEC-style, three hard colour zones,
   peak (light) over RMS (solid) when the engine computes RMS, with peak hold.
   Strips: colour (click the chip), order (drag the name sideways), delete (×, asks first), every send. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  function getEmulator() {
    return (HX.emulator && typeof HX.emulator.get === 'function')
      ? HX.emulator.get()
      : ((typeof document !== 'undefined' && document.documentElement && document.documentElement.dataset && document.documentElement.dataset.emulator) || 'default');
  }
  /* Track names that do not fit are shortened in the MIDDLE, so the end that tells similar tracks apart stays:
     "1-Fly Situation Kit (Stem)" -> "1-Fly…(Stem)", "Harmony 4 CLEAN" -> "Harm…4 CLEAN" (an end cut showed
     "1-Fly Si…" for both the kit and its stem). The kept end is the last word, with the short number before it;
     a name with no such end (one long word) keeps the ordinary end cut. fits(text) says if a text fits. */
  HX.middleName = function (full, fits) {
    full = String(full == null ? '' : full);
    if (!full || fits(full)) return full;
    const words = full.split(' ');
    if (words.length < 2) return full;
    let n = 1;
    if (words.length > 2 && /\d/.test(words[words.length - 2]) && words[words.length - 2].length <= 3 && !/\d/.test(words[words.length - 1])) n = 2;
    const tail = words.slice(words.length - n).join(' ');
    const head = words.slice(0, words.length - n).join(' ');
    if (tail.length > 12) return full;
    const longest = (end, min) => {
      let lo = min, hi = head.length, best = 0;
      while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (fits(head.slice(0, mid).trimEnd() + '…' + end)) { best = mid; lo = mid + 1; } else hi = mid - 1;
      }
      return best ? head.slice(0, best).trimEnd() + '…' + end : '';
    };
    /* keep at least 3 letters of the start ("1-F…(Stem)"), dropping the end's brackets before giving those up */
    const bare = tail.replace(/^\((.*)\)$/, '$1');
    return longest(tail, Math.min(3, head.length)) || (bare !== tail && longest(bare, Math.min(3, head.length)))
      || longest(bare, 1) || full;
  };
  let nameCtx = null, nameRO = null;
  function fitNamesBatch(els) {
    if (!els || !els.length) return;
    if (!nameCtx && typeof document !== 'undefined' && document.createElement) {
      const c = document.createElement('canvas'); nameCtx = c && c.getContext ? c.getContext('2d') : null;
    }
    const fontByClass = new Map();
    const plans = [];
    /* Pass 1 (READ ONLY): gather clientWidth, scrollWidth, and font per class to avoid forced reflows */
    for (let i = 0; i < els.length; i++) {
      const el = els[i];
      const full = el && el.dataset ? el.dataset.full : null;
      if (full == null) continue;
      const w = el.clientWidth;
      if (!w) {
        /* hidden (the Mixer view is closed): keep the fitted text and refit when it is shown at a new width; resetting
           every name to full here and re-shortening it on reveal rewrote 80+ names on each view switch */
        el._roW = -1;
        continue;
      }
      if (!nameCtx || typeof getComputedStyle !== 'function') continue;
      const cls = el.className || '';
      let font = fontByClass.get(cls);
      if (!font) {
        const cs = getComputedStyle(el);
        font = cs.fontStyle + ' ' + cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
        fontByClass.set(cls, font);
      }
      nameCtx.font = font;
      if (el.textContent === full && el.scrollWidth > w) {
        const m = nameCtx.measureText(full).width;
        if (m > 0) el._fitScale = el.scrollWidth / m;
      }
      const k = el._fitScale || 1;
      const next = HX.middleName(full, (txt) => nameCtx.measureText(txt).width * k <= w - 1);
      if (el.textContent !== next) plans.push([el, next]);
    }
    /* Pass 2 (WRITE ONLY): apply textContent updates */
    for (let i = 0; i < plans.length; i++) plans[i][0].textContent = plans[i][1];
  }
  function fitName(el) { fitNamesBatch([el]); }
  /* Shows a strip name, shortened to fit; refits on its own when the strip's width changes. */
  function setStripName(el, full) {
    if (!el) return;
    if (el.dataset.full === full) return;
    el.dataset.full = full;
    el.textContent = full;
    el._roW = -1;                                              // a new name always refits
    if (!nameRO && typeof ResizeObserver !== 'undefined') {
      nameRO = new ResizeObserver((entries) => {
        const targets = [];
        for (let i = 0; i < entries.length; i++) {
          const en = entries[i], el = en.target;
          const cw = en.contentRect ? en.contentRect.width : -2;
          if (!cw) continue;                                   // hidden: nothing to fit until it is shown again
          if (el._roW === cw) continue;                        // shown again at the width it was fitted for
          el._roW = cw;
          targets.push(el);
        }
        if (targets.length) fitNamesBatch(targets);
      });
    }
    if (nameRO) { if (!el._nameObserved) { nameRO.observe(el); el._nameObserved = true; } fitName(el); }
  }
  HX.fitStripName = fitName;
  function makeSvg(w, hgt, viewBox, shapes) {
    if (typeof document === 'undefined' || !document.createElementNS) {
      return h('span', { 'aria-hidden': 'true' });
    }
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('width', String(w));
    svg.setAttribute('height', String(hgt));
    svg.setAttribute('viewBox', viewBox);
    svg.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < shapes.length; i++) {
      const node = document.createElementNS(NS, shapes[i][0]);
      const attrs = shapes[i][1];
      for (const k in attrs) node.setAttribute(k, String(attrs[k]));
      svg.appendChild(node);
    }
    return svg;
  }
  function emuGbMuteSvg() {
    return makeSvg(12, 12, '0 0 12 12', [
      ['path', { d: 'M2 4.5h2.2L7 2.2v7.6L4.2 7.5H2z', fill: 'currentColor' }],
      ['path', { d: 'M8.6 4.1a2.6 2.6 0 0 1 0 3.8M10 2.7a4.5 4.5 0 0 1 0 6.6', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.15, 'stroke-linecap': 'round' }],
    ]);
  }
  function emuGbSoloSvg() {
    return makeSvg(12, 12, '0 0 12 12', [
      ['path', { d: 'M2.2 6.8a3.8 3.8 0 0 1 7.6 0', fill: 'none', stroke: 'currentColor', 'stroke-width': 1.25, 'stroke-linecap': 'round' }],
      ['rect', { x: 1.5, y: 6.3, width: 2.1, height: 3.5, rx: 0.9, fill: 'currentColor' }],
      ['rect', { x: 8.4, y: 6.3, width: 2.1, height: 3.5, rx: 0.9, fill: 'currentColor' }],
    ]);
  }
  function toggleMixerInputMonitor(t) {
    if (!t || t.isMaster || t.isReturn) return;
    const cur = String(t.monitor || 'auto').toLowerCase();
    const isIn = cur === 'input' || cur === 'in';
    const next = isIn ? 'auto' : 'input';
    if (HX.cueMon && typeof HX.cueMon.setTrackMonitor === 'function') {
      HX.cueMon.setTrackMonitor(t, next).then(() => sync(t)).catch((err) => {
        if (HX.toast) HX.toast('Monitor: ' + (err && err.message ? err.message : err), 3000);
      });
    } else {
      t.monitor = next;
      HX.emit('param', { trackId: t.id, param: 'monitor', value: next });
      sync(t);
    }
  }
  const INS_MAX_SLOTS = 4;
  const INS_DEFAULT_SLOTS = 4;
  const raf = (fn) => (typeof requestAnimationFrame === 'function' ? requestAnimationFrame(fn) : fn());
  let root, refs = {}, showDelay = false, showCpu = !!(HX.prefs && HX.prefs.get && HX.prefs.get('mxShowCpu', false)), insPages = {}, hasAutoScrolled = false, currentInsSlots = INS_DEFAULT_SLOTS, mxRO = null;
  /* The strip grid (section heights + fader baselines) only needs re-measuring when the strips, their contents or the
     window changed since the last visible measure. Opening the Mixer view with nothing changed reuses it as it is:
     re-measuring 80 strips forced two extra full layouts on every switch (≈220 ms Chromium, ≈990 ms WebKit). */
  let gridDirty = true, gridWin = '', roW = -1, roH = -1;
  const winSig = () => (typeof window !== 'undefined' && typeof window.innerWidth === 'number' ? window.innerWidth + 'x' + window.innerHeight : '');
  /* Mixer defaults to showing grouped tracks (group buses collapsed) rather than every child member strip */
  let mxGroupsOnly = true;
  if (S && S.ui) {
    Object.defineProperty(S.ui, 'mxGroupsOnly', {
      configurable: true,
      enumerable: true,
      get: () => mxGroupsOnly,
      set: (v) => { mxGroupsOnly = !!v; },
    });
  }
  const mxExpandedGroups = new Set();
  function mxGroupKey(g) { return g ? String(g.groupId || g.busId || g.name || '') : ''; }
  function isHiddenInMixer(t) {
    if (!t || !HX.groups) return false;
    const g = HX.groups.ofMember && HX.groups.ofMember(t);
    if (g && g.busId) {
      if (!mxGroupsOnly) return false;
      return !mxExpandedGroups.has(mxGroupKey(g));
    }
    return !!(HX.groups.hidden && HX.groups.hidden(t));
  }
  if (HX.prefs && HX.prefs.get && HX.prefs.get('mixStripW', null) === 48) {
    HX.prefs.set('mixStripW', null);   /* clear legacy auto-clamped 48px width so grouped mixer fits cleanly */
  }

  let userScrolledMx = false;
  function scrollToFaders(force) {
    const mx = root && root.querySelector('.mx');
    if (!mx) return;
    if (!force && userScrolledMx) return;
    if ((mx.scrollTop || 0) !== 0) mx.scrollTop = 0;
  }

  function formatSendLabels(rawName, letter) {
    const clean = String(rawName || '').trim()
      .replace(/^[A-Z]\s*[-·:._]\s*/i, '')
      .replace(/\s+_\s+.*$/, '')
      .trim() || String(rawName || 'Send');
    let abbr = '';
    if (/reverb|verb|hall|room|plate|chamber/i.test(clean)) abbr = 'Rev';
    else if (/delay|echo|ping|slap|dly/i.test(clean)) abbr = 'Dly';
    else if (/chorus/i.test(clean)) abbr = 'Chr';
    else if (/flang/i.test(clean)) abbr = 'Flg';
    else if (/phas/i.test(clean)) abbr = 'Phs';
    else if (/comp|parallel|crush/i.test(clean)) abbr = 'Cmp';
    else if (/sat|dist|drive/i.test(clean)) abbr = 'Sat';
    else if (/drum/i.test(clean)) abbr = 'Drm';
    else if (/vox|vocal/i.test(clean)) abbr = 'Vox';
    else if (/sub|bass/i.test(clean)) abbr = 'Sub';
    else abbr = clean.slice(0, 4);
    const pfx = letter ? letter + ' · ' : '';
    const emu = getEmulator();
    const busNum = letter ? Math.max(1, letter.charCodeAt(0) - 64) : 1;
    const shortLbl = emu === 'logic'
      ? ('Bus ' + busNum)
      : emu === 'reaper'
        ? ('→ ' + abbr)
        : (letter ? (letter + ' ' + abbr) : abbr);
    return {
      clean,
      tiny: abbr,
      short: shortLbl,
      full: pfx + clean,
    };
  }

  function fillInserts(ins, t, maxSlots) {
    if (!ins || !t) return;
    gridDirty = true;
    ins.innerHTML = '';
    const show = () => {
      HX.select(t.id);
      const app = typeof document !== 'undefined' ? document.getElementById('app') : null;
      if (app && app.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
      S.ui.bottom = 'devices';
      HX.emit('bottom');
    };
    const totalDevs = t.devices.length;
    const cap = Math.min(INS_MAX_SLOTS, Math.max(2, maxSlots || INS_DEFAULT_SLOTS));
    const needPager = totalDevs >= cap;
    const perPage = needPager ? Math.max(1, cap - 2) : cap - 1;
    const pages = Math.max(1, Math.ceil(totalDevs / perPage));
    const page = Math.min(pages - 1, Math.max(0, insPages[t.id] || 0));
    insPages[t.id] = page;
    const slice = t.devices.slice(page * perPage, (page + 1) * perPage);
    slice.forEach((d, idx) => {
      const di = page * perPage + idx;
      const isExt = !!(HX.isExternalPlugin && HX.isExternalPlugin(d));
      const onInsClick = (e) => {
        e.stopPropagation();
        if (HX.openPluginFromMixer) HX.openPluginFromMixer(t, d, di);
        else show();
      };
      ins.append(h('div.ins' + (d.on ? '' : '.off'), {
        title: d.name,
        'data-info': d.name + (isExt ? ' · click to open plug-in window' : ' · click to show in the device chain'),
        onclick: onInsClick,
      }, h('i'), h('span.ins-lbl', null, d.name)));
    });
    const addPluginHere = (e) => {
      e.stopPropagation();
      show();
      const anchor = e.currentTarget;
      if (HX.openDevicePicker) HX.openDevicePicker(t, anchor);
    };
    const addSlot = () => h('div.ins.empty', { onclick: addPluginHere, 'data-info': 'Add plugin to ' + t.name }, h('span.ins-lbl', null, '+ Add plugin'));
    if (!needPager) {
      const emptyCount = Math.max(1, cap - slice.length);
      for (let i = 0; i < emptyCount; i++) ins.append(addSlot());
    } else {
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
    }
  }

  function syncStripGrid() {
    const mx = root && root.querySelector('.mx');
    const mxRow = root && root.querySelector('.mx-row');
    if (!mxRow || !mxRow.style || !mxRow.style.setProperty) return;
    const st = mxRow.style;
    const prevH = mxRow._gridH || {};
    const vars = [
      ['--ins-h', 'ins'],
      ['--sends-h', 'sends'],
      ['--io-h', 'io'],
      ['--foot-h', 'foot'],
    ];
    const removed = {};
    if (st.removeProperty) {
      for (let i = 0; i < vars.length; i++) {
        const [prop, key] = vars[i];
        if (!mxRow._gridH || prevH[key] || (st.getPropertyValue && st.getPropertyValue(prop))) {
          st.removeProperty(prop);
          removed[key] = true;
        }
      }
    }
    const mh = mx ? (mx.clientHeight || 0) : 0;
    if (mh > 60 && root && root.classList) {
      const shortView = mh < 540;
      const ultraShort = mh < 430;
      if (root.classList.contains('mx-short') !== shortView) root.classList.toggle('mx-short', shortView);
      if (root.classList.contains('mx-ultra-short') !== ultraShort) root.classList.toggle('mx-ultra-short', ultraShort);
      const wantSlots = ultraShort ? 2 : shortView ? 3 : INS_DEFAULT_SLOTS;
      if (wantSlots !== currentInsSlots && S.session) {
        currentInsSlots = wantSlots;
        for (const id in refs) {
          const tr = HX.track(id);
          if (tr && refs[id].ins) fillInserts(refs[id].ins, tr, currentInsSlots);
        }
      }
    }
    const insEls = mxRow.querySelectorAll('.s-ins');
    const sendsEls = mxRow.querySelectorAll('.s-sends');
    const ioEls = mxRow.querySelectorAll('.s-io, .cue-sec');
    const footEls = mxRow.querySelectorAll('.s-foot');
    let maxIn = 0, maxSp = 0, maxIo = 0, maxFt = 0;
    for (let i = 0; i < insEls.length; i++) { const v = insEls[i].offsetHeight; if (v > maxIn) maxIn = v; }
    for (let i = 0; i < sendsEls.length; i++) { const v = sendsEls[i].offsetHeight; if (v > maxSp) maxSp = v; }
    for (let i = 0; i < ioEls.length; i++) { const v = ioEls[i].offsetHeight; if (v > maxIo) maxIo = v; }
    for (let i = 0; i < footEls.length; i++) { const v = footEls[i].offsetHeight; if (v > maxFt) maxFt = v; }
    const nextH = {
      ins: maxIn > 0 ? maxIn + 'px' : '',
      sends: maxSp > 0 ? maxSp + 'px' : '',
      io: maxIo > 0 ? maxIo + 'px' : '',
      foot: maxFt > 0 ? maxFt + 'px' : '',
    };
    for (let i = 0; i < vars.length; i++) {
      const [prop, key] = vars[i];
      if (nextH[key] && (removed[key] || prevH[key] !== nextH[key])) {
        st.setProperty(prop, nextH[key]);
      }
    }
    mxRow._gridH = nextH;
    // Align every strip's .fader-wrap (and 0 dB unity line) to the exact same top & bottom baseline across channels, returns, and Master
    const strips = mxRow.querySelectorAll('.strip');
    if (strips && strips.length > 1) {
      const fws = [];
      for (let i = 0; i < strips.length; i++) {
        const fw = strips[i].querySelector('.fader-wrap');
        if (!fw) continue;
        fw.style.marginTop = '';
        fw.style.marginBottom = '';
        fws.push([strips[i], fw]);
      }
      if (fws.length > 1) {
        let maxTop = 0, maxBot = 0;
        const meas = [];
        for (let i = 0; i < fws.length; i++) {
          const sr = fws[i][0].getBoundingClientRect();
          const fr = fws[i][1].getBoundingClientRect();
          if (sr.height <= 0 || fr.height <= 0) continue;
          const topOff = fr.top - sr.top;
          const botOff = sr.bottom - fr.bottom;
          if (topOff > maxTop) maxTop = topOff;
          if (botOff > maxBot) maxBot = botOff;
          meas.push([fws[i][1], topOff, botOff]);
        }
        for (let i = 0; i < meas.length; i++) {
          const [fw, topOff, botOff] = meas[i];
          const addTop = Math.max(0, Math.round(maxTop - topOff));
          const addBot = Math.max(0, Math.round(maxBot - botOff));
          if (addTop > 0) fw.style.marginTop = addTop + 'px';
          if (addBot > 0) fw.style.marginBottom = addBot + 'px';
        }
      }
    }
    for (const id in refs) { refs[id]._mw = 0; refs[id]._mh = 0; }
    /* measured while hidden (zero heights): the next reveal must measure again */
    gridDirty = !(mh > 60);
    gridWin = winSig();
    if (!userScrolledMx && mx && (mx.scrollTop || 0) !== 0) mx.scrollTop = 0;
  }
  /* the Mixer view was shown: re-measure only what changed while it was hidden */
  function syncStripGridIfStale() {
    if (gridDirty || gridWin !== winSig()) { syncStripGrid(); return true; }
    return false;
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
  function estimateTrackCpuPct(t) {
    if (!t || t.mute || t.frozen) return 0;
    if (typeof t.cpuPct === 'number' && Number.isFinite(t.cpuPct)) return Math.max(0, Math.min(100, Math.round(t.cpuPct)));
    const activeDevs = Array.isArray(t.devices) ? t.devices.filter((d) => d && d.on !== false).length : 0;
    const base = t.isMaster ? 2 : (t.kind === 'midi' ? 3 : 1);
    const devWeight = activeDevs * 4;
    const sendWeight = Array.isArray(t.sends) ? t.sends.filter((s) => s && (s.db == null ? (s.v || 0) > 0.01 : s.db > -59)).length : 0;
    return Math.min(100, base + devWeight + sendWeight);
  }
  HX.togglePerformanceImpact = function (force) {
    showCpu = force === undefined ? !showCpu : !!force;
    if (S && S.ui) S.ui.showTrackCpu = showCpu;
    if (HX.prefs && HX.prefs.set) HX.prefs.set('mxShowCpu', showCpu);
    const btn = HX.$('#btnTrackCpu');
    if (btn) { btn.classList.toggle('on', showCpu); btn.setAttribute('aria-pressed', String(showCpu)); }
    for (const id in refs) {
      if (refs[id].cpuRow) refs[id].cpuRow.hidden = !showCpu;
    }
    return showCpu;
  };

  /* ── A/B crossfader (curves: constant_power, linear, transition, cut; -1.0 = full A, 0 = centre, +1.0 = full B) ── */
  HX.CROSSFADER_CURVES = [
    { id: 'constant_power', label: 'Constant Power' },
    { id: 'linear', label: 'Linear' },
    { id: 'transition', label: 'Transition' },
    { id: 'cut', label: 'Cut' },
  ];
  HX.crossfaderGains = function (pos, curveArg) {
    const x = Math.max(-1, Math.min(1, Number(pos) || 0));
    const t = (x + 1) / 2;
    const curve = curveArg || (S.session && S.session.crossfaderCurve) || 'constant_power';
    if (curve === 'linear') {
      return { a: 1 - t, b: t };
    }
    if (curve === 'transition') {
      return { a: Math.min(1, 2 * (1 - t)), b: Math.min(1, 2 * t) };
    }
    if (curve === 'cut') {
      const a = t <= 0.95 ? 1 : Math.max(0, (1 - t) / 0.05);
      const b = t >= 0.05 ? 1 : Math.max(0, t / 0.05);
      return { a, b };
    }
    return { a: Math.cos(t * Math.PI / 2), b: Math.sin(t * Math.PI / 2) };
  };
  HX.setCrossfaderCurve = function (curve) {
    const valid = HX.CROSSFADER_CURVES.some((c) => c.id === curve) ? curve : 'constant_power';
    return HX.edit({ trackId: 'master', param: 'crossfaderCurve' }, valid, 'Crossfader curve ' + valid);
  };
  HX.crossfaderTrackGain = function (track, pos, curveArg) {
    if (!track || !track.crossfadeAssign) return 1;
    const x = pos != null ? pos : (S.session && S.session.crossfader != null ? S.session.crossfader : 0);
    const g = HX.crossfaderGains(x, curveArg);
    if (track.crossfadeAssign === 'A') return g.a;
    if (track.crossfadeAssign === 'B') return g.b;
    return 1;
  };
  function fmtCrossfader(pos) {
    const x = Math.max(-1, Math.min(1, Number(pos) || 0));
    if (Math.abs(x) < 0.01) return 'C';
    return (x < 0 ? 'A ' : 'B ') + Math.round(Math.abs(x) * 100) + '%';
  }

  /* Real engine wiring for the A/B crossfader: uses native engine 0.6.0 session_set_crossfader when available,
     falling back to coalesced (~40 ms) fader RPCs relative to each track's nominal _xfadeBaseDb on older engines. */
  const XFADE_THROTTLE_MS = 40;
  let xfadeTimer = null;
  let xfadeLastMs = 0;
  let xfadePendingPos = null;
  let xfadeWaiters = [];

  function hasNativeCrossfader() {
    if (!HX.mcp || !HX.mcp.connected) return false;
    const tools = Array.isArray(HX.mcp.tools) ? HX.mcp.tools : [];
    if (tools.length) return tools.includes('session_set_crossfader') || tools.includes('session/set_crossfader');
    return typeof HX.mcp.has === 'function' && (HX.mcp.has('session_set_crossfader') || HX.mcp.has('session/set_crossfader'));
  }

  function resolveCrossfaderFaderTool() {
    const tools = HX.mcp && Array.isArray(HX.mcp.tools) ? HX.mcp.tools : [];
    if (tools.length && !tools.includes('track_set_fader_db') && tools.includes('track_set_fader')) {
      return 'track_set_fader';
    }
    return 'track_set_fader_db';
  }

  function flushCrossfaderToEngine(targetPos) {
    if (!HX.mcp || !HX.mcp.connected || typeof HX.mcp.call !== 'function' || !S.session) {
      return Promise.resolve([]);
    }
    const x = Math.max(-1, Math.min(1, Number(targetPos) || 0));
    const curve = (S.session && S.session.crossfaderCurve) || 'constant_power';
    if (hasNativeCrossfader()) {
      const tool = (Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('session/set_crossfader'))
        ? 'session/set_crossfader'
        : 'session_set_crossfader';
      const entry = { native: true, position: Math.round(x * 1000) / 1000, curve };
      return Promise.resolve(HX.mcp.call(tool, { position: entry.position, curve }, { quiet: true }))
        .then(() => [entry])
        .catch(() => []);
    }
    const isCentered = Math.abs(x) < 1e-6;
    const faderTool = resolveCrossfaderFaderTool();
    const tracks = [...(S.session.tracks || []), ...(S.session.returns || [])]
      .filter((t) => t && !t.isMaster && t.real !== false);
    const sent = [];
    const reqs = [];

    for (let i = 0; i < tracks.length; i++) {
      const t = tracks[i];
      const assigned = t.crossfadeAssign === 'A' || t.crossfadeAssign === 'B';
      if (assigned && !Number.isFinite(t._xfadeBaseDb)) {
        t._xfadeBaseDb = Number.isFinite(t.faderDb) ? t.faderDb : 0;
      }
      if (!assigned && !Number.isFinite(t._xfadeAppliedDb)) continue;
      const baseDb = Number.isFinite(t._xfadeBaseDb)
        ? t._xfadeBaseDb
        : (Number.isFinite(t.faderDb) ? t.faderDb : 0);
      const nomDb = Math.max(-193, Math.min(6, Math.round(baseDb * 100) / 100));
      let effDb = nomDb;
      if (assigned && !isCentered) {
        const g = HX.crossfaderTrackGain(t, x, curve);
        const rawDb = g <= 0.0005 ? -60 : Math.max(-60, Math.min(6, baseDb + 20 * Math.log10(g)));
        effDb = Math.round(rawDb * 100) / 100;
      }
      const prevDb = Number.isFinite(t._xfadeAppliedDb) ? t._xfadeAppliedDb : nomDb;
      if (Math.abs(effDb - prevDb) <= 0.01) {
        if (!assigned || isCentered) t._xfadeAppliedDb = null;
        continue;
      }
      t._xfadeAppliedDb = (!assigned || isCentered) ? null : effDb;
      if (HX.liveEngine && typeof HX.liveEngine.touch === 'function') HX.liveEngine.touch(t.id);
      sent.push({ trackId: String(t.id), db: effDb, baseDb: nomDb, assign: t.crossfadeAssign || null });
      reqs.push(Promise.resolve(HX.mcp.call(faderTool, { id: String(t.id), db: effDb }, { quiet: true })).catch(() => null));
    }
    if (!reqs.length) return Promise.resolve(sent);
    return Promise.all(reqs).then(() => sent);
  }

  HX.applyCrossfaderToEngine = function (pos, opts) {
    if (!HX.mcp || !HX.mcp.connected || typeof HX.mcp.call !== 'function' || !S.session) {
      return Promise.resolve([]);
    }
    const raw = pos != null ? pos : (S.session && S.session.crossfader != null ? S.session.crossfader : 0);
    const x = Math.max(-1, Math.min(1, Number(raw) || 0));
    const immediate = !!(opts && opts.immediate);
    const defer = !!(opts && opts.defer);
    const now = Date.now();
    xfadePendingPos = x;

    if (immediate || (!defer && !xfadeTimer && (now - xfadeLastMs >= XFADE_THROTTLE_MS))) {
      if (xfadeTimer) { clearTimeout(xfadeTimer); xfadeTimer = null; }
      xfadeLastMs = now;
      const targetPos = xfadePendingPos;
      xfadePendingPos = null;
      const waiters = xfadeWaiters;
      xfadeWaiters = [];
      const p = flushCrossfaderToEngine(targetPos);
      p.then((res) => waiters.forEach((w) => w(res)));
      return p;
    }

    return new Promise((resolve) => {
      xfadeWaiters.push(resolve);
      if (!xfadeTimer) {
        const elapsed = Date.now() - xfadeLastMs;
        const delay = defer ? XFADE_THROTTLE_MS : Math.max(1, XFADE_THROTTLE_MS - elapsed);
        xfadeTimer = setTimeout(() => {
          xfadeTimer = null;
          xfadeLastMs = Date.now();
          const targetPos = xfadePendingPos;
          xfadePendingPos = null;
          const waiters = xfadeWaiters;
          xfadeWaiters = [];
          if (targetPos == null) { waiters.forEach((w) => w([])); return; }
          flushCrossfaderToEngine(targetPos).then((res) => waiters.forEach((w) => w(res)));
        }, delay);
      }
    });
  };

  /* ── track freeze / unfreeze & bounce in place ── */
  function computeTrackBounceSpec(t, opts) {
    const sess = S.session;
    const sr = (sess && Number(sess.sampleRate)) || 48000;
    const bpm = (sess && Number(sess.tempo || sess.bpm)) || 120;
    const toSec = (beats) => (typeof HX.beatsToSec === 'function' ? HX.beatsToSec(beats) : (beats * 60) / bpm);
    const isHold = (c) => !!(HX.timeOps && HX.timeOps.isHoldingRegion && HX.timeOps.isHoldingRegion(c));
    const clips = Array.isArray(t.clips) ? t.clips.filter((c) => c && !isHold(c)) : [];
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
    const suffix = (opts && opts.suffix) || (opts && opts.flatten ? '_flat_' : '_bounce_');
    const fileName = safeName + suffix + stamp + '.wav';
    return { sr, bpm, startBeats, endBeats, startSamples, endSamples, fileName };
  }

  function extractTrackIdFromResult(res, excludeId) {
    if (!res || typeof res !== 'object') return null;
    const cand = res.bounceTrackId
      || res.trackId
      || (res.track_id && String(res.track_id) !== String(excludeId) ? res.track_id : null)
      || (res.id && String(res.id) !== String(excludeId) ? res.id : null)
      || (Array.isArray(res.trackIds) && res.trackIds[0])
      || (Array.isArray(res.ids) && res.ids[0])
      || (Array.isArray(res.tracks) && res.tracks[0] && res.tracks[0].id)
      || null;
    return cand != null && String(cand) !== String(excludeId) ? String(cand) : null;
  }

  const MIDI_FREEZE_STORE_KEY = 'hx.midiFreeze.v1';
  function midiFreezeSessionKey() {
    const s = S.session;
    return (s && (s.dir || s.path || s.name)) || 'default';
  }
  function persistMidiFreezeMap() {
    const s = S.session;
    if (!s || !Array.isArray(s.tracks)) return;
    const map = {};
    for (let i = 0; i < s.tracks.length; i++) {
      const tr = s.tracks[i];
      if (tr && tr.kind === 'midi' && tr.frozen && tr._midiFreeze) {
        map[String(tr.id)] = {
          bounceTrackId: tr._midiFreeze.bounceTrackId || null,
          bouncePath: tr._midiFreeze.bouncePath || null,
          frozenName: tr._midiFreeze.frozenName || (tr.name + ' (Frozen)'),
          prevMute: !!tr._midiFreeze.prevMute,
          prevBypassed: Array.isArray(tr._midiFreeze.prevBypassed) ? tr._midiFreeze.prevBypassed : [],
          demo: !!tr._midiFreeze.demo,
        };
      }
    }
    try {
      if (typeof localStorage !== 'undefined') {
        const all = JSON.parse(localStorage.getItem(MIDI_FREEZE_STORE_KEY) || '{}') || {};
        const sk = midiFreezeSessionKey();
        if (Object.keys(map).length) all[sk] = map;
        else delete all[sk];
        localStorage.setItem(MIDI_FREEZE_STORE_KEY, JSON.stringify(all));
      }
    } catch (_) {}
    if (HX.mcp && HX.mcp.connected && Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('session_set_metadata') && typeof HX.mcp.call === 'function') {
      HX.mcp.call('session_set_metadata', { key: 'midiFreeze', value: JSON.stringify(map) }, { quiet: true }).catch(() => {});
    }
  }
  function restoreMidiFreezeMap() {
    const s = S.session;
    if (!s || !Array.isArray(s.tracks)) return;
    let map = null;
    if (HX.liveEngine && HX.liveEngine.meta && HX.liveEngine.meta.midiFreeze) {
      const raw = HX.liveEngine.meta.midiFreeze;
      try { map = typeof raw === 'string' ? JSON.parse(raw) : raw; } catch (_) {}
    }
    if (!map && typeof localStorage !== 'undefined') {
      try {
        const all = JSON.parse(localStorage.getItem(MIDI_FREEZE_STORE_KEY) || '{}') || {};
        map = all[midiFreezeSessionKey()] || null;
      } catch (_) {}
    }
    if (!map || typeof map !== 'object') return;
    for (let i = 0; i < s.tracks.length; i++) {
      const tr = s.tracks[i];
      if (!tr || tr.kind !== 'midi') continue;
      const entry = map[String(tr.id)];
      if (!entry) continue;
      tr.frozen = true;
      tr._midiFreeze = Object.assign({}, entry);
      if (entry.bounceTrackId) {
        const bt = s.tracks.find((x) => x && String(x.id) === String(entry.bounceTrackId));
        if (bt) { bt._isFrozenBounce = true; bt._frozenSourceId = String(tr.id); }
      }
    }
  }
  HX.persistMidiFreezeMap = persistMidiFreezeMap;
  HX.restoreMidiFreezeMap = restoreMidiFreezeMap;

  function emitMidiFreezeUi(t) {
    sync(t);
    syncClearSolo();
    if (refs[t.id] && refs[t.id].ins) fillInserts(refs[t.id].ins, t, currentInsSlots);
    HX.emit('param', { trackId: t.id, param: 'frozen', value: !!t.frozen });
    HX.emit('param', { trackId: t.id, param: 'mute', value: !!t.mute });
    HX.emit('devices', t.id);
    HX.emit('session-light');
    if (root) render();
    if (HX.arrange) HX.arrange.dirty = true;
  }

  async function toggleMidiTrackFreeze(t) {
    if (!t || t.isMaster || t.isReturn || t._midiFreezing) return null;
    t._midiFreezing = true;
    const hasTool = (name) => !HX.mcp || !HX.mcp.has || HX.mcp.has(name);
    const connected = !!(HX.mcp && HX.mcp.connected);
    try {
      if (!t.frozen) {
        const prevMute = !!t.mute;
        const activeDevs = (Array.isArray(t.devices) ? t.devices : [])
          .map((d, di) => ({ d, di }))
          .filter((x) => x.d && x.d.on);
        const frozenName = t.name + ' (Frozen)';
        const spec = computeTrackBounceSpec(t, { suffix: '_frozen_' });

        if (connected) {
          if (!hasTool('track_bounce')) {
            HX.toast && HX.toast('This engine does not support track_bounce yet', 3200);
            return null;
          }
          let outPath = await HX.resolveSessionExportPath(spec.fileName);
          if (!outPath) {
            if (t.real) {
              const msg = 'Cannot resolve an absolute export path because the session folder is unknown';
              HX.toast && HX.toast('Freeze failed: ' + msg, 4000);
              return null;
            }
            const sess = S.session;
            const fallbackBase = (sess && (sess.exportDir || sess.dir || sess.folder))
              ? String(sess.exportDir || sess.dir || sess.folder).replace(/[\\/]+$/, '')
              : '~/Music/HypnoMix Exports';
            outPath = fallbackBase + '/' + spec.fileName;
          }
          const bounceArgs = {
            track_id: String(t.id),
            path: outPath,
            start_samples: spec.startSamples,
            end_samples: spec.endSamples,
            bit_depth: 24,
            wait_ms: 60000,
          };
          let bounceRes;
          try {
            bounceRes = await HX.mcp.call('track_bounce', bounceArgs);
          } catch (e) {
            HX.toast && HX.toast('Freeze failed: ' + (e && e.message ? e.message : e), 4000);
            return null;
          }
          const bouncePath = (bounceRes && bounceRes.path) || outPath;
          let bounceTrackId = extractTrackIdFromResult(bounceRes, t.id);

          if (!bounceTrackId && hasTool('tracks_add')) {
            const addRes = await HX.mcp.call('tracks_add', {
              type: 'audio',
              count: 1,
              name: frozenName,
              insert: 'after',
              relativeToId: String(t.id),
            }).catch(() => null);
            bounceTrackId = extractTrackIdFromResult(addRes, t.id);
          }
          if (hasTool('session_import_audio') && bouncePath) {
            if (bounceTrackId) {
              await HX.mcp.call('session_import_audio', {
                paths: [bouncePath],
                mode: 'to_track',
                track_id: bounceTrackId,
                position_samples: spec.startSamples,
                names: [frozenName],
              }).catch(() => null);
            } else {
              const impRes = await HX.mcp.call('session_import_audio', {
                paths: [bouncePath],
                mode: 'new_tracks',
                position_samples: spec.startSamples,
                names: [frozenName],
              }).catch(() => null);
              bounceTrackId = extractTrackIdFromResult(impRes, t.id);
            }
          }
          if (!bounceTrackId) bounceTrackId = 'frozen_' + String(t.id) + '_' + Date.now();

          if (S.session && Array.isArray(S.session.tracks) && !S.session.tracks.some((x) => x && String(x.id) === bounceTrackId)) {
            const idx = S.session.tracks.indexOf(t);
            const clipLen = spec.endBeats > spec.startBeats ? (spec.endBeats - spec.startBeats) : 8;
            const frozenTrack = {
              id: bounceTrackId,
              name: frozenName,
              role: t.role || 'keys',
              kind: 'audio',
              color: t.color || '#56a6cf',
              faderDb: Number.isFinite(t.faderDb) ? t.faderDb : 0,
              pan: Number.isFinite(t.pan) ? t.pan : 0,
              mute: false,
              solo: false,
              arm: false,
              clips: [{
                id: 'frz_clip_' + bounceTrackId,
                name: frozenName,
                kind: 'audio',
                start: spec.startBeats,
                len: Math.max(0.25, clipLen),
                gainDb: 0,
                source: bouncePath,
                real: !!t.real,
                frozenBounce: true,
              }],
              sends: [],
              devices: [],
              meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
              real: !!t.real,
              _isFrozenBounce: true,
              _frozenSourceId: String(t.id),
            };
            if (idx >= 0) S.session.tracks.splice(idx + 1, 0, frozenTrack);
            else S.session.tracks.push(frozenTrack);
          }

          t.mute = true;
          if (hasTool('track_set_mute')) {
            await HX.mcp.call('track_set_mute', { id: String(t.id), value: true }).catch(() => null);
          }
          const prevBypassed = [];
          for (let i = 0; i < activeDevs.length; i++) {
            const { d, di } = activeDevs[i];
            const pluginIndex = typeof d.index === 'number' ? d.index : di;
            prevBypassed.push({ devIdx: di, index: pluginIndex, id: d.id, name: d.name });
            d.on = false;
            if (hasTool('plugin_set_enabled')) {
              await HX.mcp.call('plugin_set_enabled', { id: String(t.id), pluginIndex, enabled: false }).catch(() => null);
            }
          }
          t.frozen = true;
          t._midiFreeze = { bounceTrackId, bouncePath, frozenName, prevMute, prevBypassed };
          persistMidiFreezeMap();
          emitMidiFreezeUi(t);
          HX.toast && HX.toast('Frozen MIDI track ' + t.name, 3200);
          return { ok: true, frozen: true, trackId: t.id, bounceTrackId, midiFreeze: t._midiFreeze };
        }

        /* Demo / offline mode: create local frozen preview state and mute/bypass cleanly */
        t.mute = true;
        const prevBypassed = [];
        for (let i = 0; i < activeDevs.length; i++) {
          const { d, di } = activeDevs[i];
          const pluginIndex = typeof d.index === 'number' ? d.index : di;
          prevBypassed.push({ devIdx: di, index: pluginIndex, id: d.id, name: d.name });
          d.on = false;
        }
        const clipLen = spec.endBeats > spec.startBeats ? (spec.endBeats - spec.startBeats) : 8;
        const frozenClip = {
          id: 'frz_demo_' + String(t.id) + '_' + Date.now(),
          name: frozenName,
          kind: 'audio',
          start: spec.startBeats,
          len: Math.max(0.25, clipLen),
          gainDb: 0,
          real: false,
          frozenPreview: true,
        };
        t.frozen = true;
        t._midiFreeze = { demo: true, prevMute, prevBypassed, frozenClip, frozenName, bounceTrackId: null };
        persistMidiFreezeMap();
        HX.log && HX.log('mock', 'track_bounce ' + JSON.stringify({ track_id: String(t.id), frozen: true }));
        emitMidiFreezeUi(t);
        HX.toast && HX.toast('Frozen MIDI track ' + t.name + ' (Demo)', 2800);
        return { ok: true, demo: true, frozen: true, trackId: t.id, midiFreeze: t._midiFreeze };
      }

      /* Unfreeze MIDI track: remove (or mute) frozen bounce track, restore mute & active devices */
      const mf = t._midiFreeze || {};
      if (connected) {
        if (mf.bounceTrackId) {
          let removed = false;
          if (hasTool('track_remove')) {
            try {
              await HX.mcp.call('track_remove', { track_id: String(mf.bounceTrackId), confirm: true });
              removed = true;
            } catch (_) {
              removed = false;
            }
          }
          if (removed) {
            if (S.session && Array.isArray(S.session.tracks)) {
              S.session.tracks = S.session.tracks.filter((x) => !x || String(x.id) !== String(mf.bounceTrackId));
            }
          } else {
            if (hasTool('track_set_mute')) {
              await HX.mcp.call('track_set_mute', { id: String(mf.bounceTrackId), value: true }).catch(() => null);
            }
            const bt = HX.track && HX.track(mf.bounceTrackId);
            if (bt) bt.mute = true;
          }
        }
        const restoreMute = !!mf.prevMute;
        t.mute = restoreMute;
        if (hasTool('track_set_mute')) {
          await HX.mcp.call('track_set_mute', { id: String(t.id), value: restoreMute }).catch(() => null);
        }
        const bypassed = Array.isArray(mf.prevBypassed) ? mf.prevBypassed : [];
        for (let i = 0; i < bypassed.length; i++) {
          const ent = bypassed[i];
          const devs = Array.isArray(t.devices) ? t.devices : [];
          const d = devs.find((x) => x && ((ent.id != null && x.id === ent.id) || (typeof x.index === 'number' && x.index === ent.index)))
            || devs[ent.devIdx];
          if (!d) continue;
          d.on = true;
          const pluginIndex = typeof d.index === 'number' ? d.index : ent.index;
          if (hasTool('plugin_set_enabled')) {
            await HX.mcp.call('plugin_set_enabled', { id: String(t.id), pluginIndex, enabled: true }).catch(() => null);
          }
        }
      } else {
        t.mute = !!mf.prevMute;
        const bypassed = Array.isArray(mf.prevBypassed) ? mf.prevBypassed : [];
        for (let i = 0; i < bypassed.length; i++) {
          const ent = bypassed[i];
          const devs = Array.isArray(t.devices) ? t.devices : [];
          const d = devs.find((x) => x && ((ent.id != null && x.id === ent.id) || (typeof x.index === 'number' && x.index === ent.index)))
            || devs[ent.devIdx];
          if (d) d.on = true;
        }
        if (mf.bounceTrackId && S.session && Array.isArray(S.session.tracks)) {
          S.session.tracks = S.session.tracks.filter((x) => !x || String(x.id) !== String(mf.bounceTrackId));
        }
      }

      delete t._midiFreeze;
      t.frozen = false;
      persistMidiFreezeMap();
      emitMidiFreezeUi(t);
      HX.toast && HX.toast('Unfrozen MIDI track ' + t.name, 2600);
      return { ok: true, frozen: false, trackId: t.id };
    } finally {
      t._midiFreezing = false;
    }
  }

  HX.toggleFreeze = function (t) {
    if (!t || t.isMaster || t.isReturn) return;
    if (t.kind === 'midi') return toggleMidiTrackFreeze(t);
    const next = !t.frozen;
    return HX.edit({ trackId: t.id, param: 'frozen' }, next, (next ? 'Freeze ' : 'Unfreeze ') + t.name);
  };

  if (!HX.resolveSessionExportPath) {
    const isAbsExportPath = (p) => /^(?:\/|[A-Za-z]:[\\/]|\\\\[^\\/]+[\\/])/.test(String(p || '').trim());
    const extractSessionDir = (raw) => {
      const s = String(raw || '').trim();
      if (!s || /^~/.test(s)) return '';
      if (/\.ardour$/i.test(s)) return s.replace(/[\\/][^\\/]+$/, '');
      return s.replace(/[\\/]+$/, '');
    };
    const joinExportPath = (base, ...parts) => {
      const b = String(base || '').replace(/[\\/]+$/, '');
      const sep = (b.includes('\\') && (!b.includes('/') || /^[A-Za-z]:\\|^\\\\/.test(b))) ? '\\' : '/';
      let out = b;
      for (const pt of parts) {
        const clean = String(pt || '').replace(/^[\\/]+|[\\/]+$/g, '');
        if (clean) out += sep + clean;
      }
      return out;
    };
    HX.resolveSessionExportPath = async function (fileName) {
      const sess = S.session;
      if (sess && sess.exportDir && isAbsExportPath(sess.exportDir)) {
        return joinExportPath(sess.exportDir, fileName);
      }
      let dir = extractSessionDir(sess && (sess.dir || sess.folder || sess.path || sess.sessionPath));
      if (!dir && HX.api && typeof HX.api.get === 'function') {
        const st = await HX.api.get('/api/daw/state').catch(() => null);
        dir = extractSessionDir(st && (st.sessionDir || st.session_dir || st.dir || st.session || st.sessionPath));
      }
      if (!dir && HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
        const info = await HX.mcp.call('session_get_info', {}, { quiet: true }).catch(() => null);
        dir = extractSessionDir(info && (info.sessionDir || info.session_dir || info.dir || info.folder || info.sessionPath || info.session_path || info.path || info.file));
      }
      if (dir && isAbsExportPath(dir)) {
        if (sess && !sess.dir) sess.dir = dir;
        return joinExportPath(dir, 'export', fileName);
      }
      if (HX.api && HX.api.inApp && typeof HX.api.post === 'function') {
        const def = await HX.api.post('/api/daw/export-prepare', { action: 'default' }).catch(() => null);
        if (def && def.folder && isAbsExportPath(def.folder)) {
          return joinExportPath(def.folder, fileName);
        }
      }
      return '';
    };
  }
  HX.bounceTrackInPlace = async function (t, opts) {
    if (!t || t.isMaster || t.isReturn) return null;
    const sess = S.session;
    const { startSamples, endSamples, fileName } = computeTrackBounceSpec(t, opts);
    let outPath = await HX.resolveSessionExportPath(fileName);
    const isLive = !!(HX.mcp && HX.mcp.connected && t.real);
    if (!outPath) {
      if (isLive) {
        const msg = 'Cannot resolve an absolute export path because the session folder is unknown';
        HX.toast && HX.toast('Bounce failed: ' + msg, 4000);
        throw new Error(msg);
      }
      const fallbackBase = (sess && (sess.exportDir || sess.dir || sess.folder))
        ? String(sess.exportDir || sess.dir || sess.folder).replace(/[\\/]+$/, '')
        : '~/Music/HypnoMix Exports';
      const sep = (fallbackBase.includes('\\') && (!fallbackBase.includes('/') || /^[A-Za-z]:\\|^\\\\/.test(fallbackBase))) ? '\\' : '/';
      outPath = fallbackBase + sep + fileName;
    }
    const args = {
      track_id: String(t.id),
      path: outPath,
      start_samples: startSamples,
      end_samples: endSamples,
      bit_depth: 24,
      wait_ms: 60000,
    };

    if (HX.mcp && HX.mcp.connected && t.real) {
      const wantFlatten = !!(opts && opts.flatten);
      const hasFlatten = Array.isArray(HX.mcp.tools)
        ? (HX.mcp.tools.includes('track_flatten') || HX.mcp.tools.includes('track/flatten'))
        : (typeof HX.mcp.has === 'function' && (HX.mcp.has('track_flatten') || HX.mcp.has('track/flatten')));
      if (wantFlatten && hasFlatten) {
        HX.toast && HX.toast('Flattening ' + t.name + ' in place…', 2400);
        try {
          const flatTool = (Array.isArray(HX.mcp.tools) && HX.mcp.tools.includes('track/flatten')) ? 'track/flatten' : 'track_flatten';
          const flatArgs = {
            track_id: String(t.id),
            keep_original: !!(opts && opts.keepOriginal),
            wait_ms: 60000,
          };
          const res = await HX.mcp.call(flatTool, flatArgs);
          t.frozen = false;
          delete t._midiFreeze;
          persistMidiFreezeMap();
          if (HX.liveEngine && typeof HX.liveEngine.refresh === 'function') {
            await HX.liveEngine.refresh().catch(() => {});
          }
          HX.toast && HX.toast('Flattened ' + t.name + ' in place', 3200);
          return res;
        } catch (e) {
          HX.toast && HX.toast('Flatten failed: ' + e.message, 4000);
          throw e;
        }
      }
      if (HX.mcp.has && !HX.mcp.has('track_bounce')) {
        HX.toast && HX.toast('This engine does not support track_bounce yet', 3200);
        return null;
      }
      HX.toast && HX.toast((wantFlatten ? 'Flattening ' : 'Bouncing ') + t.name + '…', 2400);
      try {
        const res = await HX.mcp.call('track_bounce', args);
        if (HX.liveEngine && typeof HX.liveEngine.refresh === 'function') {
          await HX.liveEngine.refresh().catch(() => {});
        }
        HX.toast && HX.toast((wantFlatten ? 'Flattened ' : 'Bounced ') + t.name + ' → ' + outPath, 3200);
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
    const badge = (HX.lowLatency && typeof HX.lowLatency.trackBadge === 'function')
      ? HX.lowLatency.trackBadge(t)
      : null;
    const badgeTitle = badge ? (badge.title || (badge.getAttribute && badge.getAttribute('title')) || '') : '';
    const badgeCls = badge ? (badge.className || (badge.getAttribute && badge.getAttribute('class')) || '') : '';
    const nextSig = badge ? ((badge.textContent || '') + '|' + badgeTitle + '|' + badgeCls) : '';
    if (r._latSig === nextSig) return;
    r._latSig = nextSig;
    r.latSlot.innerHTML = '';
    if (badge) {
      r.latSlot.append(badge);
      if (r.latSlot.hidden) r.latSlot.hidden = false;
      if (r.latSlot.style && r.latSlot.style.display !== 'flex') r.latSlot.style.display = 'flex';
    } else {
      if (!r.latSlot.hidden) r.latSlot.hidden = true;
      if (r.latSlot.style && r.latSlot.style.display !== 'none') r.latSlot.style.display = 'none';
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
  /* One pass over the tracks for both flags (it used to walk every track twice and rewrite five buttons on each solo or
     mute), and a button is only touched when its state really changes. */
  const SOLO_BTN_SEL = ['#btnClearSolo', '#mxClearSolo', '#sesClearSolo'];
  const MUTE_BTN_SEL = ['#mxUnmuteAll', '#sesUnmuteAll'];
  function setPressedBtn(b, on) {
    if (!b || b._hxOn === on) return;
    b._hxOn = on;
    b.classList.toggle('on', on);
    b.disabled = !on;
    b.setAttribute('aria-pressed', String(on));
  }
  function syncClearSolo() {
    if (!S.session) return;
    let anySolo = false, anyMute = false;
    const all = HX.allTracks();
    for (let i = 0; i < all.length && !(anySolo && anyMute); i++) {
      const t = all[i];
      if (!t || t.isMaster) continue;
      if (t.solo) anySolo = true;
      if (t.mute) anyMute = true;
    }
    for (let i = 0; i < SOLO_BTN_SEL.length; i++) setPressedBtn(HX.$(SOLO_BTN_SEL[i]), anySolo);
    for (let i = 0; i < MUTE_BTN_SEL.length; i++) setPressedBtn(HX.$(MUTE_BTN_SEL[i]), anyMute);
  }
  HX.syncMuteSoloButtons = syncClearSolo;

  let mixerEmuDirty = false;
  function render() {
    if (!root) return;
    mixerEmuDirty = false;
    gridDirty = true; roW = -1; roH = -1;
    const prevMx = root.querySelector('.mx');
    const sx = prevMx ? prevMx.scrollLeft : root.scrollLeft;
    const sy = prevMx ? prevMx.scrollTop : null;
    const hadFilterFocus = document.activeElement && document.activeElement.id === 'mixTrackFilter';
    const selStart = hadFilterFocus ? document.activeElement.selectionStart : null;
    for (const id in refs) HX.unwatchVisible(refs[id].el);
    root.innerHTML = ''; refs = {};
    const filterInp = h('input.arr-filter#mixTrackFilter', {
      type: 'search',
      hidden: true,
      style: { display: 'none' },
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
    const minStripW = () => {
      const sc = HX.getUiScaleValue ? HX.getUiScaleValue() : 1;
      return Math.min(72, Math.round(56 * Math.min(1.25, Math.max(1, sc))));
    };
    const minW = minStripW();
    const savedW = HX.prefs ? HX.prefs.get('mixStripW', null) : null;
    let fixedStripW = !!(savedW && savedW >= 48 && savedW <= 320);
    let defaultStripW = Math.round(Math.max(108, Math.min(168, 124 * (HX.getUiScaleValue ? HX.getUiScaleValue() : 1))));
    if (!fixedStripW && root && root.clientWidth > 200 && S.session) {
      const visTracks = Array.isArray(S.session.tracks)
        ? S.session.tracks.filter((t) => !isHiddenInMixer(t) && !(HX.trackMatchesFilter && !HX.trackMatchesFilter(t))).length
        : 0;
      const visReturns = (getEmulator() === 'gb' || !Array.isArray(S.session.returns))
        ? 0
        : S.session.returns.filter((t) => !(HX.trackMatchesFilter && !HX.trackMatchesFilter(t))).length;
      const nonMasterCount = visTracks + visReturns;
      if (nonMasterCount > 0) {
        const availW = root.clientWidth - 20;
        const masterW = S.session.master ? Math.min(180, Math.max(68, Math.floor(availW / (nonMasterCount + 1)) + 12)) : 0;
        defaultStripW = HX.clamp(Math.floor((availW - masterW) / nonMasterCount), minW, 168);
      }
    }
    let curStripW = fixedStripW ? Math.max(minW, Math.min(320, Math.round(savedW))) : defaultStripW;
    root.classList.toggle('fixed-w', fixedStripW);
    root.classList.toggle('mx-fit', !fixedStripW);
    root.classList.toggle('mx-compact', curStripW < 86);
    if (fixedStripW && root.style && root.style.setProperty) root.style.setProperty('--mx-strip-w', curStripW + 'px');
    else if (root.style && root.style.removeProperty) root.style.removeProperty('--mx-strip-w');
    const fmtStripScale = (px) => { const pct = Math.round((px / 112) * 100); return (Math.abs(pct - 100) <= 2 ? 100 : pct) + '%'; };
    const widthVal = h('span.hx-width-val', null, fmtStripScale(curStripW));
    const applyStripWidth = (rawW, persist) => {
      const mw = minStripW();
      const w = Math.max(mw, Math.min(320, Math.round(rawW)));
      curStripW = w;
      fixedStripW = true;
      root.classList.add('fixed-w');
      root.classList.toggle('mx-compact', w < 86);
      root.classList.remove('mx-fit');
      if (root.style && root.style.setProperty) root.style.setProperty('--mx-strip-w', w + 'px');
      widthSlider.min = String(mw);
      widthSlider.value = String(w);
      widthVal.textContent = fmtStripScale(w);
      if (persist !== false && HX.prefs) HX.prefs.set('mixStripW', w);
      raf(syncStripGrid);
    };
    const fitMixWidth = () => {
      const mw = minStripW();
      const mxEl = root && root.querySelector('.mx');
      const strips = root ? root.querySelectorAll('.strip') : [];
      const gaps = root ? root.querySelectorAll('.mx-gap') : [];
      const n = strips.length;
      const gapW = (gaps ? gaps.length : 2) * 8;
      const avail = mxEl && mxEl.clientWidth > 60 ? (mxEl.clientWidth - gapW - 4) : (root && root.clientWidth > 60 ? root.clientWidth - gapW - 4 : 0);
      if (avail > 0 && n > 0) {
        const ideal = Math.floor(avail / n);
        if (ideal >= mw) {
          fixedStripW = false;
          curStripW = Math.min(220, ideal);
          root.classList.remove('fixed-w');
          root.classList.add('mx-fit');
          root.classList.toggle('mx-compact', ideal < 86);
          if (root.style && root.style.setProperty) root.style.setProperty('--mx-strip-w', Math.min(220, ideal) + 'px');
          if (HX.prefs) HX.prefs.set('mixStripW', null);
          widthSlider.min = String(mw);
          widthSlider.value = String(Math.max(mw, Math.min(320, ideal)));
          widthVal.textContent = fmtStripScale(Math.min(220, ideal));
          if (mxEl) { mxEl.scrollLeft = 0; mxEl.scrollTop = 0; }
          syncStripGrid();
          raf(() => { syncFitWidth(); syncStripGrid(); });
          return;
        }
        /* Many tracks (e.g. 40+): fit as tightly as usable (mw compact) for this view without overwriting saved prefs */
        applyStripWidth(mw, false);
        if (mxEl) { mxEl.scrollLeft = 0; mxEl.scrollTop = 0; }
        syncStripGrid();
        HX.toast && HX.toast('Fitted ' + n + ' channels at compact ' + mw + 'px width', 2200);
        return;
      }
      fixedStripW = false;
      root.classList.remove('fixed-w', 'mx-compact');
      root.classList.add('mx-fit');
      if (root.style && root.style.removeProperty) root.style.removeProperty('--mx-strip-w');
      if (HX.prefs) HX.prefs.set('mixStripW', null);
      if (mxEl) { mxEl.scrollLeft = 0; mxEl.scrollTop = 0; }
      syncStripGrid();
      raf(syncFitWidth);
    };
    HX.fitMixer = fitMixWidth;
    const widthSlider = h('input.hx-width-slider#mixWidthSlider', {
      type: 'range', min: String(minW), max: '320', step: '2', value: String(curStripW),
      'aria-label': 'Mixer track width',
      title: 'Drag to narrow or widen mixer tracks (' + minW + 'px–320px) · double-click or click Fit to fill window',
      'data-info': 'Narrow or widen mixer channel strips (' + minW + 'px–320px) · double-click or click Fit to fill window',
      oninput: (e) => {
        const mw = minStripW();
        const w = Math.max(mw, Math.min(320, parseInt(e.target.value, 10) || defaultStripW));
        applyStripWidth(w, true);
      },
      ondblclick: () => HX.fitMixer(),
    });
    const widthFitBtn = h('button.hx-width-fit#mixWidthFitBtn', {
      type: 'button',
      'aria-label': 'Fit all mixer channels and faders into view',
      'data-info': 'Fit all mixer strips, knobs, and volume faders cleanly into view',
      onclick: (e) => { e.preventDefault(); e.stopPropagation(); HX.fitMixer(); },
    }, 'Fit');
    const syncFitWidth = () => {
      const mw = minStripW();
      widthSlider.min = String(mw);
      if (fixedStripW) return;
      const first = root && root.querySelector('.strip:not(.master)');
      const w = first ? Math.round(first.getBoundingClientRect().width) : 0;
      if (w >= 40) {
        const clamped = Math.max(mw, Math.min(320, w));
        if (widthSlider.value !== String(clamped)) widthSlider.value = String(clamped);
        const lbl = fmtStripScale(w);
        if (widthVal.textContent !== lbl) widthVal.textContent = lbl;
        if (root.classList.contains('mx-compact') !== (w < 86)) root.classList.toggle('mx-compact', w < 86);
      }
    };
    const reclampStripWidth = () => {
      const mw = minStripW();
      widthSlider.min = String(mw);
      widthSlider.title = 'Drag to narrow or widen mixer tracks (' + mw + 'px–320px) · double-click or click Fit to fill window';
      if (fixedStripW && curStripW < mw) applyStripWidth(mw, false);
      else syncFitWidth();
    };
    if (fixedStripW) root.classList.toggle('mx-compact', curStripW < 86);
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
    if (insTog && insTog.classList) insTog.classList.add('mx-ins-tog');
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
    const cpuBtn = h('button.btn.ghost.mx-bar-btn.mx-sec-btn.mx-cpu-tog' + (showCpu ? '.on' : ''), {
      id: 'btnTrackCpu',
      type: 'button',
      'aria-label': 'Performance Impact (per-track CPU)',
      'aria-pressed': String(showCpu),
      title: 'Show/hide per-track Performance Impact CPU meters (Live 12 C)',
      'data-info': 'Performance Impact (C) · show/hide per-track DSP CPU load meters on mixer strips',
      onclick: () => HX.togglePerformanceImpact(),
    }, 'CPU');
    const xfTog = secBtn('X-Fade', showXf, 'Show/hide A/B crossfader assignments & master crossfader', () => {
      showXf = !showXf;
      root.classList.toggle('mx-hide-xf', !showXf);
      xfTog.classList.toggle('on', showXf); xfTog.setAttribute('aria-pressed', String(showXf));
      HX.prefs && HX.prefs.set('mxShowXf', showXf);
      raf(syncStripGrid);
    });
    if (xfTog && xfTog.classList) xfTog.classList.add('mx-xf-tog');
    const hasAnyGroups = !!(HX.groups && Array.isArray(HX.groups.list) && HX.groups.list.some((g) => g && g.busId && (g.members || []).length > 0));
    const allGroupedNow = mxGroupsOnly && mxExpandedGroups.size === 0;
    const grpTog = hasAnyGroups ? secBtn('Groups', allGroupedNow, 'Collapse member tracks into their Group strips (default) or expand all individual tracks', () => {
      if (mxGroupsOnly && mxExpandedGroups.size === 0) {
        mxGroupsOnly = false;
      } else {
        mxGroupsOnly = true;
        mxExpandedGroups.clear();
        if (HX.groups) {
          const selT = HX.track(S.ui.trackId);
          const parentG = selT && HX.groups.ofMember && HX.groups.ofMember(selT);
          if (parentG && parentG.busId && HX.track(parentG.busId)) HX.select(parentG.busId);
        }
      }
      if (HX.prefs) HX.prefs.set('mixStripW', null);
      render();
      raf(() => HX.fitMixer && HX.fitMixer());
    }) : null;
    const secGrp = h('div.mx-bar-grp', { role: 'group', 'aria-label': 'Mixer sections' }, grpTog, insTog, sendsTog);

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

    const activeRole = (S.ui && S.ui.trackRoleFilter) || 'all';
    const roleCounts = { vox: 0, drums: 0, bass: 0, guitar: 0, keys: 0, bus: 0 };
    if (S.session && HX.classifyTrackRole) {
      (S.session.tracks || []).forEach((t) => {
        if (!t || t.isMaster || isHiddenInMixer(t)) return;
        const r = HX.classifyTrackRole(t);
        if (roleCounts[r] != null) roleCounts[r]++;
      });
      (S.session.returns || []).forEach((t) => {
        if (!t || t.isMaster) return;
        roleCounts.bus++;
      });
    }
    const roleDefs = [
      { id: 'all',    label: 'All',   title: 'Show all channels' },
      { id: 'vox',    label: 'Vox',   title: 'Filter to Vocals' },
      { id: 'drums',  label: 'Drums', title: 'Filter to Drums & Percussion' },
      { id: 'bass',   label: 'Bass',  title: 'Filter to Bass & 808' },
      { id: 'guitar', label: 'Gtr',   title: 'Filter to Guitars & Strings' },
      { id: 'keys',   label: 'Keys',  title: 'Filter to Keys & Synths' },
      { id: 'bus',    label: 'Bus',   title: 'Filter to Buses & Returns' },
    ];
    const roleBtns = roleDefs.map((rd) => {
      const isOn = activeRole === rd.id;
      const cnt = rd.id === 'all' ? null : (roleCounts[rd.id] || 0);
      const isEmpty = rd.id !== 'all' && cnt === 0 && !isOn;
      const tip = rd.id === 'all'
        ? rd.title
        : (rd.title + ' (' + cnt + (cnt === 1 ? ' channel)' : ' channels)') + (isOn ? ' · click again to show all' : ''));
      return h('button.btn.ghost.mx-bar-btn.mx-sec-btn.mx-role-btn' + (isOn ? '.on' : '') + (isEmpty ? '.mx-role-empty' : ''), {
        type: 'button',
        'data-role': rd.id,
        'aria-pressed': String(isOn),
        disabled: isEmpty ? true : undefined,
        title: tip,
        'data-info': tip,
        onclick: () => {
          if (!HX.setTrackRoleFilter) return;
          HX.setTrackRoleFilter(isOn && rd.id !== 'all' ? 'all' : rd.id);
        },
      }, rd.label);
    });
    const roleGrp = h('div.mx-bar-grp.mx-role-grp#mxRoleFilter', { role: 'group', 'aria-label': 'Filter mixer by instrument role' }, ...roleBtns);

    const streamAddEl = (HX.streamOut && HX.streamOut.available() && !HX.streamOut.findBus()) ? HX.streamOut.renderAddButton() : null;
    const resetPkBtn = h('button.btn.ghost.mx-bar-btn', {
      type: 'button',
      'data-info': 'Reset peak holds on all mixer strips and Master',
      onclick: () => HX.resetPeaks && HX.resetPeaks(),
    }, 'Reset peaks');
    const mxBar = h('div.mx-bar', null,
      widthCtl, secGrp, roleGrp, ioTog, dBtn, cpuBtn, xfTog, safetyGrp,
      h('div.hx-bar-spacer', { 'aria-hidden': 'true' }),
      addGrp, streamAddEl, resetPkBtn);
    const mxRow = h('div.mx-row.mx-strips');
    const mx = h('div.mx', null, mxRow);
    mx.addEventListener('wheel', (e) => {
      const isPinch = !!(e.ctrlKey || e.metaKey);
      if (!isPinch && !(e.shiftKey && !e.altKey)) return;
      const raw = (Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX) * (e.deltaMode === 1 ? 16 : 1);
      if (Math.abs(raw) < 0.01) return;
      e.preventDefault();
      const cur = parseInt(widthSlider.value, 10) || curStripW;
      const gain = isPinch ? 0.55 : 0.22;
      const step = HX.clamp(Math.round(-raw * gain), -28, 28) || (raw < 0 ? 4 : -4);
      let ptrX = 0, relX = 0;
      const anchor = !!(mx && mx.getBoundingClientRect && mx.scrollWidth > 0);
      if (anchor) {
        const mr = mx.getBoundingClientRect();
        ptrX = HX.clamp(e.clientX - mr.left, 0, mr.width);
        relX = (mx.scrollLeft + ptrX) / Math.max(1, mx.scrollWidth);
      }
      applyStripWidth(cur + step, true);
      if (anchor && mx.scrollWidth > 0) {
        mx.scrollLeft = Math.max(0, Math.min(mx.scrollWidth - mx.clientWidth, relX * mx.scrollWidth - ptrX));
      }
    }, { passive: false });
    /* Safari / macOS WKWebView: two-finger trackpad pinch fires gesturestart / gesturechange / gestureend */
    let pinchLast = 1;
    mx.addEventListener('gesturestart', (e) => {
      e.preventDefault();
      pinchLast = e.scale || 1;
    });
    mx.addEventListener('gesturechange', (e) => {
      e.preventDefault();
      const sc = e.scale || 1;
      if (pinchLast > 0 && Math.abs(sc - pinchLast) > 0.004) {
        const cur = parseInt(widthSlider.value, 10) || curStripW;
        const next = Math.round(cur * (sc / pinchLast));
        if (next !== cur) applyStripWidth(next, true);
        pinchLast = sc;
      }
    });
    mx.addEventListener('gestureend', (e) => { e.preventDefault(); });
    const resolveGroupMeta = (t) => {
      const ofBus = HX.groups && HX.groups.ofBus && HX.groups.ofBus(t);
      if (ofBus || t.isGroup || t.kind === 'group') {
        const col = (ofBus && ofBus.color) || t.color || 'var(--acc)';
        return { role: 'bus', key: ofBus ? mxGroupKey(ofBus) : String(t.groupId || t.id), color: col };
      }
      const ofMem = HX.groups && HX.groups.ofMember && HX.groups.ofMember(t);
      if (ofMem) {
        const busT = ofMem.busId && HX.track ? HX.track(ofMem.busId) : null;
        const col = ofMem.color || (busT && busT.color) || t.color || 'var(--acc)';
        return { role: 'child', key: mxGroupKey(ofMem), color: col };
      }
      if (t.groupId != null && t.groupId !== '') {
        const gid = String(t.groupId);
        const gMatch = HX.groups && Array.isArray(HX.groups.list)
          ? HX.groups.list.find((g) => g && (String(g.groupId) === gid || String(g.busId) === gid))
          : null;
        const busT = (gMatch && gMatch.busId && HX.track ? HX.track(gMatch.busId) : null)
          || (HX.track ? HX.track(t.groupId) : null)
          || ((S.session && Array.isArray(S.session.tracks))
            ? S.session.tracks.find((x) => x && (x.isGroup || x.kind === 'group') && (String(x.id) === gid || String(x.groupId) === gid))
            : null);
        const col = (gMatch && gMatch.color) || (busT && busT.color) || t.color || 'var(--acc)';
        return { role: 'child', key: gid, color: col };
      }
      return null;
    };
    const visTrackStrips = [];
    S.session.tracks.forEach((t, i) => {
      if (isHiddenInMixer(t)) return;
      if (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)) return;
      const el = strip(t, i + 1, null, 'tracks');
      if (HX.groups) {
        HX.groups.decorateStrip(t, el);
        const g = HX.groups.ofBus && HX.groups.ofBus(t);
        if (g && (g.members || []).length > 0) {
          const gk = mxGroupKey(g);
          const expanded = !mxGroupsOnly || mxExpandedGroups.has(gk);
          const memCount = (g.members || []).length;
          const foldBtn = h('button.mx-grp-fold' + (expanded ? '.open' : ''), {
            type: 'button',
            'aria-expanded': String(expanded),
            'aria-label': (expanded ? 'Collapse ' : 'Expand ') + g.name + ' (' + memCount + ' tracks)',
            'data-info': (expanded ? 'Collapse ' : 'Expand ') + g.name + ' (' + memCount + ' tracks) · Right-click for group options / Delete group',
            onpointerdown: (e) => e.stopPropagation(),
            oncontextmenu: (e) => {
              e.preventDefault();
              e.stopPropagation();
              if (HX.groups && HX.groups.openMenu) HX.groups.openMenu(g, foldBtn);
            },
            onclick: (e) => {
              e.stopPropagation();
              if (!mxGroupsOnly) {
                mxGroupsOnly = true;
                mxExpandedGroups.clear();
                (HX.groups.list || []).forEach((og) => {
                  const ok = mxGroupKey(og);
                  if (ok && ok !== gk) mxExpandedGroups.add(ok);
                });
              } else if (mxExpandedGroups.has(gk)) {
                mxExpandedGroups.delete(gk);
                const selT = HX.track(S.ui.trackId);
                if (selT && HX.groups.ofMember && HX.groups.ofMember(selT) === g && HX.track(g.busId)) HX.select(g.busId);
              } else {
                mxExpandedGroups.add(gk);
              }
              render();
            },
          }, (expanded ? '▾' : '▸') + memCount);
          const sName = el.querySelector('.s-name');
          if (sName) sName.insertBefore(foldBtn, sName.firstChild);
        }
      }
      const gm = resolveGroupMeta(t);
      if (gm) {
        el.setAttribute('data-group-role', gm.role);
        if (el.style && el.style.setProperty) el.style.setProperty('--grp-c', gm.color);
        if (refs[t.id]) refs[t.id].groupKey = gm.key;
      }
      visTrackStrips.push({ el, gm });
      mxRow.append(el);
    });
    for (let idx = 0; idx < visTrackStrips.length; idx++) {
      const cur = visTrackStrips[idx];
      if (!cur.gm || cur.gm.role !== 'child') continue;
      const prev = idx > 0 ? visTrackStrips[idx - 1] : null;
      const next = idx + 1 < visTrackStrips.length ? visTrackStrips[idx + 1] : null;
      const samePrev = !!(prev && prev.gm && prev.gm.role === 'child' && prev.gm.key === cur.gm.key);
      const sameNext = !!(next && next.gm && next.gm.role === 'child' && next.gm.key === cur.gm.key);
      cur.el.classList.toggle('grp-child-first', !samePrev);
      cur.el.classList.toggle('grp-child-last', !sameNext);
    }
    /* a session with no tracks says how to add one where their strips would be (the bar's + Track sits under More) */
    if (!S.session.tracks.length) {
      mxRow.append(h('div.mx-empty', null,
        h('span', { role: 'status' }, 'No tracks yet. '),
        h('button.btn.hx-empty-add', { type: 'button', title: 'Add an audio track (⌘T)', onclick: () => HX.addTrack && HX.addTrack('audio') }, '+ Audio track'),
        h('span', null, ' (⌘T): its channel strip shows up here.')));
    }
    if (getEmulator() !== 'gb') {
      mxRow.append(h('div.mx-gap'));
      S.session.returns.forEach((t, i) => {
        if (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)) return;
        mxRow.append(strip(t, String.fromCharCode(65 + i), 'return', 'returns'));
      });
    }
    mxRow.append(h('div.mx-gap'));
    mxRow.append(strip(S.session.master, 'M', 'master'));
    root.append(filterInp, mxBar, mx);
    if (HX.bindToolbarOverflow) HX.bindToolbarOverflow(mxBar, { keepFirst: 1, label: 'More' });
    syncClearSolo();
    if (mxRO) { mxRO.disconnect(); mxRO = null; }
    /* Safari 15.6 has no container queries: this class stands in for `@container mxbar (max-width: 520px)` */
    const syncNarrowBar = () => {
      const bw = mxBar.clientWidth || 0;
      root.classList.toggle('mx-narrow-bar', bw > 0 && bw <= 520);
    };
    syncNarrowBar();
    raf(syncNarrowBar);
    if (typeof ResizeObserver !== 'undefined') {
      let mxRoPending = false;
      mxRO = new ResizeObserver((entries) => {
        syncNarrowBar();
        const cr = entries && entries[0] && entries[0].contentRect;
        if (cr) {
          if (!cr.width || !cr.height) return;                 // hidden: measured again when shown
          const same = cr.width === roW && cr.height === roH;
          roW = cr.width; roH = cr.height;
          if (same && !gridDirty) return;                      // shown again at the same size: the grid still fits
        }
        if (mxRoPending) return;
        mxRoPending = true;
        raf(() => {
          mxRoPending = false;
          /* hidden: nothing to measure (it would only force layouts and clear the sizes the next visit re-measures) */
          if (S.ui && S.ui.view && S.ui.view !== 'mixer') return;
          syncStripGrid(); syncFitWidth();
        });
      });
      mxRO.observe(mx);
    }
    root._syncFitWidth = syncFitWidth;
    root._reclampStripWidth = reclampStripWidth;
    syncStripGrid();
    raf(syncFitWidth);
    mx.addEventListener('scroll', () => {
      if ((mx.scrollTop || 0) > 0) userScrolledMx = true;
    }, { passive: true });
    mx.scrollLeft = sx;
    if (sy != null && hasAutoScrolled) {
      mx.scrollTop = sy;
    } else if (S.ui.view === 'mixer') {
      userScrolledMx = false;
      scrollToFaders(true);
      raf(() => { syncStripGrid(); scrollToFaders(false); hasAutoScrolled = true; });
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
      if (mixerEmuDirty && root) render();
      userScrolledMx = false;
      /* The scroll reset reads scrollTop, which forces a full layout of the newly shown view; it runs in the same
         frame's callback (before paint) instead, right after the strip grid is measured. */
      raf(() => { syncStripGridIfStale(); scrollToFaders(true); if (root && root._syncFitWidth) root._syncFitWidth(); hasAutoScrolled = true; });
    }
  });
  HX.on('theme', () => { if (S.ui.view === 'mixer') raf(syncStripGrid); });
  HX.on('emulator', () => {
    if (!root) return;
    if (S.ui && S.ui.view && S.ui.view !== 'mixer') {
      mixerEmuDirty = true;
      return;
    }
    userScrolledMx = false;
    render();
    scrollToFaders(true);
    raf(() => { syncStripGrid(); scrollToFaders(false); });
  });
  HX.on('scale', () => {
    if (!root) return;
    if (root._reclampStripWidth) root._reclampStripWidth();
    if (S.ui.view === 'mixer') raf(() => { syncStripGrid(); if (root._reclampStripWidth) root._reclampStripWidth(); });
  });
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
      let on = false, mark = null, target = -1, beforeEl = null;
      const peers = () => HX.$$('.strip[data-group="' + group + '"]', root);
      const move = (ev) => {
        if (!on && Math.abs(ev.clientX - x0) < 6) return;
        if (!on) { on = true; el.classList.add('dragging'); mark = h('div.mx-drop'); root.append(mark); }
        const ps = peers();
        if (!ps.length) return;
        target = ps.length;
        for (let i = 0; i < ps.length; i++) { const b = ps[i].getBoundingClientRect(); if (ev.clientX < b.left + b.width / 2) { target = i; break; } }
        beforeEl = ps[target] || null;                    // the strip the dragged one lands in front of (none: after the last one shown)
        const ref = ps[target] ? ps[target].getBoundingClientRect() : ps[ps.length - 1].getBoundingClientRect();
        const rr = root.getBoundingClientRect();
        mark.style.left = ((ps[target] ? ref.left : ref.right) - rr.left + root.scrollLeft - 1) + 'px';
      };
      const off = () => {
        removeEventListener('pointermove', move); removeEventListener('pointerup', up); removeEventListener('pointercancel', cancel);
        removeEventListener('keydown', esc, true);
        if (on) { el.classList.remove('dragging'); if (mark) mark.remove(); }
      };
      /* a cancelled pointer or Escape leaves the order alone (a cancelled drag used to move the strip) */
      const cancel = () => { off(); };
      const esc = (ev) => { if (ev && ev.key === 'Escape' && on) { ev.preventDefault(); ev.stopImmediatePropagation(); cancel(); } };
      const up = () => {
        off();
        if (!on || target < 0) return;
        /* The drop place is a strip on screen, not a position in the full track list. With a role filter on, or
           groups folded, the strips shown are only some of the tracks, and counting positions among them put the
           strip in the wrong place. So: find the track it was dropped in front of and insert before that one. */
        const arr = S.session[group] || [];
        if (arr.indexOf(t) < 0) return;
        const trackOf = (node) => (node ? arr.find((x) => refs[x.id] && refs[x.id].el === node) : null);
        const ids = arr.map((x) => x.id);
        const rest = ids.filter((id) => id !== t.id);
        let at;
        if (beforeEl) {
          const bt = trackOf(beforeEl);
          if (!bt || bt === t) return;                    // dropped on its own place
          at = rest.indexOf(bt.id);
        } else {
          const ps = peers();
          const lt = trackOf(ps[ps.length - 1]);
          if (!lt || lt === t) return;                    // already the last strip shown
          at = rest.indexOf(lt.id) + 1;
        }
        if (at < 0) return;
        rest.splice(at, 0, t.id);
        if (rest.every((id, i) => id === ids[i])) return;  // the same order: no change, no undo step
        const all = group === 'tracks' ? [...rest, ...S.session.returns.map((x) => x.id)] : [...S.session.tracks.map((x) => x.id), ...rest];
        HX.edit({ trackId: '*', param: 'order' }, all, 'Move ' + t.name);
      };
      addEventListener('pointermove', move); addEventListener('pointerup', up); addEventListener('pointercancel', cancel);
      addEventListener('keydown', esc, true);
    });
  }

  function strip(t, num, cls, group) {
    const r = {};
    const emu = getEmulator();
    const dispName = (t.isMaster && emu === 'ableton') ? 'Main' : t.name;
    const el = h('div.strip' + (cls ? '.' + cls : ''), {
      style: { '--c': t.color },
      'data-group': group || null,
      'data-emu': emu !== 'default' ? emu : null,
      role: 'group',
      'aria-label': dispName,
      onpointerdown: (e) => HX.selectPress(e, t.id),
      ondblclick: t.isMaster ? (e) => {
        if (e && e.target && e.target.closest && e.target.closest('.fader, .val, .knob, .xf-slider, button, input, select')) return;
        if (HX.openMasterDevices) HX.openMasterDevices();
      } : null,
    });
    r.el = el;
    r.emu = emu;
    r.chip = h('button.chip', { 'data-info': 'Track colour · click to choose', 'aria-label': 'Colour of ' + t.name, onclick: (e) => { e.stopPropagation(); colourPicker(t, r.chip); } });
    r.freezeBadge = !t.isMaster && !t.isReturn ? h('span.freeze-badge', { title: 'Frozen track', 'aria-label': 'Frozen', hidden: !t.frozen }, '❄') : null;
    r.nameSpan = h('span', { title: dispName });
    setStripName(r.nameSpan, dispName);
    if (t.isMaster && emu === 'logic') { setStripName(r.nameSpan, 'Stereo Out'); r.nameSpan.title = 'Stereo Out'; }
    const name = h('div.s-name', { 'data-mx-sec': 'name', 'data-info': dispName + (group ? ' · drag sideways to move' : '') },
      t.isMaster ? null : r.chip, r.nameSpan,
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
        HX.askAIForSelection && { label: '✦ Ask AI about ' + t.name + '…', run: () => HX.askAIForSelection({ kind: 'track', track: t }) },
        { sep: true },
        !t.isMaster && { label: 'Rename Track', kbd: '⌘R', run: async () => {
          const next = typeof HX.promptDialog === 'function'
            ? await HX.promptDialog({ title: 'Rename Track', label: 'New track name:', value: t.name, confirmLabel: 'Rename' })
            : null;
          if (next && next.trim()) HX.edit({ trackId: t.id, param: 'name' }, next.trim(), 'Rename ' + t.name);
        } },
        { label: 'Add Plug-in / Device…', run: () => { const app = HX.$('#app'); if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom(); if (HX.openDevicePicker) HX.openDevicePicker(t, name); } },
        { sep: true },
        { label: 'Reset Volume to 0.0 dB', run: () => HX.edit({ trackId: t.id, param: 'fader' }, 0, t.name + ' volume 0.0 dB') },
        !t.isMaster && { label: 'Reset Pan to Center', run: () => HX.edit({ trackId: t.id, param: 'pan' }, 0, t.name + ' pan C') },
        HX.gainStaging && { label: 'Gain Staging & Headroom…', kbd: '⌥⇧W', run: () => HX.gainStaging.open() },
        HX.sendMatrix && { label: 'Send & Sidechain Matrix…', kbd: '⌥⇧Y', run: () => HX.sendMatrix.open() },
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
    el.addEventListener('dblclick', (e) => {
      if (e.target && e.target.closest && e.target.closest('button, input, select, .fader, .knob, .tog, .ins')) return;
      HX.select(t.id);
      const app = typeof document !== 'undefined' ? document.getElementById('app') : null;
      if (app && app.classList.contains('bottom-min') && typeof HX.toggleBottom === 'function') HX.toggleBottom();
      S.ui.bottom = 'devices';
      HX.emit('bottom');
    });
    bindReorder(name, el, t, group);
    // inserts: flexes to fill available space above Sends/Pan with dynamic paging
    const ins = h('div.s-sec.s-ins', { 'data-mx-sec': 'inserts' });
    r.ins = ins;
    fillInserts(ins, t, currentInsSlots);
    el.append(ins);
    // sends + pan (fixed-position block pinned right above the fader across all strips)
    const sp = h('div.s-sec.s-sends', { 'data-mx-sec': 'sends' });
    r.sends = [];
    const isStreamBusRet = (ret) => !!(ret && (
      (HX.streamOut && typeof HX.streamOut.isStreamBus === 'function' && HX.streamOut.isStreamBus(ret))
      || (!ret.isMaster && (ret.isStream || ((ret.isReturn || ret.kind === 'bus') && /^Stream( \d+)?$/i.test(String(ret.name || '').trim()))))
    ));
    const allReturns = (S.session && Array.isArray(S.session.returns)) ? S.session.returns : [];
    const streamBuses = allReturns.filter(isStreamBusRet);
    const streamBusIds = new Set(streamBuses.map((b) => b.id).filter(Boolean));
    const sessionReturns = allReturns.filter((ret) => !isStreamBusRet(ret));
    const buildSendRow = (s, letter, retBus) => {
      const lbls = formatSendLabels(s ? s.name : retBus.name, letter);
      const isVirtual = !s;
      const sendName = s ? s.name : retBus.name;
      const k = knob(isVirtual ? '.virtual' : '', 'Send to ' + lbls.clean + ' · drag or arrows (Shift = fine), double-click / Home = off');
      k.setAttribute('role', 'slider');
      k.setAttribute('tabindex', '0');
      k.setAttribute('aria-label', t.name + ' send to ' + lbls.clean);
      k.setAttribute('aria-valuemin', '-193');
      k.setAttribute('aria-valuemax', '6');
      k.setAttribute('aria-valuenow', String(isVirtual ? -193 : s.db));
      k.setAttribute('aria-valuetext', isVirtual ? '-∞ dB' : (HX.fmtDb(s.db) + ' dB'));
      const vNum = h('span.sv-num', null, isVirtual ? '-∞' : HX.fmtDb(s.db));
      const vUnit = h('span.sv-u', null, isVirtual ? '' : ' dB');
      const v = h('span.mono.sv', null, vNum, vUnit);
      const setSendValText = (db) => {
        if (db <= -192) { vNum.textContent = '-∞'; vUnit.textContent = ''; }
        else { vNum.textContent = HX.fmtDb(db); vUnit.textContent = ' dB'; }
      };
      let activeSend = s || null;
      let addingPromise = null;
      const ensureRealSend = async (targetDb, wantPost) => {
        if (activeSend) return activeSend;
        if (addingPromise) return addingPromise;
        const nextIdx = t.sends.reduce((m, x) => Math.max(m, Number(x.index) || 0), -1) + 1;
        const post = wantPost !== false;
        const placeholder = { index: nextIdx, name: retBus.name, targetId: retBus.id, db: targetDb, postFader: post };
        t.sends.push(placeholder);
        activeSend = placeholder;
        k.classList.remove('virtual');
        rowTop.classList.remove('unassigned');
        rowBot.classList.remove('unassigned');
        if (HX.mcp && HX.mcp.connected && t.real && retBus.real && (!HX.mcp.has || HX.mcp.has('track_add_send'))) {
          addingPromise = HX.mcp.call('track_add_send', { id: t.id, targetId: retBus.id, db: targetDb, postFader: post, enabled: true })
            .then((res) => {
              if (res && typeof res.sendIndex === 'number') placeholder.index = res.sendIndex;
              else if (res && typeof res.index === 'number') placeholder.index = res.index;
              if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(t.id, 180);
              return placeholder;
            })
            .catch((err) => {
              const i = t.sends.indexOf(placeholder);
              if (i >= 0) t.sends.splice(i, 1);
              activeSend = null;
              k.classList.add('virtual');
              rowTop.classList.add('unassigned');
              rowBot.classList.add('unassigned');
              HX.toast && HX.toast('Could not add send to ' + lbls.clean + ': ' + err.message, 3200);
              return null;
            })
            .finally(() => { addingPromise = null; });
          return addingPromise;
        }
        return placeholder;
      };
      const pos = h('button.send-pos' + ((activeSend && activeSend.postFader === false) ? '.pre' : ''), {
        'aria-pressed': String(!!(activeSend && activeSend.postFader === false)),
        'aria-label': 'Send to ' + lbls.clean + ': ' + ((activeSend && activeSend.postFader === false) ? 'pre-fader' : 'post-fader'),
        'data-info': 'Pre / post fader send to ' + lbls.clean + ' · click to toggle',
        onclick: async (e) => {
          e.stopPropagation();
          if (!activeSend && retBus) {
            const created = await ensureRealSend(-193, false);
            if (created) sync(t);
            return;
          }
          const cur = t.sends.find((x) => x.index === activeSend.index);
          const nextPost = !(cur && cur.postFader !== false);
          HX.edit({ trackId: t.id, param: 'sendPos', key: activeSend.index }, nextPost, t.name + ' → ' + sendName + (nextPost ? ' post-fader' : ' pre-fader'));
        },
      }, (activeSend && activeSend.postFader === false) ? 'Pre' : 'Post');
      const lblEl = h('span.label.send-lbl', { title: lbls.full },
        h('span.sl-tiny', null, lbls.tiny),
        h('span.sl-short', null, lbls.short),
        h('span.sl-full', null, lbls.full));
      const rowTop = h('div.sendrow.send-top.send-one' + (isVirtual ? '.unassigned' : ''), null, lblEl, pos, k, v);
      const rowBot = rowTop;
      if (activeSend) {
        HX.bindDrag(k, () => ({ trackId: t.id, param: 'send', key: activeSend.index }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.005, reset: -193, label: (o, val) => t.name + ' → ' + lbls.clean + ' ' + HX.fmtDb(val) + ' dB' });
      } else if (retBus) {
        /* Unassigned return slot: dragging up lazily creates the send in the engine and adjusts it seamlessly */
        k._set(0);
        k.addEventListener('pointerdown', (e) => {
          if (e.button !== 0) return;
          e.preventDefault(); e.stopPropagation();
          const y0 = e.clientY;
          const startPos = activeSend ? HX.dbToPos(activeSend.db) : 0;
          let curDb = activeSend ? activeSend.db : -193;
          let moved = false;
          const onMove = (ev) => {
            const p = HX.clamp(startPos + (y0 - ev.clientY) * (ev.shiftKey ? 0.0015 : 0.005), 0, 1);
            const db = Math.round(HX.posToDb(p) * 10) / 10;
            if (Math.abs(db - curDb) < 0.05) return;
            moved = true; curDb = db;
            k._set(p);
            setSendValText(db);
            if (activeSend) {
              HX.live({ trackId: t.id, param: 'send', key: activeSend.index }, db);
            } else if (db > -190) {
              ensureRealSend(db, true);
            }
          };
          const hadSend = !!activeSend;
          const offSend = () => {
            removeEventListener('pointermove', onMove);
            removeEventListener('pointerup', onUp);
            removeEventListener('pointercancel', onCancel);
          };
          /* a cancelled pointer does not keep the level: the knob goes back to where the drag started, and a send
             this drag created is turned back down to off (it used to be kept, with an undo step, as if released) */
          const onCancel = async () => {
            offSend();
            if (!moved) return;
            const backDb = hadSend ? Math.round(HX.posToDb(startPos) * 10) / 10 : -193;
            k._set(startPos);
            setSendValText(backDb);
            if (addingPromise) { try { await addingPromise; } catch (_) {} }
            if (activeSend) {
              activeSend.db = backDb;
              HX.live({ trackId: t.id, param: 'send', key: activeSend.index }, backDb);
            }
          };
          const onUp = async () => {
            offSend();
            if (!moved) return;
            if (!activeSend && curDb > -190) await ensureRealSend(curDb, true);
            if (activeSend) {
              HX.edit({ trackId: t.id, param: 'send', key: activeSend.index, before: -193 }, curDb, t.name + ' → ' + lbls.clean + ' ' + HX.fmtDb(curDb) + ' dB');
            }
          };
          addEventListener('pointermove', onMove);
          addEventListener('pointerup', onUp);
          addEventListener('pointercancel', onCancel);
        });
        k.addEventListener('dblclick', (e) => {
          e.stopPropagation();
          if (activeSend) HX.edit({ trackId: t.id, param: 'send', key: activeSend.index }, -193, t.name + ' → ' + lbls.clean + ' off');
        });
      }
      k.addEventListener('keydown', async (e) => {
        const key = e && e.key;
        if (!['ArrowUp', 'ArrowRight', 'ArrowDown', 'ArrowLeft', 'PageUp', 'PageDown', 'Home', 'End', 'Delete', 'Backspace'].includes(key)) return;
        e.preventDefault(); e.stopPropagation();
        const curSend = activeSend ? (t.sends.find((x) => x.index === activeSend.index) || activeSend) : null;
        const curDb = curSend && Number.isFinite(curSend.db) ? curSend.db : -193;
        const step = e.shiftKey ? 0.1 : (key === 'PageUp' || key === 'PageDown' ? 6 : 1);
        let nextDb = curDb;
        if (key === 'Home' || key === 'Delete' || key === 'Backspace' || key === 'End') nextDb = -193;
        else if (key === 'ArrowUp' || key === 'ArrowRight' || key === 'PageUp') nextDb = curDb <= -70 ? -48 : Math.min(6, Math.round((curDb + step) * 10) / 10);
        else nextDb = curDb <= -60 ? -193 : Math.round((curDb - step) * 10) / 10;
        if (!activeSend && retBus && nextDb > -190) {
          await ensureRealSend(nextDb, true);
        }
        if (activeSend) {
          HX.edit({ trackId: t.id, param: 'send', key: activeSend.index }, nextDb, t.name + ' → ' + lbls.clean + (nextDb <= -192 ? ' off' : (' ' + HX.fmtDb(nextDb) + ' dB')));
        }
      });
      sp.append(rowTop);
      r.sends.push({ k, v, setSendValText, pos, rowTop, rowBot, get index() { return activeSend ? activeSend.index : null; }, retId: retBus ? retBus.id : null, retName: retBus ? retBus.name : (s ? s.name : '') });
    };
    const visibleSends = (t.sends || []).filter((s) => {
      if (HX.isInternalSidechainSend && HX.isInternalSidechainSend(s, sessionReturns)) return false;
      if (!t.isMaster && !t.isReturn && streamBuses.length) {
        if (s.targetId && streamBusIds.has(s.targetId)) return false;
        const tName = String((s.targetRouteName != null ? s.targetRouteName : s.name) || '').trim();
        if (/^Stream( \d+)?$/i.test(tName)) return false;
      }
      return true;
    });
    /* Regular tracks send to all Return buses; Return tracks can send to OTHER Return buses (never self, preventing feedback) */
    const sendTargets = !t.isMaster
      ? (t.isReturn ? sessionReturns.filter((ret) => ret && ret.id !== t.id) : sessionReturns)
      : [];
    /* A new song has no returns yet: Reverb and Delay are offered on every strip, and the other one stays on offer after
       the first is made. A song with returns of its own is left alone. */
    const returnNames = sessionReturns.map((r) => String((r && r.name) || '').trim().toLowerCase());
    const offerReturns = !t.isMaster && !t.isReturn && (sendTargets.length
      ? returnNames.length < 2 && returnNames.every((n) => n === 'reverb' || n === 'delay')
      : !visibleSends.length);
    if (!t.isMaster && sendTargets.length) {
      const used = new Set();
      sendTargets.forEach((ret) => {
        const ri = sessionReturns.indexOf(ret);
        const letter = String.fromCharCode(65 + (ri >= 0 ? ri : 0));
        const retNorm = String(ret.name || '').trim().toLowerCase();
        const match = visibleSends.find((s) => !used.has(s.index) && (
          (s.targetId && s.targetId === ret.id) ||
          String(s.name || '').trim().toLowerCase() === retNorm ||
          String(s.name || '').trim().toLowerCase().endsWith(retNorm) ||
          retNorm.endsWith(String(s.name || '').trim().toLowerCase())
        ));
        if (match) used.add(match.index);
        buildSendRow(match || null, letter, ret);
      });
      visibleSends.forEach((s, si) => {
        if (!used.has(s.index)) buildSendRow(s, String.fromCharCode(65 + sessionReturns.length + si), null);
      });
    } else if (visibleSends.length) {
      visibleSends.forEach((s, si) => buildSendRow(s, String.fromCharCode(65 + si), null));
    }
    if (offerReturns) {
      // Dragging either knob (or pressing ArrowUp / clicking Post) lazily creates the Return bus + plugin + send.
      const defaultVirtualReturns = [
        /* set = its controls: a return carries only the effect (Blend / Dry-Wet all the way up), the delay follows the tempo */
        { letter: 'A', name: 'Reverb', pluginName: 'ACE Reverb', lv2Uri: 'lv2:urn:ardour:a-reverb', set: { 4: 1 }, color: '#4db6ac' },
        { letter: 'B', name: 'Delay', pluginName: 'ACE Delay', lv2Uri: 'lv2:urn:ardour:a-delay', set: { 7: 100, 4: 1 }, color: '#7986cb' },
      ];
      HX._creatingDefaultReturnBus = HX._creatingDefaultReturnBus || {};
      /* a return and a send are no steps of the engine's undo list: js/engine_job.js makes one step of them */
      const reread = async () => {
        if (typeof HX.reloadKeepingHistory === 'function') await HX.reloadKeepingHistory();
        else if (typeof HX.loadFromEngine === 'function') await HX.loadFromEngine();
      };
      const ensureDefaultReturnBus = async (spec, targetDb) => {
        const key = spec.name.toLowerCase();
        if (HX._creatingDefaultReturnBus[key]) return HX._creatingDefaultReturnBus[key];
        const work = (async () => {
          const curRets = (S.session && Array.isArray(S.session.returns)) ? S.session.returns : [];
          let found = curRets.find((rt) => rt && String(rt.name || '').trim().toLowerCase() === key);
          let createdBus = false;
          if (HX.mcp && HX.mcp.connected && typeof HX.mcp.call === 'function') {
            const theReturn = () => ((S.session && Array.isArray(S.session.returns)) ? S.session.returns : [])
              .find((rt) => rt && String(rt.name || '').trim().toLowerCase() === key);
            let sentOk = false;
            /* E is the job the undo list remembers, or the engine itself when it can't undo */
            const put = async (E) => {
              if (HX.preserveHistoryWindow) HX.preserveHistoryWindow(6000);
              found = theReturn();
              if (!found) {
                await E.call('buses_add', { type: 'audio', count: 1, name: spec.name, inputChannels: 2, outputChannels: 2 });
                createdBus = true;
                await reread();
                found = theReturn();
                if (found) {
                  if (E.tracks) E.tracks.push(String(found.id));   // one Undo takes the return away, and the send with it
                  try {
                    const fx = await E.call('plugin_add_by_plugin_id', { id: found.id, pluginId: spec.lv2Uri });
                    for (const c of Object.keys(spec.set)) {
                      await E.call('plugin_set_parameter_by_control_value', { id: found.id, pluginIndex: (fx && fx.pluginIndex) || 0, controlId: Number(c), value: spec.set[c] });
                    }
                  } catch (e) {
                    if (HX.log) HX.log('err', spec.pluginName + ' · ' + (e && e.message ? e.message : e));
                  }
                }
              }
              if (found && t.real && found.real && (!HX.mcp.has || HX.mcp.has('track_add_send'))) {
                await E.call('track_add_send', { id: t.id, targetId: found.id, db: targetDb, postFader: true, enabled: true });
                sentOk = true;
              }
            };
            try {
              await (HX.serial || ((fn) => fn()))(async () => {
                const job = !theReturn() && HX.engineJob ? await HX.engineJob.begin() : null;
                if (!job) { await put(HX.mcp); await reread(); return; }
                try { await put(job); } catch (e) { await job.drop(); throw e; }
                await job.finish(t.name + ' → ' + spec.name + ' ' + HX.fmtDb(targetDb) + ' dB (new return)', { redo: put });
              });
              if (sentOk) {
                HX.toast && HX.toast((createdBus ? ('Created ' + spec.name + ' return & sent ') : ('Sent ')) + t.name + ' (' + HX.fmtDb(targetDb) + ' dB)', 2600);
              } else if (createdBus) {
                HX.toast && HX.toast('Created ' + spec.name + ' return bus', 2400);
              }
            } catch (err) {
              HX.toast && HX.toast('Could not add ' + spec.name + ' send: ' + (err && err.message ? err.message : err), 3200);
            }
          } else if (S.session) {
            if (!Array.isArray(S.session.returns)) S.session.returns = [];
            if (!found) {
              found = {
                id: 'ret_' + key + '_' + Date.now(),
                name: spec.name,
                color: spec.color,
                kind: 'bus',
                isReturn: true,
                faderDb: -3.0,
                pan: 0,
                mute: false,
                solo: false,
                arm: false,
                devices: [{ id: 'dev_' + key, name: spec.pluginName, enabled: true, params: [] }],
                sends: [],
                clips: [],
                meter: { l: -60, r: -60, peakL: -60, peakR: -60 },
              };
              createdBus = true;
            }
            if (!Array.isArray(t.sends)) t.sends = [];
            const nextIdx = t.sends.reduce((m, x) => Math.max(m, Number(x.index) || 0), -1) + 1;
            const send = { index: nextIdx, name: found.name, targetId: found.id, db: targetDb, postFader: true };
            const rets = S.session.returns;
            const drop = (list, x) => { const i = list.indexOf(x); if (i >= 0) list.splice(i, 1); };
            const put = () => { if (createdBus) rets.push(found); t.sends.push(send); HX.emit && HX.emit('session'); };
            const take = () => { drop(t.sends, send); if (createdBus) drop(rets, found); HX.emit && HX.emit('session'); };
            if (HX.commitUndoable) await HX.commitUndoable(t.name + ' → ' + spec.name + ' ' + HX.fmtDb(targetDb) + ' dB (new return)', put, take);
            else put();
            HX.toast && HX.toast((createdBus ? ('Created ' + spec.name + ' return & sent ') : ('Sent ')) + t.name + ' (' + HX.fmtDb(targetDb) + ' dB)', 2400);
          }
        })();
        HX._creatingDefaultReturnBus[key] = work;
        try { return await work; } finally { delete HX._creatingDefaultReturnBus[key]; }
      };
      defaultVirtualReturns.filter((spec) => !returnNames.includes(spec.name.toLowerCase())).forEach((spec, i) => {
        if (returnNames.length) spec.letter = String.fromCharCode(65 + returnNames.length + i);
        const lbls = formatSendLabels(spec.name, spec.letter);
        const k = knob('.virtual', 'Send to ' + spec.name + ' · drag up to create ' + spec.name + ' return bus & send');
        k.setAttribute('role', 'slider');
        k.setAttribute('tabindex', '0');
        k.setAttribute('aria-label', t.name + ' send to ' + spec.name);
        k.setAttribute('aria-valuemin', '-193');
        k.setAttribute('aria-valuemax', '6');
        k.setAttribute('aria-valuenow', '-193');
        k.setAttribute('aria-valuetext', '-∞ dB');
        k._set(0);
        const vNum = h('span.sv-num', null, '-∞');
        const vUnit = h('span.sv-u', null, '');
        const v = h('span.mono.sv', null, vNum, vUnit);
        const pos = h('button.send-pos', {
          type: 'button',
          'aria-pressed': 'false',
          'aria-label': 'Create ' + spec.name + ' return bus',
          title: 'Post-fader send to ' + spec.name + ' · click to create bus',
          onclick: (e) => { e.stopPropagation(); ensureDefaultReturnBus(spec, -12.0); },
        }, 'Post');
        const lblEl = h('span.label.send-lbl', { title: lbls.full },
          h('span.sl-tiny', null, lbls.tiny),
          h('span.sl-short', null, lbls.short),
          h('span.sl-full', null, lbls.full));
        const rowTop = h('div.sendrow.send-top.send-one.unassigned', null, lblEl, pos, k, v);
        k.addEventListener('pointerdown', (e) => {
          if (e.button !== 0) return;
          e.preventDefault(); e.stopPropagation();
          const y0 = e.clientY;
          let curDb = -193;
          let moved = false;
          const cleanup = () => {
            window.removeEventListener('pointermove', onMove);
            window.removeEventListener('pointerup', onUp);
            window.removeEventListener('pointercancel', onCancel);
          };
          const onMove = (ev) => {
            const dy = y0 - ev.clientY;
            if (Math.abs(dy) > 3) moved = true;
            const p = Math.max(0, Math.min(1, dy * (ev.shiftKey ? 0.0015 : 0.005)));
            curDb = p <= 0.005 ? -193 : Math.round(HX.posToDb(p) * 10) / 10;
            k._set(p);
            k.setAttribute('aria-valuenow', String(curDb));
            k.setAttribute('aria-valuetext', curDb <= -192 ? '-∞ dB' : (HX.fmtDb(curDb) + ' dB'));
            if (curDb <= -192) { vNum.textContent = '-∞'; vUnit.textContent = ''; }
            else { vNum.textContent = HX.fmtDb(curDb); vUnit.textContent = ' dB'; }
          };
          const onUp = () => {
            cleanup();
            if (moved && curDb > -192) ensureDefaultReturnBus(spec, curDb);
          };
          const onCancel = () => {
            cleanup();
            k._set(0);
            k.setAttribute('aria-valuenow', '-193');
            vNum.textContent = '-∞'; vUnit.textContent = '';
          };
          window.addEventListener('pointermove', onMove);
          window.addEventListener('pointerup', onUp);
          window.addEventListener('pointercancel', onCancel);
        });
        k.addEventListener('keydown', (e) => {
          if (e.key === 'ArrowUp' || e.key === 'ArrowRight' || e.key === 'PageUp') {
            e.preventDefault(); e.stopPropagation();
            ensureDefaultReturnBus(spec, -12.0);
          }
        });
        sp.append(rowTop);
      });
    } else if (t.isMaster || (!sendTargets.length && !visibleSends.length)) {
      const none = t.isMaster ? 'Stereo out' : t.isReturn ? 'Post fader' : 'No sends';
      const baseOutLbl = t.isMaster ? 'Out 1/2' : '—';
      const dispOutLbl = (t.isMaster && getEmulator() === 'logic') ? 'Stereo Out' : baseOutLbl;
      sp.append(h('div.sendrow', { style: { height: '20px' } }, h('span.label', { title: none }, dispOutLbl)));
    }
    // PT-style Mix Window compact I/O + Automation Mode section (visible only under data-emulator="pt")
    // Placed inside .s-sends right before .s-pan so PT-style order is authentic: Inserts -> Sends -> I/O -> Auto -> Pan -> Buttons -> Fader
    const ptRetShort = t.isReturn ? (/reverb/i.test(t.name || '') ? 'Rev' : /delay/i.test(t.name || '') ? 'Dly' : String(t.name || 'Aux').slice(0, 5)) : '';
    const ptInLbl = t.isMaster ? 'Bus 1-2' : (t.isReturn ? 'Bus ' + ptRetShort : (t.kind === 'midi' ? 'MIDI All' : 'In 1-2'));
    const ptOutLbl = 'Out 1-2';
    const ptAutoLbl = String((t.autoMode || 'read')).toLowerCase();
    const ptIoSec = h('div.pt-strip-io', { 'data-mx-sec': 'pt-io', 'aria-label': t.name + ' PT-style I/O and Automation' },
      !t.isMaster ? h('div.pt-io-row', { title: 'Input: ' + ptInLbl }, h('span.pt-io-k', null, 'I'), h('span.pt-io-v', null, ptInLbl)) : h('div.pt-io-row.pt-io-ph', { 'aria-hidden': 'true' }, h('span.pt-io-k', null, 'I'), h('span.pt-io-v', null, '')),
      h('div.pt-io-row', { title: 'Output: ' + ptOutLbl }, h('span.pt-io-k', null, 'O'), h('span.pt-io-v', null, ptOutLbl)),
      h('div.pt-auto-pill', { title: 'Automation Mode: ' + ptAutoLbl }, ptAutoLbl)
    );
    sp.append(ptIoSec);
    /* PT Mix: the Master Fader has no input or pan, so blank placeholders keep its Output/automation rows on the channel I/O baseline */
    if (t.isMaster) sp.append(h('div.s-pan.pt-master-pan-ph', { 'aria-hidden': 'true' }));
    if (!t.isMaster) {
      const isSplit = t.panMode === 'split';
      r.panModeBtn = h('button.pan-mode-btn' + (isSplit ? '.on' : ''), {
        type: 'button',
        'aria-pressed': String(isSplit),
        'aria-label': t.name + ' stereo pan mode (' + (isSplit ? 'Split L/R' : 'Stereo') + ')',
        'data-info': 'Toggle Stereo / Split L-R pan mode for ' + t.name,
        onclick: (e) => {
          e.stopPropagation();
          const nextMode = t.panMode === 'split' ? 'stereo' : 'split';
          HX.edit({ trackId: t.id, param: 'panMode' }, nextMode, t.name + ' pan mode ' + (nextMode === 'split' ? 'Split L/R' : 'Stereo'));
        },
      }, isSplit ? 'L/R' : 'Pan');

      r.pan = knob('.bi', 'Pan · drag or arrows (Shift = fine), double-click / Home = centre');
      r.pan.setAttribute('role', 'slider');
      r.pan.setAttribute('tabindex', '0');
      r.pan.setAttribute('aria-label', t.name + ' pan');
      r.pan.setAttribute('aria-valuemin', '-1');
      r.pan.setAttribute('aria-valuemax', '1');
      r.pan.setAttribute('aria-valuenow', String(t.pan || 0));
      r.pan.setAttribute('aria-valuetext', HX.fmtPan(t.pan || 0));
      r.pan.addEventListener('keydown', (e) => {
        const key = e && e.key;
        if (!['ArrowUp', 'ArrowRight', 'ArrowDown', 'ArrowLeft', 'Home', 'Delete', 'Backspace'].includes(key)) return;
        e.preventDefault(); e.stopPropagation();
        const cur = Number.isFinite(t.pan) ? t.pan : 0;
        const step = e.shiftKey ? 0.01 : 0.05;
        let next = cur;
        if (key === 'Home' || key === 'Delete' || key === 'Backspace') next = 0;
        else if (key === 'ArrowUp' || key === 'ArrowRight') next = HX.clamp(Math.round((cur + step) * 100) / 100, -1, 1);
        else next = HX.clamp(Math.round((cur - step) * 100) / 100, -1, 1);
        HX.edit({ trackId: t.id, param: 'pan' }, next, t.name + ' pan ' + HX.fmtPan(next));
      });
      r.panV = h('span.mono.sv');
      HX.bindDrag(r.pan, () => ({ trackId: t.id, param: 'pan' }), { min: -1, max: 1, sens: 0.01, step: 0.02, reset: 0, label: (o, v) => t.name + ' pan ' + HX.fmtPan(v) });

      r.panWidth = knob('.pan-width', 'Stereo width · 0% mono to 200% wide · double-click = 100%');
      r.panWidth.setAttribute('role', 'slider');
      r.panWidth.setAttribute('tabindex', '0');
      r.panWidth.setAttribute('aria-label', t.name + ' stereo width');
      r.panWidth.setAttribute('aria-valuemin', '0');
      r.panWidth.setAttribute('aria-valuemax', '2');
      r.panWidth.setAttribute('aria-valuenow', String(Number.isFinite(t.panWidth) ? t.panWidth : 1));
      r.panWidthV = h('span.mono.sv');
      HX.bindDrag(r.panWidth, () => ({ trackId: t.id, param: 'panWidth' }), { min: 0, max: 2, sens: 0.01, step: 0.02, reset: 1, label: (o, v) => t.name + ' width ' + Math.round(v * 100) + '%' });

      r.panL = knob('.bi.pan-l', 'Split Pan Left channel · double-click = hard left');
      r.panL.setAttribute('role', 'slider');
      r.panL.setAttribute('tabindex', '0');
      r.panL.setAttribute('aria-label', t.name + ' left channel pan');
      HX.bindDrag(r.panL, () => ({ trackId: t.id, param: 'panL' }), { min: -1, max: 1, sens: 0.01, step: 0.02, reset: -1, label: (o, v) => t.name + ' pan L ' + HX.fmtPan(v) });
      r.panR = knob('.bi.pan-r', 'Split Pan Right channel · double-click = hard right');
      r.panR.setAttribute('role', 'slider');
      r.panR.setAttribute('tabindex', '0');
      r.panR.setAttribute('aria-label', t.name + ' right channel pan');
      HX.bindDrag(r.panR, () => ({ trackId: t.id, param: 'panR' }), { min: -1, max: 1, sens: 0.01, step: 0.02, reset: 1, label: (o, v) => t.name + ' pan R ' + HX.fmtPan(v) });
      r.panSplitV = h('span.mono.sv');

      r.panStereoRow = h('div.sendrow.pan-stereo-row', { hidden: isSplit }, r.panModeBtn, r.pan, r.panV);
      r.panStereoValRow = h('div.sendrow.pan-stereo-val', { hidden: isSplit }, h('span.label', { title: 'Stereo Width' }, 'W'), r.panWidth, r.panWidthV);
      r.panSplitRow = h('div.sendrow.pan-split-row', { hidden: !isSplit },
        h('button.pan-mode-btn.on', {
          type: 'button',
          'aria-label': 'Switch ' + t.name + ' to Stereo pan mode',
          onclick: (e) => { e.stopPropagation(); HX.edit({ trackId: t.id, param: 'panMode' }, 'stereo', t.name + ' pan mode Stereo'); },
        }, 'L/R'),
        r.panL, r.panR);
      r.panSplitValRow = h('div.sendrow.pan-split-val', { hidden: !isSplit }, h('span'), r.panSplitV);
      sp.append(h('div.s-pan', { 'data-mx-sec': 'pan' }, r.panStereoRow, r.panStereoValRow, r.panSplitRow, r.panSplitValRow));
    }
    el.append(sp);
    // I-O routing section (Ableton Live 12 style, shown when I-O toggle is active)
    if (HX.ioRouting && !t.isMaster) {
      const ioSec = HX.ioRouting.renderSection(t);
      if (ioSec) {
        if (ioSec.setAttribute) ioSec.setAttribute('data-mx-sec', 'io');
        el.append(ioSec);
      }
    } else if (t.isMaster && HX.cueMon && typeof HX.cueMon.renderMasterSection === 'function') {
      r.cueSec = HX.cueMon.renderMasterSection(t);
      if (r.cueSec) {
        if (r.cueSec.setAttribute) r.cueSec.setAttribute('data-mx-sec', 'io');
        el.append(r.cueSec);
      }
    }
    // fader + meter
    const scale = h('div.scale');
    [6, 0, -6, -12, -24, -48].forEach((d) => scale.append(h('span', { style: { top: (100 - HX.dbToPos(d) * 100).toFixed(2) + '%' } }, d > 0 ? '+' + d : String(d))));
    const faderScale = h('div.fader-scale', { 'aria-hidden': 'true', style: { pointerEvents: 'none' } });
    [6, 0, -6, -12, -24, -48].forEach((db) => {
      faderScale.append(h('span.fs-tick' + (db === 0 ? '.unity' : ''), {
        'data-db': String(db),
        style: { top: ((1 - HX.dbToPos(db)) * 100).toFixed(1) + '%' },
      }));
    });
    r.cap = h('div.cap');
    r.ghost = h('div.ghost');
    r.fader = h('div.fader', {
      role: 'slider',
      tabindex: '0',
      'aria-label': t.name + ' volume',
      'aria-valuemin': '-60',
      'aria-valuemax': '6',
      'aria-valuenow': String(Number.isFinite(t.faderDb) ? t.faderDb : 0),
      'aria-valuetext': HX.fmtDb(Number.isFinite(t.faderDb) ? t.faderDb : 0) + ' dB',
      'data-info': t.name + ' volume · drag or arrows (Shift = 0.1 dB fine), double-click / Home = 0 dB',
    }, h('div.track'), r.ghost, r.cap);
    r.fader.addEventListener('keydown', (e) => {
      const key = e && e.key;
      if (!['ArrowUp', 'ArrowRight', 'ArrowDown', 'ArrowLeft', 'PageUp', 'PageDown', 'Home', 'End', 'Delete', 'Backspace'].includes(key)) return;
      e.preventDefault(); e.stopPropagation();
      const cur = Number.isFinite(t.faderDb) ? t.faderDb : 0;
      const step = e.shiftKey ? 0.1 : (key === 'PageUp' || key === 'PageDown' ? 6 : 1);
      let next = cur;
      if (key === 'Home' || key === 'Delete' || key === 'Backspace') next = 0;
      else if (key === 'End') next = -193;
      else if (key === 'ArrowUp' || key === 'ArrowRight' || key === 'PageUp') next = cur <= -70 ? -60 : Math.min(6, Math.round((cur + step) * 10) / 10);
      else next = cur <= -60 ? -193 : Math.round((cur - step) * 10) / 10;
      HX.edit({ trackId: t.id, param: 'fader' }, next, t.name + ' volume ' + HX.fmtDb(next) + ' dB');
    });
    r.meter = h('canvas.meter');
    // Track buttons (M / S / Arm / Freeze) and Crossfader A/B placed cleanly at the bottom below the fader/meter
    const btnRow = h('div.s-foot-btns');
    let xfRow = null;
    if (!t.isMaster) {
      const muteClick = (e) => { e && e.stopPropagation && e.stopPropagation(); HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (t.mute ? 'Unmute ' : 'Mute ') + t.name); };
      const soloClick = (e) => { e && e.stopPropagation && e.stopPropagation(); HX.soloTrack(t, !!(e && e.altKey)); };
      const armClick = (e) => { e && e.stopPropagation && e.stopPropagation(); HX.edit({ trackId: t.id, param: 'arm' }, !t.arm, (t.arm ? 'Disarm ' : 'Arm ') + t.name); };
      const frzClick = (e) => { e && e.stopPropagation && e.stopPropagation(); HX.toggleFreeze(t); };
      if (emu === 'ableton') {
        r.m = h('button.tog.m.emu-abl-act', { type: 'button', onclick: muteClick, 'data-info': 'Track Activator (Mute ' + t.name + ')', 'aria-label': 'Mute ' + t.name }, String(num));
        r.s = h('button.tog.s', { type: 'button', onclick: soloClick, 'data-info': 'Solo · Alt-click for exclusive solo', 'aria-label': 'Solo ' + t.name }, 'S');
        btnRow.append(r.m, r.s);
        if (!t.isReturn) {
          r.r = h('button.tog.r', { type: 'button', onclick: armClick, 'data-info': 'Record arm', 'aria-label': 'Record arm ' + t.name }, '●');
          r.frz = h('button.tog.frz', { type: 'button', onclick: frzClick, 'data-info': 'Freeze / unfreeze track', 'aria-label': (t.frozen ? 'Unfreeze ' : 'Freeze ') + t.name, 'aria-pressed': String(!!t.frozen) }, '❄');
          btnRow.append(r.r, r.frz);
        }
      } else if (emu === 'logic') {
        r.m = h('button.tog.m.emu-logic-m', { type: 'button', onclick: muteClick, 'data-info': 'Mute', 'aria-label': 'Mute ' + t.name }, 'M');
        r.s = h('button.tog.s.emu-logic-s', { type: 'button', onclick: soloClick, 'data-info': 'Solo · Alt-click for exclusive solo', 'aria-label': 'Solo ' + t.name }, 'S');
        btnRow.append(r.m, r.s);
        if (!t.isReturn) {
          r.r = h('button.tog.r.emu-logic-r', { type: 'button', onclick: armClick, 'data-info': 'Record arm', 'aria-label': 'Record arm ' + t.name }, 'R');
          r.inpMon = h('button.tog.emu-logic-i', { type: 'button', onclick: (e) => { e && e.stopPropagation && e.stopPropagation(); toggleMixerInputMonitor(t); }, 'data-info': 'Input Monitoring', 'aria-label': 'Input monitoring ' + t.name }, 'I');
          btnRow.append(r.r, r.inpMon);
        }
      } else if (emu === 'pt') {
        r.m = h('button.tog.m.emu-pt-mute', { type: 'button', onclick: muteClick, 'data-info': 'Mute', 'aria-label': 'Mute ' + t.name }, 'M');
        r.s = h('button.tog.s.emu-pt-solo', { type: 'button', onclick: soloClick, 'data-info': 'Solo · Alt-click for exclusive solo', 'aria-label': 'Solo ' + t.name }, 'S');
        if (!t.isReturn) {
          r.r = h('button.tog.r.emu-pt-rec', { type: 'button', onclick: armClick, 'data-info': 'Record arm', 'aria-label': 'Record arm ' + t.name }, '●');
          r.inpMon = h('button.tog.emu-pt-inp', { type: 'button', onclick: (e) => { e && e.stopPropagation && e.stopPropagation(); toggleMixerInputMonitor(t); }, 'data-info': 'Input Monitoring', 'aria-label': 'Input monitoring ' + t.name }, 'I');
          btnRow.append(r.r, r.inpMon, r.s, r.m);
        } else {
          btnRow.append(r.s, r.m);
        }
      } else if (emu === 'gb') {
        r.m = h('button.tog.m.emu-gb-mute', { type: 'button', onclick: muteClick, 'data-info': 'Mute', 'aria-label': 'Mute ' + t.name }, emuGbMuteSvg());
        r.s = h('button.tog.s.emu-gb-solo', { type: 'button', onclick: soloClick, 'data-info': 'Solo · Alt-click for exclusive solo', 'aria-label': 'Solo ' + t.name }, emuGbSoloSvg());
        btnRow.append(r.m, r.s);
      } else {
        r.m = h('button.tog.m', { type: 'button', onclick: muteClick, 'data-info': 'Mute', 'aria-label': 'Mute ' + t.name }, 'M');
        r.s = h('button.tog.s', { type: 'button', onclick: soloClick, 'data-info': 'Solo · Alt-click for exclusive solo', 'aria-label': 'Solo ' + t.name }, 'S');
        btnRow.append(r.m, r.s);
        if (!t.isReturn) {
          r.r = h('button.tog.r', { type: 'button', onclick: armClick, 'data-info': 'Record arm', 'aria-label': 'Record arm ' + t.name }, '●');
          r.frz = h('button.tog.frz', { type: 'button', onclick: frzClick, 'data-info': 'Freeze / unfreeze track', 'aria-label': (t.frozen ? 'Unfreeze ' : 'Freeze ') + t.name, 'aria-pressed': String(!!t.frozen) }, '❄');
          btnRow.append(r.r, r.frz);
        }
      }
      r.xfA = h('button.tog.xf-a', {
        type: 'button',
        onclick: (e) => { e && e.stopPropagation && e.stopPropagation(); const next = t.crossfadeAssign === 'A' ? null : 'A'; HX.edit({ trackId: t.id, param: 'crossfadeAssign' }, next, t.name + (next ? ' → Crossfader A' : ' unassigned from crossfader')); },
        'data-info': 'Assign ' + t.name + ' to crossfader A', 'aria-label': 'Crossfader A for ' + t.name, 'aria-pressed': String(t.crossfadeAssign === 'A'),
      }, 'A');
      r.xfB = h('button.tog.xf-b', {
        type: 'button',
        onclick: (e) => { e && e.stopPropagation && e.stopPropagation(); const next = t.crossfadeAssign === 'B' ? null : 'B'; HX.edit({ trackId: t.id, param: 'crossfadeAssign' }, next, t.name + (next ? ' → Crossfader B' : ' unassigned from crossfader')); },
        'data-info': 'Assign ' + t.name + ' to crossfader B', 'aria-label': 'Crossfader B for ' + t.name, 'aria-pressed': String(t.crossfadeAssign === 'B'),
      }, 'B');
      xfRow = h('div.s-foot-xf.xf-assign', null, r.xfA, r.xfB);
    } else {
      const curXf = S.session && S.session.crossfader != null ? S.session.crossfader : 0;
      const curCurve = (S.session && S.session.crossfaderCurve) || 'constant_power';
      r.xfSlider = h('input.xf-slider', {
        id: 'xfSlider',
        type: 'range', min: '-1', max: '1', step: '0.01', value: String(curXf),
        'aria-label': 'Master A/B crossfader', 'data-info': 'Master A/B crossfader · double-click to centre',
        oninput: (e) => {
          const v = Math.max(-1, Math.min(1, parseFloat(e.target.value) || 0));
          HX.edit({ trackId: 'master', param: 'crossfader' }, v, 'Crossfader ' + fmtCrossfader(v));
        },
        ondblclick: () => HX.edit({ trackId: 'master', param: 'crossfader' }, 0, 'Crossfader C'),
      });
      r.xfCurveSel = h('select.xf-curve-sel', {
        'aria-label': 'Crossfader curve',
        'data-info': 'Crossfader response curve (Constant Power, Linear, Transition, Cut)',
        onclick: (e) => e.stopPropagation(),
        onpointerdown: (e) => e.stopPropagation(),
        onchange: (e) => {
          e.stopPropagation();
          HX.setCrossfaderCurve(e.target.value);
        },
      });
      HX.CROSSFADER_CURVES.forEach((c) => {
        const opt = h('option', { value: c.id }, c.label);
        if (c.id === curCurve) opt.selected = true;
        r.xfCurveSel.append(opt);
      });
      r.xfVal = h('span.mono.xf-val', { hidden: true }, fmtCrossfader(curXf));
      xfRow = h('div.xf-master', null,
        h('div.xf-bar', null, h('span.xf-lbl', null, 'A'), r.xfSlider, h('span.xf-lbl', null, 'B')),
        r.xfCurveSel,
        r.xfVal);
    }
    const fw = h('div.fader-wrap' + (t.isMaster ? '.master-fw' : ''), { 'data-mx-sec': 'fader' }, scale, r.fader, h('div', { style: { position: 'relative' } }, r.meter), faderScale);
    el.append(fw);
    HX.bindDrag(r.fader, () => ({ trackId: t.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, get sens() { return 1 / Math.max(60, r.fader.clientHeight - 8); }, reset: 0, label: (o, v) => t.name + ' volume ' + HX.fmtDb(v) + ' dB' });
    const onFaderCtx = (e) => {
      if (e.target && e.target.closest && e.target.closest('button, input, select')) return;
      e.preventDefault(); e.stopPropagation();
      if (!HX.openContextMenu) return;
      const isRb = HX.meterStyle === 'rainbow';
      HX.openContextMenu(e.clientX, e.clientY, [
        { header: t.name + ' · Fader & Meter' },
        { label: 'Reset Fader to 0.0 dB', run: () => HX.edit({ trackId: t.id, param: 'fader' }, 0, t.name + ' volume 0.0 dB') },
        { sep: true },
        {
          label: (isRb ? '✓ ' : '') + '🌈 Rainbow Sound Meter',
          run: () => {
            const next = HX.setMeterStyle ? HX.setMeterStyle(isRb ? 'classic' : 'rainbow') : 'classic';
            if (HX.toast) HX.toast(next === 'rainbow' ? '🌈 Rainbow Sound Meter ON' : 'Classic Sound Meter ON', 1600);
          },
        },
      ]);
    };
    fw.addEventListener('contextmenu', onFaderCtx);
    r.fader.addEventListener('contextmenu', onFaderCtx);
    r.meter.addEventListener('contextmenu', onFaderCtx);
    // Compact foot: full-width track name, Peak & dB, M/S/Arm/Freeze + A/B buttons underneath, Monitor pills
    const footDispName = (t.isMaster && getEmulator() === 'logic') ? 'Stereo Out' : dispName;
    r.footNameTxt = h('span.s-foot-name-txt');
    setStripName(r.footNameTxt, footDispName);
    r.footName = h('div.s-foot-name', { title: footDispName, 'data-info': footDispName }, h('span.num-id', null, String(num)), h('span.s-foot-dot'), r.footNameTxt);
    const resetTrackPeak = (e) => {
      if (e && e.stopPropagation) e.stopPropagation();
      if (!t.meter) t.meter = {};                      // a strip with no level reading yet (just added): the click still clears the readout
      t.meter.pk = -100; t.meter.pkT = 0; t.meter.pkL = -100; t.meter.pkR = -100; t.meter.pkLT = 0; t.meter.pkRT = 0; t.meter.clip = false;
      r._clipped = false;
      r._pkT = 0;
      if (r.peak) {
        r.peak.textContent = '-∞';
        if (r.peak.classList) r.peak.classList.remove('clip');
      }
    };
    r.peak = h('div.peak', {
      role: 'button',
      tabindex: '0',
      'aria-label': 'Peak hold for ' + t.name + ' · click or press Enter to reset',
      'data-info': 'Peak hold · click or press Enter to reset',
      onclick: resetTrackPeak,
      onkeydown: (e) => {
        if (e && (e.key === 'Enter' || e.key === ' ')) {
          if (e.preventDefault) e.preventDefault();
          resetTrackPeak(e);
        }
      },
    }, '-∞');
    r.vol = h('span.val', { 'data-info': 'Volume (dB)' });
    HX.bindDrag(r.vol, () => ({ trackId: t.id, param: 'fader' }), { toPos: HX.dbToPos, fromPos: (p) => Math.round(HX.posToDb(p) * 10) / 10, sens: 0.004, reset: 0, label: (o, v) => t.name + ' volume ' + HX.fmtDb(v) + ' dB' });
    const readoutsRow = h('div.s-readouts', null, r.peak, r.vol);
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
    const cpuSegs = [0, 1, 2, 3, 4, 5].map(() => h('i.s-cpu-seg'));
    const cpuPctLbl = h('span.s-cpu-val.num', null, '0%');
    r.cpuSegs = cpuSegs;
    r.cpuPctLbl = cpuPctLbl;
    r.cpuRow = h('div.s-cpu', { title: 'Track Performance Impact (estimated DSP load)' }, h('span.s-cpu-bars', { 'aria-hidden': 'true' }, ...cpuSegs), cpuPctLbl);
    r.cpuRow.hidden = !showCpu;
    const monSlot = r.monPills || (t.isMaster ? xfRow : h('div.row.s-foot-spacer.s-foot-mon-spacer', { 'aria-hidden': 'true' }));
    const btnsSlot = t.isMaster ? null : btnRow;
    const xfSlot = t.isMaster ? null : xfRow;
    el.append(h('div.s-foot', { 'data-mx-sec': 'btns' }, r.footName, readoutsRow, btnsSlot, xfSlot, monSlot, r.delayRow || null, r.cpuRow));
    if (HX.streamOut && HX.streamOut.isStreamBus(t)) HX.streamOut.mountStrip(t, el, r);
    HX.watchVisible(el);
    refs[t.id] = r; sync(t);
    return el;
  }

  function setTextIfChanged(el, next) {
    if (el && el.textContent !== next) el.textContent = next;
  }
  function setAttrIfChanged(el, k, v) {
    if (el && el.getAttribute && el.getAttribute(k) !== v) el.setAttribute(k, v);
  }

  function capTop(q) {
    return ((1 - q) * 100).toFixed(2) + '%';
  }
  function findSendByIndex(sends, idx) {
    if (!sends || idx == null) return null;
    for (let i = 0; i < sends.length; i++) {
      if (sends[i] && sends[i].index === idx) return sends[i];
    }
    return null;
  }

  /* true for a group bus that is not soloed itself while a track inside it (nested groups too) is */
  function groupSoloInside(t) {
    if (!t || t.solo || !HX.groups || typeof HX.groups.ofBus !== 'function') return false;
    const g = HX.groups.ofBus(t);
    if (!g) return false;
    const seen = new Set([t.id]);
    const walk = (grp) => {
      const ms = (grp && grp.members) || [];
      for (let i = 0; i < ms.length; i++) {
        const m = HX.track(ms[i].trackId);
        if (!m || seen.has(m.id)) continue;
        seen.add(m.id);
        if (m.solo) return true;
        const sub = HX.groups.ofBus(m);
        if (sub && walk(sub)) return true;
      }
      return false;
    };
    return walk(g);
  }
  /* the strips of the groups a track is in: their Solo buttons show a solo inside them */
  function syncGroupBusesOf(t) {
    if (!t || !HX.groups || typeof HX.groups.ancestors !== 'function') return;
    const anc = HX.groups.ancestors(t);
    for (let i = 0; i < anc.length; i++) {
      const bus = anc[i] && anc[i].busId ? HX.track(anc[i].busId) : null;
      if (bus && refs[bus.id]) sync(bus);
    }
  }
  /* a selection, an AI preview or a cue change: every strip is brought up to date (each write inside sync happens
     only where the value changed, so an unchanged strip costs comparisons and no DOM work) */
  function syncAllStrips() {
    if (!S.session) return;
    HX.allTracks().forEach(sync);
  }
  function sync(t) {
    const r = refs[t.id]; if (!r) return;
    r.el.classList.toggle('sel', HX.isTrackSelected(t.id));
    /* the colour is written only when it changed: this runs for every strip on each selection, and for a group bus
       it used to re-write the colour of every member strip as well (a loop inside the loop) */
    if (r._c !== t.color) { r._c = t.color; r.el.style.setProperty('--c', t.color); }
    if (r.el.getAttribute && r.el.getAttribute('data-group-role') === 'bus' && t.color) {
      const grpSig = t.color + '|' + (r.groupKey || '');   // r is made anew with its strip, so a re-built Mixer writes again
      if (r._grpSig !== grpSig) {
        r._grpSig = grpSig;
        r.el.style.setProperty('--grp-c', t.color);
        if (r.groupKey) {
          for (const id in refs) {
            if (refs[id].groupKey === r.groupKey && refs[id].el !== r.el) refs[id].el.style.setProperty('--grp-c', t.color);
          }
        }
      }
    }
    const p = HX.dbToPos(t.faderDb);
    const nextCapTop = capTop(p);
    if (r.cap.style.top !== nextCapTop) r.cap.style.top = nextCapTop;
    const g = HX.preview && HX.preview.target(t.id, 'fader');
    r.ghost.classList.toggle('on', g != null);
    if (g != null) { const ghostTop = capTop(HX.dbToPos(g)); if (r.ghost.style.top !== ghostTop) r.ghost.style.top = ghostTop; }
    const dispName = (t.isMaster && r.emu === 'ableton') ? 'Main' : (t.isMaster && r.emu === 'logic') ? 'Stereo Out' : (t.name || '');
    if (r.nameSpan) { setStripName(r.nameSpan, dispName); setAttrIfChanged(r.nameSpan, 'title', dispName); }
    if (r.footNameTxt) setStripName(r.footNameTxt, dispName);
    if (r.footName) setAttrIfChanged(r.footName, 'title', dispName);
    setTextIfChanged(r.vol, HX.fmtDb(t.faderDb));
    setAttrIfChanged(r.fader, 'aria-valuenow', String(Number.isFinite(t.faderDb) ? t.faderDb : 0));
    setAttrIfChanged(r.fader, 'aria-valuetext', HX.fmtDb(t.faderDb) + ' dB');
    HX.markHeld(r.fader, { trackId: t.id, param: 'fader' }); HX.markHeld(r.vol, { trackId: t.id, param: 'fader' });
    HX.markHeld(r.pan, { trackId: t.id, param: 'pan' });
    r.fader.classList.toggle('ai', !!(HX.preview && HX.preview.touches(t.id, 'vol')));
    r.vol.classList.toggle('ai', !!(HX.preview && HX.preview.touches(t.id, 'vol')));
    for (let si = 0; si < r.sends.length; si++) {
      const x = r.sends[si];
      const s = findSendByIndex(t.sends, x.index);
      if (!s) {
        x.k._set(0);
        setAttrIfChanged(x.k, 'aria-valuenow', '-193');
        setAttrIfChanged(x.k, 'aria-valuetext', '-∞ dB');
        if (x.setSendValText) x.setSendValText(-193); else setTextIfChanged(x.v, '-∞');
        if (x.rowTop) x.rowTop.classList.add('unassigned');
        if (x.rowBot) x.rowBot.classList.add('unassigned');
        continue;
      }
      if (x.rowTop) x.rowTop.classList.remove('unassigned');
      if (x.rowBot) x.rowBot.classList.remove('unassigned');
      HX.markHeld(x.k, { trackId: t.id, param: 'send', key: s.index });
      x.k._set(HX.dbToPos(s.db));
      setAttrIfChanged(x.k, 'aria-valuenow', String(Number.isFinite(s.db) ? s.db : -193));
      setAttrIfChanged(x.k, 'aria-valuetext', s.db <= -192 ? '-∞ dB' : (HX.fmtDb(s.db) + ' dB'));
      if (x.setSendValText) x.setSendValText(s.db); else setTextIfChanged(x.v, s.db <= -192 ? '-∞' : (HX.fmtDb(s.db) + ' dB'));
      const sendC = HX.preview && HX.preview.touches(t.id, 'send') ? 'var(--ai)' : 'var(--acc)';
      if (x._c !== sendC) { x._c = sendC; x.k.style.setProperty('--c', sendC); }
      if (x.pos) {
        const post = s.postFader !== false;
        setTextIfChanged(x.pos, post ? 'Post' : 'Pre');
        x.pos.classList.toggle('pre', !post);
        setAttrIfChanged(x.pos, 'aria-pressed', String(!post));
        setAttrIfChanged(x.pos, 'aria-label', 'Send to ' + s.name + ': ' + (post ? 'post-fader' : 'pre-fader'));
      }
    }
    if (r.pan) {
      const isSplit = t.panMode === 'split';
      if (r.panStereoRow) r.panStereoRow.hidden = isSplit;
      if (r.panStereoValRow) r.panStereoValRow.hidden = isSplit;
      if (r.panSplitRow) r.panSplitRow.hidden = !isSplit;
      if (r.panSplitValRow) r.panSplitValRow.hidden = !isSplit;
      r.pan._set((t.pan + 1) / 2);
      setAttrIfChanged(r.pan, 'aria-valuenow', String(Number.isFinite(t.pan) ? t.pan : 0));
      setAttrIfChanged(r.pan, 'aria-valuetext', HX.fmtPan(t.pan));
      setTextIfChanged(r.panV, HX.fmtPan(t.pan));
      if (r.panWidthV) setTextIfChanged(r.panWidthV, Math.round((Number.isFinite(t.panWidth) ? t.panWidth : 1) * 100) + '%');
      if (r.panWidth) {
        const w = Number.isFinite(t.panWidth) ? t.panWidth : 1;
        r.panWidth._set(Math.max(0, Math.min(1, w / 2)));
        setAttrIfChanged(r.panWidth, 'aria-valuenow', String(w));
      }
      if (r.panL && r.panR) {
        const pl = Number.isFinite(t.panL) ? t.panL : -1;
        const pr = Number.isFinite(t.panR) ? t.panR : 1;
        r.panL._set((pl + 1) / 2);
        r.panR._set((pr + 1) / 2);
        if (r.panSplitV) setTextIfChanged(r.panSplitV, HX.fmtPan(pl) + '/' + HX.fmtPan(pr));
      }
    }
    if (r.m) {
      r.m.classList.toggle('on', !!t.mute);
      setAttrIfChanged(r.m, 'aria-pressed', String(!!t.mute));
      if (r.emu === 'ableton') {
        r.m.classList.toggle('emu-act-on', !t.mute);
        setAttrIfChanged(r.m, 'data-active', String(!t.mute));
      }
    }
    if (r.s) {
      const isCueMode = !!(HX.cueMon && typeof HX.cueMon.getState === 'function' && HX.cueMon.getState().soloMode === 'cue');
      /* a group whose own Solo is off while a track inside it is soloed: it is still heard, and says so with an
         outline (with the groups folded, which is how the Mixer opens, nothing else showed where the solo was) */
      const soloInside = !t.solo && groupSoloInside(t);
      r.s.classList.toggle('on', !!t.solo);
      r.s.classList.toggle('solo-inside', soloInside);
      r.s.classList.toggle('cue-mode', isCueMode);
      setAttrIfChanged(r.s, 'aria-pressed', soloInside ? 'mixed' : String(!!t.solo));
      if (r._soloInside !== soloInside) {
        r._soloInside = soloInside;
        if (r.s.style) {
          r.s.style.boxShadow = soloInside ? 'inset 0 0 0 2px #5aa8ff' : '';
          r.s.style.color = soloInside ? '#5aa8ff' : '';
        }
      }
      /* Guard textContent writes: unconditionally rewriting textContent during strip pointerdown detaches the child
         Text node before mouseup and causes WebKit / WKWebView to drop the button's click event. */
      if (r.emu !== 'gb') setTextIfChanged(r.s, isCueMode ? '🎧' : 'S');
      const soloTip = isCueMode
        ? 'Headphone Cue / PFL preview · click to audition in headphones · Alt-click for exclusive cue'
        : soloInside ? 'A track inside this group is soloed · click to solo the whole group'
          : 'Solo · Alt-click for exclusive solo';
      setAttrIfChanged(r.s, 'data-info', soloTip);
      setAttrIfChanged(r.s, 'title', soloTip);
      setAttrIfChanged(r.s, 'aria-label', (isCueMode ? 'Headphone Cue ' : 'Solo ') + t.name);
    }
    r.r && (r.r.classList.toggle('on', !!t.arm), setAttrIfChanged(r.r, 'aria-pressed', String(!!t.arm)));   // !!: toggle(name, undefined) flips the class on every call
    if (r.inpMon) {
      const monIn = String(t.monitor || '').toLowerCase();
      const on = monIn === 'input' || monIn === 'in';
      r.inpMon.classList.toggle('on', on);
      setAttrIfChanged(r.inpMon, 'aria-pressed', String(on));
    }
    if (r.monPills && typeof r.monPills._sync === 'function') r.monPills._sync(t);
    if (r.cueSec && typeof r.cueSec._sync === 'function') r.cueSec._sync();
    syncTrackLatencyBadge(t, r);
    r.el.classList.toggle('frozen', !!t.frozen);
    if (r.frz) {
      r.frz.classList.toggle('on', !!t.frozen);
      setAttrIfChanged(r.frz, 'aria-pressed', String(!!t.frozen));
      setAttrIfChanged(r.frz, 'aria-label', (t.frozen ? 'Unfreeze ' : 'Freeze ') + t.name);
    }
    if (r.freezeBadge) r.freezeBadge.hidden = !t.frozen;
    if (r.xfA) { r.xfA.classList.toggle('on', t.crossfadeAssign === 'A'); setAttrIfChanged(r.xfA, 'aria-pressed', String(t.crossfadeAssign === 'A')); }
    if (r.xfB) { r.xfB.classList.toggle('on', t.crossfadeAssign === 'B'); setAttrIfChanged(r.xfB, 'aria-pressed', String(t.crossfadeAssign === 'B')); }
    if (r.xfSlider) {
      const xf = S.session && S.session.crossfader != null ? S.session.crossfader : 0;
      r.xfSlider.value = String(xf);
      if (r.xfVal) setTextIfChanged(r.xfVal, fmtCrossfader(xf));
    }
    if (r.xfCurveSel) {
      r.xfCurveSel.value = (S.session && S.session.crossfaderCurve) || 'constant_power';
    }
    if (r.delayInp) r.delayInp.value = String(t.delayMs || 0);
    if (r.delayRow) r.delayRow.hidden = !showDelay;
    if (r.cpuRow) {
      r.cpuRow.hidden = !showCpu;
      const pct = estimateTrackCpuPct(t);
      const lit = pct <= 0 ? 0 : Math.min(6, Math.max(1, Math.ceil(pct / 12)));
      if (r.cpuSegs) {
        for (let i = 0; i < r.cpuSegs.length; i++) {
          const on = i < lit;
          r.cpuSegs[i].classList.toggle('on', on);
          r.cpuSegs[i].classList.toggle('hot', on && i >= 4);
        }
      }
      setTextIfChanged(r.cpuPctLbl, t.frozen ? '❄ 0%' : (pct + '%'));
    }
  }

  /* what a clip drag, a note edit or a plug-in knob sends on every pointer move: nothing a strip shows */
  const STRIP_BLIND_PARAM = /^(region|clip[A-Z]|midi|warp|devParam$)/;
  /* changes that never move a strip section's height or its fader baseline: the rest re-measure the grid on next view */
  const GRID_NEUTRAL_PARAM = /^(fader|vol|pan|panL|panR|panWidth|panMode|mute|solo|arm|send|sendPos|crossfader|crossfaderCurve|color)$/;
  HX.on('param', (op) => {
    if (!op) return;
    if (typeof op.param === 'string' && STRIP_BLIND_PARAM.test(op.param)) return;
    if (!GRID_NEUTRAL_PARAM.test(String(op.param))) gridDirty = true;
    if (op.param === 'solo' || op.param === 'mute') syncClearSolo();
    if (op.param === 'solo') syncGroupBusesOf(HX.track(op.trackId));
    if (op.param === 'devOn') {
      const t = HX.track(op.trackId);
      const r = t && refs[t.id];
      if (r && r.ins) { fillInserts(r.ins, t, currentInsSlots); sync(t); return; }
      if (t && (isHiddenInMixer(t) || (HX.trackMatchesFilter && !HX.trackMatchesFilter(t)))) return;
      return render();
    }
    if (op.param === 'fader') {
      const t = HX.track(op.trackId);
      if (t) {
        if (!t.isMaster && Number.isFinite(t.faderDb)) {
          t._xfadeBaseDb = t.faderDb;
          if (t.crossfadeAssign && HX.mcp && HX.mcp.connected) {
            const xfPos = S.session && S.session.crossfader != null ? S.session.crossfader : 0;
            if (Math.abs(Number(xfPos) || 0) >= 1e-6) {
              t._xfadeAppliedDb = null;
              HX.applyCrossfaderToEngine(xfPos, { defer: true });
            }
          }
        }
        sync(t);
      }
      return;
    }
    if (op.param === 'crossfadeAssign') {
      const t = HX.track(op.trackId);
      if (t) {
        if (t.crossfadeAssign && !Number.isFinite(t._xfadeBaseDb)) {
          t._xfadeBaseDb = Number.isFinite(t.faderDb) ? t.faderDb : 0;
        }
        sync(t);
      }
      if (HX.mcp && HX.mcp.connected) HX.applyCrossfaderToEngine();
      return;
    }
    if (op.param === 'crossfader' || op.param === 'crossfaderCurve') {
      S.session && S.session.master && sync(S.session.master);
      if (HX.mcp && HX.mcp.connected) HX.applyCrossfaderToEngine(S.session && S.session.crossfader);
      return;
    }
    const t = HX.track(op.trackId); t && sync(t);
  });
  HX.on('select', syncAllStrips);
  HX.on('preview', syncAllStrips);
  HX.on('session', () => {
    hasAutoScrolled = false;
    mxGroupsOnly = true;
    mxExpandedGroups.clear();
    if (xfadeTimer) { clearTimeout(xfadeTimer); xfadeTimer = null; }
    xfadePendingPos = null;
    xfadeLastMs = 0;
    xfadeWaiters = [];
    if (HX.prefs && HX.prefs.get && HX.prefs.get('mixStripW', null) === 48) HX.prefs.set('mixStripW', null);
    restoreMidiFreezeMap();
    syncClearSolo();
    root && render();
  });
  HX.on('session-light', syncClearSolo);
  HX.on('stream-out', () => { for (const id in refs) { const t = HX.track(id); if (t && refs[id].streamUpdate) refs[id].streamUpdate(t); } });
  HX.on('io-routing-vis', () => { root && render(); });
  HX.on('io-routing', () => { root && render(); });
  HX.on('cue-monitor', () => { gridDirty = true; syncAllStrips(); });
  HX.on('bottom', () => {
    for (const id in refs) { refs[id]._mw = 0; refs[id]._mh = 0; }
    raf(syncStripGrid);
  });
  HX.on('emulator', () => {
    for (const id in refs) { refs[id]._mw = 0; refs[id]._mh = 0; }
    raf(() => raf(syncStripGrid));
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
  const SILENT_METER = Object.freeze({ l: -100, r: -100, pk: -100, pkL: -100, pkR: -100, clip: false });
  const _visR = [], _visT = [], _visCv = [], _visW = [], _visH = [];
  HX.onFrame((beat, dt, now) => {
    if ((typeof document !== 'undefined' && document.hidden) || S.ui.view !== 'mixer' || !root) return;
    /* Pass 1: read layout sizes only when not yet cached (zero per-frame object allocations) */
    let visCount = 0;
    for (const id in refs) {
      const r = refs[id], t = HX.track(id); if (!t) continue;
      if (!HX.isVisible(r.el)) continue;               // a strip scrolled out of view costs nothing
      const cv = r.meter;
      const box = cv.parentElement || cv;
      const w = r._mw || (r._mw = box.clientWidth || cv.clientWidth);
      const hh = r._mh || (r._mh = box.clientHeight || cv.clientHeight);
      _visR[visCount] = r;
      _visT[visCount] = t;
      _visCv[visCount] = cv;
      _visW[visCount] = w;
      _visH[visCount] = hh;
      visCount++;
    }
    /* Pass 2: draw canvases and write changed DOM/style values only */
    for (let i = 0; i < visCount; i++) {
      const r = _visR[i], t = _visT[i], cv = _visCv[i], w = _visW[i], hh = _visH[i];
      const muted = !!t.mute;
      const mData = muted ? SILENT_METER : t.meter;
      if (w > 0 && hh > 0) {
        let c = ctxs.get(cv);
        if (!c || cv._w !== w || cv._h !== hh) { c = HX.fitCanvas(cv, w, hh); ctxs.set(cv, c); cv._w = w; cv._h = hh; cv._ep = -1; }
        HX.drawMeterIfChanged(cv, c, w, hh, mData);
      }
      const pk = muted ? -100 : t.meter.pk;
      if (!r._pkT || now - r._pkT >= 90) {
        r._pkT = now;
        const txt = pk < -70 ? '-∞' : (pk > 0 ? '+' : '') + pk.toFixed(1);
        if (r.peak.textContent !== txt) r.peak.textContent = txt;
      }
      const clipped = !muted && (pk > -0.1 || !!t.meter.clip);
      if (r._clipped !== clipped) { r._clipped = clipped; r.peak.classList.toggle('clip', clipped); }
      if (r.streamUpdate) r.streamUpdate(t);
    }
    for (let i = visCount; i < _visR.length; i++) {
      _visR[i] = null; _visT[i] = null; _visCv[i] = null;
    }
  });
})();
