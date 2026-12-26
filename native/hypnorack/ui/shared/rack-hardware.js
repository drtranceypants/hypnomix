/*
 * HypnoRack Shared Hardware + Futuristic AI UI Engine (v1.4)
 * Drives machined knobs, calibrated analog VU & GR meters, glowing vacuum tubes,
 * exact log-Hz 60fps OLED displays with interactive EQ node dragging, A/B compare,
 * Undo/Redo, True-Peak clip LED, AI Diagnostics/Intensity macro & native WKWebView bridge.
 */
window.HypnoRack = (function () {
  const isNative = !!window.__HYPNORACK_NATIVE__;

  const SPEC_FREQS = [
    25, 32, 40, 50, 63, 80, 100, 125,
    160, 200, 250, 315, 400, 500, 630, 800,
    1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000,
    6300, 8000, 10000, 12500, 14000, 16000, 17500, 19000
  ];
  const LOG_F_MIN = Math.log10(25);
  const LOG_F_MAX = Math.log10(19000);

  function freqToX(hz, W) {
    const clamped = Math.max(25, Math.min(19000, hz));
    return ((Math.log10(clamped) - LOG_F_MIN) / (LOG_F_MAX - LOG_F_MIN)) * W;
  }

  function xToFreq(x, W) {
    const u = Math.max(0, Math.min(1, x / (W || 1)));
    return Math.pow(10, LOG_F_MIN + u * (LOG_F_MAX - LOG_F_MIN));
  }

  function postNative(msg) {
    if (isNative && window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.hypnorack) {
      window.webkit.messageHandlers.hypnorack.postMessage(msg);
    }
  }

  let vuIdSeq = 0;

  function createVU(container, label, isGR) {
    const uid = 'vuRed-' + (++vuIdSeq);
    const cx = 90, cy = 94, R = 60;
    const minDeg = -46, maxDeg = 46;

    function dbToDeg(db) {
      if (isGR) {
        // Classic VU-style Gain Reduction scale: 0 dB rests right (+45°), deflects left to -20 dB (-46°),
        // with wide spacing between 0 / -1 / -3 dB so gentle vocal compression is easy to read
        const gr = Math.max(-20, Math.min(0, db));
        const pts = [[-20, -46], [-12, -24], [-6, -2], [-3, 16], [-1, 32], [0, 45]];
        for (let i = 0; i < pts.length - 1; i++) {
          const [d0, a0] = pts[i], [d1, a1] = pts[i + 1];
          if (gr >= d0 && gr <= d1) return a0 + (gr - d0) / (d1 - d0) * (a1 - a0);
        }
        return 45;
      }
      // Standard VU scale: -20 -> -46°, 0 -> +18°, +3 -> +46°
      const clamped = Math.max(-20, Math.min(3, db));
      if (clamped <= 0) {
        const t = Math.pow((clamped + 20) / 20, 1.2);
        return minDeg + t * (18 - minDeg);
      }
      return 18 + (clamped / 3) * (maxDeg - 18);
    }
    function pt(deg, rad) {
      const a = (deg - 90) * Math.PI / 180;
      return [cx + rad * Math.cos(a), cy + rad * Math.sin(a)];
    }
    function arc(d0, d1, rad) {
      const [x0, y0] = pt(d0, rad);
      const [x1, y1] = pt(d1, rad);
      const large = Math.abs(d1 - d0) > 180 ? 1 : 0;
      const sweep = d1 >= d0 ? 1 : 0;
      return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${rad} ${rad} 0 ${large} ${sweep} ${x1.toFixed(2)} ${y1.toFixed(2)}`;
    }

    const majorMarks = isGR
      ? [
          { db: -20, txt: '-20' },
          { db: -12, txt: '-12' },
          { db: -6,  txt: '-6' },
          { db: -3,  txt: '-3' },
          { db: -1,  txt: '-1' },
          { db: 0,   txt: '0' },
        ]
      : [
          { db: -20, txt: '-20' },
          { db: -10, txt: '-10' },
          { db: -5,  txt: '-5' },
          { db: -2,  txt: '-2' },
          { db: 0,   txt: '0' },
          { db: 3,   txt: '+3' },
        ];
    const minorDbs = isGR ? [-16, -9, -4.5, -2, -0.5] : [-15, -7, -3, -1, 1, 2];

    let ticksSvg = '';
    minorDbs.forEach((db) => {
      const d = dbToDeg(db);
      const [x0, y0] = pt(d, R - 3.5);
      const [x1, y1] = pt(d, R + 0.5);
      const col = (!isGR && db > 0) || (isGR && db <= -6) ? '#b82424' : '#3a2510';
      ticksSvg += `<line x1="${x0.toFixed(2)}" y1="${y0.toFixed(2)}" x2="${x1.toFixed(2)}" y2="${y1.toFixed(2)}" stroke="${col}" stroke-width="1" stroke-linecap="round" opacity="0.75"/>`;
    });
    majorMarks.forEach(({ db, txt }) => {
      const d = dbToDeg(db);
      const [x0, y0] = pt(d, R - 6.2);
      const [x1, y1] = pt(d, R + 1.2);
      const [lx, ly] = pt(d, R + 10.8);
      const isAlert = (!isGR && db > 0) || (isGR && db <= -6);
      const col = isAlert ? '#a61c1c' : '#261708';
      ticksSvg += `<line x1="${x0.toFixed(2)}" y1="${y0.toFixed(2)}" x2="${x1.toFixed(2)}" y2="${y1.toFixed(2)}" stroke="${col}" stroke-width="${db === 0 ? '2' : '1.4'}" stroke-linecap="round"/>`;
      ticksSvg += `<text x="${lx.toFixed(2)}" y="${ly.toFixed(2)}" fill="${col}" transform="rotate(${(d * 0.45).toFixed(1)} ${lx.toFixed(2)} ${ly.toFixed(2)})">${txt}</text>`;
    });

    const zeroDeg = dbToDeg(0);
    const grWarnDeg = isGR ? dbToDeg(-6) : zeroDeg;
    const restDeg = isGR ? dbToDeg(0) : minDeg;

    const el = document.createElement('div');
    el.className = 'vu-meter';
    el.innerHTML = `
      <svg viewBox="0 0 180 116" preserveAspectRatio="xMidYMid meet">
        <defs>
          <linearGradient id="${uid}" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stop-color="#c92a2a"/>
            <stop offset="100%" stop-color="#ff3b3b"/>
          </linearGradient>
        </defs>
        ${isGR
          ? `<path d="${arc(minDeg, grWarnDeg, R)}" fill="none" stroke="url(#${uid})" stroke-width="3.0" stroke-linecap="round"/>
             <path d="${arc(grWarnDeg, zeroDeg, R)}" fill="none" stroke="#2c1b0b" stroke-width="2.1" stroke-linecap="round"/>`
          : `<path d="${arc(minDeg, zeroDeg, R)}" fill="none" stroke="#2c1b0b" stroke-width="2.1" stroke-linecap="round"/>
             <path d="${arc(zeroDeg, maxDeg, R)}" fill="none" stroke="url(#${uid})" stroke-width="3.2" stroke-linecap="round"/>`
        }
        <path d="${arc(minDeg, isGR ? zeroDeg : maxDeg, R - 6.2)}" fill="none" stroke="#2c1b0b" stroke-width="0.6" opacity="0.35"/>
        <g font-family="SF Mono, Menlo, monospace" font-size="8.0" font-weight="700" text-anchor="middle" dominant-baseline="central">
          ${ticksSvg}
        </g>
        <text x="90" y="58" font-family="SF Mono, Menlo, monospace" font-size="8.2" font-weight="800" fill="#4a3014" text-anchor="middle" opacity="0.65" letter-spacing="1.6">${isGR ? 'GR dB' : 'VU'}</text>
        <g class="vu-needle-shadow" transform="rotate(${restDeg} ${cx} ${cy})" opacity="0.22">
          <line x1="${cx + 1.5}" y1="${cy}" x2="${cx + 1.5}" y2="${cy - R + 2}" stroke="#000" stroke-width="2.5" stroke-linecap="round"/>
        </g>
        <g class="vu-needle-g" transform="rotate(${restDeg} ${cx} ${cy})">
          <line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - R + 2}" stroke="#18120c" stroke-width="2.1" stroke-linecap="round"/>
          <line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - R + 4}" stroke="#d93b2b" stroke-width="0.85" stroke-linecap="round" opacity="0.72"/>
        </g>
        <circle cx="${cx}" cy="${cy}" r="6.4" fill="#181512" stroke="#6d583e" stroke-width="1.5"/>
        <circle cx="${cx}" cy="${cy}" r="2.2" fill="#8b7355"/>
      </svg>
      <div class="vu-label">${label}</div>
      <div class="vu-glass"></div>
    `;
    container.appendChild(el);
    const needle = el.querySelector('.vu-needle-g');
    const shadow = el.querySelector('.vu-needle-shadow');
    let cur = restDeg;
    return {
      setDb(db) {
        const target = dbToDeg(db);
        const fast = isGR ? (target < cur) : (target > cur);
        const coeff = fast ? 0.36 : 0.16;
        cur += (target - cur) * coeff;
        const tf = `rotate(${cur.toFixed(2)} ${cx} ${cy})`;
        needle.setAttribute('transform', tf);
        if (shadow) shadow.setAttribute('transform', tf);
      }
    };
  }

  /* Click a knob's number to type a value. What is typed is read the way the knob shows it ("-3.5", "1.2k", "40 %", "HP 20").
   * The same text stands in the windows of HypnoBass, The Hypnotizer and the rack plug-ins. */
  function valueFromText(text, min, max, fmt) {
    const typed = String(text).trim().toLowerCase().replace('\u2212', '-');
    const num = (t) => {
      const m = /(-?\d+(?:[.,]\d+)?)\s*(k?)/.exec(t);
      return m ? parseFloat(m[1].replace(',', '.')) * (m[2] ? 1000 : 1) : NaN;
    };
    const word = (/^[a-z]+/.exec(typed) || [''])[0], want = num(typed), N = 4000;
    let same = [], close = [], err = Infinity;
    for (let i = 0; i <= N; i++) {
      const v = min + (max - min) * i / N, shown = String(fmt(v)).toLowerCase();
      if (shown === typed) same.push(v);
      if (typed.includes('/') || !Number.isFinite(want) || (word && !shown.startsWith(word))) continue;
      let n = num(shown);
      if (!Number.isFinite(n)) continue;
      if (!word && v < 0 && n > 0) n = -n;
      const e = Math.abs(n - want);
      if (e < err - 1e-9) { err = e; close = [v]; } else if (e <= err + 1e-9) close.push(v);
    }
    const hit = same.length ? same : close;
    if (!hit.length) return null;
    if (!word && !typed.includes('/') && want >= min && want <= max && Math.abs(num(String(fmt(want))) - want) <= err + 1e-9) return want;
    if (hit[0] <= min) return min;
    return hit[hit.length - 1] >= max ? max : hit[hit.length >> 1];
  }
  function typeableValue(el, label, min, max, fmt, commit) {
    el.title = 'Click to type a value';
    el.style.cursor = 'text';
    el.addEventListener('pointerdown', (e) => e.stopPropagation());
    el.addEventListener('dblclick', (e) => e.stopPropagation());
    el.addEventListener('click', () => {
      if (el.style.display === 'none') return;
      const box = document.createElement('input');
      box.type = 'text'; box.className = 'knob-type'; box.value = el.textContent; box.maxLength = 16; box.spellcheck = false;
      box.setAttribute('aria-label', label);
      const before = box.value;
      let done = false;
      const close = (keep) => {
        if (done) return;
        done = true;
        const v = keep && box.value !== before ? valueFromText(box.value, min, max, fmt) : null;
        box.remove();
        el.style.display = '';
        if (v !== null) commit(v);
      };
      ['pointerdown', 'dblclick', 'click', 'keyup'].forEach((t) => box.addEventListener(t, (e) => e.stopPropagation()));
      box.addEventListener('keydown', (e) => {
        e.stopPropagation();
        if (e.key === 'Enter') close(true); else if (e.key === 'Escape') close(false);
      });
      box.addEventListener('blur', () => close(true));
      el.style.display = 'none';
      el.after(box);
      box.focus(); box.select();
    });
  }

  function createKnob(cfg, state, onChange, onBegin, onEnd, onCommit) {
    const wrap = document.createElement('div');
    wrap.className = 'knob-wrap' + (cfg.lg ? ' lg' : '');

    const dial = document.createElement('div');
    dial.className = 'knob-dial';
    dial.tabIndex = 0;
    dial.setAttribute('role', 'slider');
    dial.setAttribute('aria-label', cfg.label);
    dial.setAttribute('aria-valuemin', String(cfg.min));
    dial.setAttribute('aria-valuemax', String(cfg.max));

    const r = 22, cx = 25, cy = 25;
    const startA = -135, endA = 135;
    function polar(deg, rad = r) {
      const radA = (deg - 90) * Math.PI / 180;
      return [cx + rad * Math.cos(radA), cy + rad * Math.sin(radA)];
    }
    function arcPath(a0, a1) {
      const [x0, y0] = polar(a0);
      const [x1, y1] = polar(a1);
      const large = Math.abs(a1 - a0) > 180 ? 1 : 0;
      const sweep = a1 >= a0 ? 1 : 0;
      return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 ${large} ${sweep} ${x1.toFixed(2)} ${y1.toFixed(2)}`;
    }

    dial.innerHTML = `
      <svg class="knob-svg" viewBox="0 0 50 50">
        <path d="${arcPath(startA, endA)}" fill="none" stroke="rgba(255,255,255,0.1)" stroke-width="2.6" stroke-linecap="round"/>
        <path class="knob-arc" d="${arcPath(startA, startA)}" fill="none" stroke="var(--accent)" stroke-width="2.8" stroke-linecap="round"/>
      </svg>
      <div class="knob-cap ${cfg.style || ''}">
        <div class="knob-pointer"></div>
      </div>
    `;

    const lbl = document.createElement('div');
    lbl.className = 'knob-label';
    lbl.textContent = cfg.label;

    const valEl = document.createElement('div');
    valEl.className = 'knob-val';

    wrap.append(dial, lbl, valEl);

    const arc = dial.querySelector('.knob-arc');
    const cap = dial.querySelector('.knob-cap');

    function fmt(v) {
      if (cfg.fmt) return cfg.fmt(v);
      const isDb = cfg.unit === 'dB';
      const dec = cfg.dec !== undefined
        ? cfg.dec
        : ((isDb && Math.abs(cfg.max - cfg.min) <= 36) || Math.abs(cfg.max - cfg.min) <= 12 ? 1 : 0);
      const sign = (cfg.min < 0 && cfg.max > 0 && v > 0.05) ? '+' : '';
      return `${sign}${v.toFixed(dec)}${cfg.unit ? ' ' + cfg.unit : ''}`;
    }

    function render(v) {
      const norm = Math.max(0, Math.min(1, (v - cfg.min) / (cfg.max - cfg.min || 1)));
      const deg = startA + norm * (endA - startA);
      cap.style.transform = `translate(-50%, -50%) rotate(${deg.toFixed(1)}deg)`;
      const origin = (cfg.min < 0 && cfg.max > 0) ? 0 : startA;
      arc.setAttribute('d', arcPath(origin, deg));
      const formatted = fmt(v);
      valEl.textContent = formatted;
      dial.setAttribute('aria-valuenow', String(Number(v.toFixed(2))));
      dial.setAttribute('aria-valuetext', formatted);
    }

    let dragging = false, lastY = 0;
    function endDrag() {
      if (!dragging) return;
      dragging = false;
      if (onEnd) onEnd(cfg.id);
      if (onCommit) onCommit();
    }
    dial.addEventListener('pointerdown', (e) => {
      dragging = true;
      lastY = e.clientY;
      dial.setPointerCapture(e.pointerId);
      if (onBegin) onBegin(cfg.id);
    });
    dial.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      // Incremental delta prevents value jump when toggling Shift/Alt/Meta mid-drag
      const fine = e.shiftKey || e.metaKey || e.altKey;
      const sens = fine ? 640 : 230;
      const dy = lastY - e.clientY;
      lastY = e.clientY;
      const delta = (dy / sens) * (cfg.max - cfg.min);
      let nv = Math.max(cfg.min, Math.min(cfg.max, state[cfg.id] + delta));
      if (cfg.step) nv = Math.round(nv / cfg.step) * cfg.step;
      state[cfg.id] = nv;
      render(nv);
      onChange(cfg.id, nv);
    });
    dial.addEventListener('pointerup', endDrag);
    dial.addEventListener('pointercancel', endDrag);
    dial.addEventListener('lostpointercapture', endDrag);
    dial.addEventListener('dblclick', () => {
      if (onBegin) onBegin(cfg.id);
      state[cfg.id] = cfg.def;
      render(cfg.def);
      onChange(cfg.id, cfg.def);
      if (onEnd) onEnd(cfg.id);
      if (onCommit) onCommit();
    });
    dial.addEventListener('wheel', (e) => {
      e.preventDefault();
      if (onBegin) onBegin(cfg.id);
      const step = cfg.step ? cfg.step : (cfg.max - cfg.min) * (e.shiftKey ? 0.003 : 0.012);
      let nv = Math.max(cfg.min, Math.min(cfg.max, state[cfg.id] + (e.deltaY < 0 ? step : -step)));
      if (cfg.step) nv = Math.round(nv / cfg.step) * cfg.step;
      state[cfg.id] = nv;
      render(nv);
      onChange(cfg.id, nv);
      if (onEnd) onEnd(cfg.id);
      if (onCommit) onCommit();
    }, { passive: false });
    dial.addEventListener('keydown', (e) => {
      const step = cfg.step ? cfg.step : (cfg.max - cfg.min) * (e.shiftKey ? 0.005 : 0.02);
      let nv = state[cfg.id];
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') nv = Math.min(cfg.max, nv + step);
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') nv = Math.max(cfg.min, nv - step);
      else if (e.key === 'Home') nv = cfg.def;
      else return;
      e.preventDefault();
      if (cfg.step) nv = Math.round(nv / cfg.step) * cfg.step;
      if (onBegin) onBegin(cfg.id);
      state[cfg.id] = nv;
      render(nv);
      onChange(cfg.id, nv);
      if (onEnd) onEnd(cfg.id);
      if (onCommit) onCommit();
    });

    typeableValue(valEl, cfg.label, cfg.min, cfg.max, fmt, (v) => {
      if (cfg.step) v = Math.round(v / cfg.step) * cfg.step;
      if (onBegin) onBegin(cfg.id);
      state[cfg.id] = v;
      render(v);
      onChange(cfg.id, v);
      if (onEnd) onEnd(cfg.id);
      if (onCommit) onCommit();
    });

    render(state[cfg.id]);
    return { el: wrap, render };
  }

  /* Ring finder (HypnoChannel, HypnoVocal): one parameter block at the end of the list, see src/hr_rings.h */
  const RINGS = 8;
  const RING_DEFAULTS = [0, 70, 0];
  for (let b = 0; b < RINGS; b++) RING_DEFAULTS.push(1000, 0, 1);
  const RING_LISTENING = 1, RING_FOUND = 2, RING_NONE = 3, RING_HELD = 4, RING_QUIET = 5;

  function fmtHz(hz) {
    return hz >= 1000 ? `${(hz / 1000).toFixed(hz >= 9950 ? 1 : 2)}k` : `${Math.round(hz)}`;
  }

  function boot(spec) {
    const ringBase = spec.ringBase;
    const hasRings = ringBase !== undefined;
    if (hasRings) spec.defaults = spec.defaults.slice(0, ringBase).concat(RING_DEFAULTS);
    const isRing = (id) => hasRings && id >= ringBase;
    const R = hasRings ? {
      FIND: ringBase, AMOUNT: ringBase + 1, SOLO: ringBase + 2,
      freq: (b) => ringBase + 3 + 3 * b, cut: (b) => ringBase + 4 + 3 * b, on: (b) => ringBase + 5 + 3 * b
    } : null;
    /* "Find rings" and "Listen" happen now: never part of undo, A/B or a preset */
    function settled(arr) {
      const c = arr.slice();
      if (R) { c[R.FIND] = 0; c[R.SOLO] = 0; }
      return c;
    }

    const state = spec.defaults.slice();
    const targetState = state.slice();
    const widgets = new Map();
    const pills = new Map();
    const leds = new Map();
    const toggles = new Map();
    const modPanels = new Map();

    /* Undo / Redo & A/B Compare */
    const undoStack = [targetState.slice()];
    let undoIdx = 0;
    let userEdited = false;
    const abSlots = [targetState.slice(), targetState.slice()];
    let abActive = 0;
    let undoBtn = null, redoBtn = null, abBtn = null, abCopyBtn = null;
    let presetModified = false;

    function updateUndoUi() {
      if (undoBtn) undoBtn.disabled = undoIdx <= 0;
      if (redoBtn) redoBtn.disabled = undoIdx >= undoStack.length - 1;
    }

    function pushUndoSnapshot() {
      userEdited = true;
      const cur = settled(targetState);
      const top = undoStack[undoIdx];
      let same = true;
      for (let i = 0; i < cur.length; i++) {
        if (Math.abs(cur[i] - top[i]) > 1e-4) { same = false; break; }
      }
      if (same) return;
      undoStack.splice(undoIdx + 1);
      undoStack.push(cur);
      if (undoStack.length > 40) undoStack.shift();
      undoIdx = undoStack.length - 1;
      abSlots[abActive] = cur.slice();
      updateUndoUi();
    }

    function markModified(flag) {
      presetModified = flag;
      const ps = document.getElementById('preset-select');
      if (ps) ps.style.fontStyle = flag ? 'italic' : 'normal';
    }

    function syncVisualForParam(id, val) {
      if (widgets.has(id)) widgets.get(id).render(val);
      if (leds.has(id)) leds.get(id).classList.toggle('on', val > 0.5);
      if (modPanels.has(id)) modPanels.get(id).classList.toggle('mod-off', val <= 0.5);
      if (toggles.has(id)) toggles.get(id).classList.toggle('active', val > 0.5);
      if (pills.has(id)) {
        pills.get(id).forEach((btn, idx) => btn.classList.toggle('active', Math.round(val) === idx));
      }
      if (id === 0) {
        const bb = document.getElementById('bypass-btn');
        if (bb) bb.classList.toggle('bypass-on', val > 0.5);
        const badge = document.getElementById('bypass-badge');
        if (badge) badge.classList.toggle('show', val > 0.5);
      }
    }

    function setParam(id, val, notify = true, wrapGesture = true) {
      state[id] = val;
      targetState[id] = val;
      syncVisualForParam(id, val);
      if (notify) {
        if (wrapGesture) postNative({ type: 'paramBegin', id });
        postNative({ type: 'param', id, value: val });
        if (wrapGesture) postNative({ type: 'paramEnd', id });
        markModified(true);
      }
    }

    const activeDrags = new Set();
    let morphing = false;
    function applyStateAnimated(arr) {
      for (let i = 0; i < Math.min(arr.length, state.length); i++) {
        if (!activeDrags.has(i)) targetState[i] = arr[i];
      }
      morphing = true;
    }

    function loadSnapshot(arr, notifyNative = true) {
      const values = arr.slice();
      if (R) { /* a search or a ring being listened to goes on: null is skipped by the plug-in */
        arr = arr.slice();
        arr[R.FIND] = targetState[R.FIND]; arr[R.SOLO] = targetState[R.SOLO];
        values[R.FIND] = null; values[R.SOLO] = null;
      }
      applyStateAnimated(arr);
      if (notifyNative) postNative({ type: 'loadPreset', values });
      if (genreSel && spec.aiTargetParamId !== undefined) {
        genreSel.value = Math.round(arr[spec.aiTargetParamId] || 0);
      }
      syncVisualForParam(0, arr[0] || 0);
    }

    /* Inject Pro Topbar Controls (A/B, A->B, Undo/Redo) right before Init/Bypass */
    const topCtrl = document.querySelector('.topbar-controls');
    const resetBtnEl = document.getElementById('reset-btn');
    if (topCtrl && resetBtnEl) {
      const abWrap = document.createElement('div');
      abWrap.className = 'ab-group';
      abWrap.innerHTML = `
        <button id="ab-toggle-btn" class="hw-btn mini active" type="button" title="Toggle A/B Comparison">A</button>
        <button id="ab-copy-btn" class="hw-btn mini" type="button" title="Copy Current State to Other Slot">A→B</button>
        <button id="undo-btn" class="hw-btn mini" type="button" title="Undo" disabled>↶</button>
        <button id="redo-btn" class="hw-btn mini" type="button" title="Redo" disabled>↷</button>
      `;
      topCtrl.insertBefore(abWrap, resetBtnEl);
      abBtn = document.getElementById('ab-toggle-btn');
      abCopyBtn = document.getElementById('ab-copy-btn');
      undoBtn = document.getElementById('undo-btn');
      redoBtn = document.getElementById('redo-btn');

      abBtn.addEventListener('click', () => {
        abSlots[abActive] = settled(state);
        abActive = 1 - abActive;
        abBtn.textContent = abActive === 0 ? 'A' : 'B';
        abCopyBtn.textContent = abActive === 0 ? 'A→B' : 'B→A';
        loadSnapshot(abSlots[abActive], true);
      });
      abCopyBtn.addEventListener('click', () => {
        abSlots[1 - abActive] = settled(state);
        abCopyBtn.classList.add('active');
        setTimeout(() => abCopyBtn.classList.remove('active'), 260);
      });
      undoBtn.addEventListener('click', () => {
        if (undoIdx > 0) {
          undoIdx--;
          loadSnapshot(undoStack[undoIdx], true);
          updateUndoUi();
        }
      });
      redoBtn.addEventListener('click', () => {
        if (undoIdx < undoStack.length - 1) {
          undoIdx++;
          loadSnapshot(undoStack[undoIdx], true);
          updateUndoUi();
        }
      });
      document.addEventListener('keydown', (e) => {
        if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
        const ae = document.activeElement;
        if (ae && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA' || ae.isContentEditable)) return;
        const k = (e.key || '').toLowerCase();
        if (k === 'z' && !e.shiftKey && undoIdx > 0) {
          e.preventDefault();
          undoIdx--;
          loadSnapshot(undoStack[undoIdx], true);
          updateUndoUi();
        } else if (((k === 'z' && e.shiftKey) || k === 'y') && undoIdx < undoStack.length - 1) {
          e.preventDefault();
          undoIdx++;
          loadSnapshot(undoStack[undoIdx], true);
          updateUndoUi();
        }
      });
    }

    /* Inject True-Peak Clip LED into OLED HUD */
    const hudGroups = document.querySelectorAll('.oled-hud .hud-group');
    let clipLed = null;
    let peakClipped = false;
    if (hudGroups.length >= 2) {
      clipLed = document.createElement('div');
      clipLed.className = 'clip-led';
      clipLed.title = 'True-Peak Clip Indicator (click to reset)';
      clipLed.innerHTML = '<span class="dot"></span><span>CLIP</span>';
      clipLed.addEventListener('click', () => {
        peakClipped = false;
        clipLed.classList.remove('clipped');
      });
      hudGroups[1].appendChild(clipLed);
    }

    /* Build Calibrated Analog VU Meters */
    const vuLeft = createVU(document.getElementById('vu-left-slot'), spec.vuLeftLabel || 'INPUT VU', false);
    const vuRight = createVU(document.getElementById('vu-right-slot'), spec.vuRightLabel || 'GAIN RED / OUT', !!spec.vuRightIsGR);

    /* Build Modules */
    const grid = document.getElementById('modules-grid');
    grid.style.gridTemplateColumns = spec.gridCols || `repeat(${spec.modules.length}, 1fr)`;

    spec.modules.forEach((mod) => {
      const panel = document.createElement('div');
      panel.className = 'mod-panel';
      const head = document.createElement('div');
      head.className = 'mod-head';
      head.innerHTML = `<span class="mod-title">${mod.title}</span>`;
      if (mod.powerId !== undefined) {
        const led = document.createElement('div');
        led.className = 'mod-led' + (state[mod.powerId] > 0.5 ? ' on' : '');
        led.title = 'Toggle Module Power';
        led.setAttribute('role', 'switch');
        led.tabIndex = 0;
        const togglePower = () => {
          setParam(mod.powerId, state[mod.powerId] > 0.5 ? 0 : 1);
          pushUndoSnapshot();
        };
        led.addEventListener('click', togglePower);
        led.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); togglePower(); } });
        leds.set(mod.powerId, led);
        modPanels.set(mod.powerId, panel);
        if (state[mod.powerId] <= 0.5) panel.classList.add('mod-off');
        head.appendChild(led);
      }
      panel.appendChild(head);

      if (mod.knobs && mod.knobs.length) {
        const row = document.createElement('div');
        row.className = 'knobs-row';
        mod.knobs.forEach((k) => {
          const w = createKnob(
            k,
            state,
            (id, v) => {
              targetState[id] = v;
              postNative({ type: 'param', id, value: v });
              markModified(true);
            },
            (id) => {
              activeDrags.add(id);
              postNative({ type: 'paramBegin', id });
            },
            (id) => {
              activeDrags.delete(id);
              postNative({ type: 'paramEnd', id });
            },
            () => pushUndoSnapshot()
          );
          widgets.set(k.id, w);
          row.appendChild(w.el);
        });
        panel.appendChild(row);
      }

      if (mod.toggles && mod.toggles.length) {
        const tr = document.createElement('div');
        tr.className = 'hw-toggle-row';
        mod.toggles.forEach((tg) => {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'hw-toggle-btn' + (state[tg.id] > 0.5 ? ' active' : '');
          btn.innerHTML = `<span class="t-led"></span><span>${tg.label}</span>`;
          btn.addEventListener('click', () => {
            setParam(tg.id, state[tg.id] > 0.5 ? 0 : 1);
            pushUndoSnapshot();
          });
          toggles.set(tg.id, btn);
          tr.appendChild(btn);
        });
        panel.appendChild(tr);
      }

      function addModeRow(modeCfg) {
        if (!modeCfg) return;
        const mp = document.createElement('div');
        mp.className = 'mode-pills';
        const btns = [];
        modeCfg.labels.forEach((txt, idx) => {
          const b = document.createElement('div');
          b.className = 'mode-pill' + (Math.round(state[modeCfg.id]) === idx ? ' active' : '');
          b.textContent = txt;
          b.tabIndex = 0;
          b.setAttribute('role', 'button');
          const pick = () => { setParam(modeCfg.id, idx); pushUndoSnapshot(); };
          b.addEventListener('click', pick);
          b.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
          mp.appendChild(b);
          btns.push(b);
        });
        pills.set(modeCfg.id, btns);
        panel.appendChild(mp);
      }
      addModeRow(mod.modes);
      addModeRow(mod.modes2);

      grid.appendChild(panel);
    });

    const rings = hasRings ? createRingBar(grid) : null;

    /* One row over the modules: Find rings, Amount, the rings that were found, Clear all */
    function createRingBar(before) {
      const bar = document.createElement('div');
      bar.className = 'ring-bar';
      bar.innerHTML = `
        <span class="mod-title">Rings</span>
        <button id="ring-find" class="ring-find" type="button" title="Listens for 3 seconds and marks tones that ring at the same place while the notes change"><span class="ring-fill"></span><span class="ring-find-txt">Find rings</span></button>
        <label class="ring-amount" title="How much of each cut is used">Amount <input id="ring-amount" type="range" min="0" max="100" step="1" aria-label="Ring amount"><span id="ring-amount-val"></span></label>
        <div id="ring-list" class="ring-list" role="group" aria-label="Rings that were found"></div>
        <span id="ring-note" class="ring-note" role="status"></span>
        <button id="ring-clear" class="hw-btn mini" type="button" title="Remove all ring cuts">Clear all</button>
      `;
      before.parentElement.insertBefore(bar, before);
      const find = bar.querySelector('#ring-find'), fill = bar.querySelector('.ring-fill');
      const findTxt = bar.querySelector('.ring-find-txt'), amount = bar.querySelector('#ring-amount');
      const amountVal = bar.querySelector('#ring-amount-val'), list = bar.querySelector('#ring-list');
      const note = bar.querySelector('#ring-note'), clear = bar.querySelector('#ring-clear');
      const IDLE = 'Finds tones that stand still while the notes change. Play the song and press Find rings.';
      let result = 0, noteUntil = 0, startedMs = 0, askUntil = 0, demoUntil = 0, wasListening = false, stopped = false, drawn = '';

      const chips = [];
      for (let b = 0; b < RINGS; b++) {
        const chip = document.createElement('span');
        chip.className = 'ring-chip';
        chip.innerHTML = '<button type="button" class="ring-on"></button><button type="button" class="ring-solo"><svg viewBox="0 0 12 12" width="11" height="11" aria-hidden="true"><path d="M1 4.5h2.2L6 2v8L3.2 7.5H1z" fill="currentColor"/><path d="M7.8 4a3 3 0 0 1 0 4M9.4 2.6a5 5 0 0 1 0 6.8" fill="none" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg></button>';
        const on = chip.querySelector('.ring-on'), solo = chip.querySelector('.ring-solo');
        on.addEventListener('click', () => { setParam(R.on(b), targetState[R.on(b)] > 0.5 ? 0 : 1); pushUndoSnapshot(); });
        solo.addEventListener('click', () => send(R.SOLO, Math.round(targetState[R.SOLO]) === b + 1 ? 0 : b + 1));
        list.appendChild(chip);
        chips.push({ chip, on, solo });
      }

      /* buttons, not sound settings: no automation gesture, and the preset stays unmodified */
      function send(id, v) {
        state[id] = v; targetState[id] = v;
        postNative({ type: 'param', id, value: v });
      }

      find.addEventListener('click', () => {
        userEdited = true; /* what was there before stays the first undo step */
        const stop = targetState[R.FIND] > 0.5;
        result = 0; askUntil = 0; stopped = stop;
        startedMs = performance.now();
        send(R.FIND, stop ? 0 : 1);
        if (!stop) send(R.SOLO, 0);
        demoUntil = !isNative && !stop ? startedMs + 3000 : 0;
      });
      let sliding = false;
      amount.addEventListener('input', () => {
        if (!sliding) { sliding = true; activeDrags.add(R.AMOUNT); postNative({ type: 'paramBegin', id: R.AMOUNT }); }
        setParam(R.AMOUNT, Number(amount.value), true, false);
      });
      amount.addEventListener('change', () => {
        if (sliding) { sliding = false; activeDrags.delete(R.AMOUNT); postNative({ type: 'paramEnd', id: R.AMOUNT }); }
        pushUndoSnapshot();
      });
      clear.addEventListener('click', () => {
        for (let b = 0; b < RINGS; b++) if (targetState[R.cut(b)] > 0) setParam(R.cut(b), 0);
        send(R.SOLO, 0);
        result = 0;
        pushUndoSnapshot();
      });

      function demoResult() { /* the page outside a DAW */
        [[412, 5.5], [1380, 7.5], [3150, 6]].forEach(([f, c], b) => {
          setParam(R.freq(b), f); setParam(R.cut(b), c); setParam(R.on(b), 1);
        });
        send(R.FIND, 0);
        result = RING_FOUND;
        pushUndoSnapshot();
      }

      function frameRings(ctx, W, H) {
        const now = performance.now();
        if (demoUntil && now >= demoUntil) { demoUntil = 0; demoResult(); }
        const st = targetState, tick = latestTick;
        const listening = st[R.FIND] > 0.5;
        const progress = isNative ? (tick.ringP || 0) : (demoUntil ? 1 - (demoUntil - now) / 3000 : 0);
        if (wasListening && !listening && isNative && !stopped) askUntil = now + 1000;
        if (listening) stopped = false;
        wasListening = listening;
        if (now < askUntil && tick.ring > RING_LISTENING) { /* its last word can arrive a moment after the parameters */
          askUntil = 0; result = tick.ring; noteUntil = now + 7000;
        }

        const amt = st[R.AMOUNT], solo = Math.round(st[R.SOLO]);
        let count = 0;
        for (let b = 0; b < RINGS; b++) if (st[R.cut(b)] > 0) count++;
        const speak = result === RING_HELD || result === RING_QUIET ? now < noteUntil : false;
        let text = '';
        if (listening) text = progress > 0 || now - startedMs < 1500 ? 'Listening\u2026 keep the song playing.' : 'Play the song: no sound has arrived yet.';
        else if (result === RING_HELD && (speak || !count)) text = 'Only one held note or chord so far. Play a part where the notes change and search again.';
        else if (result === RING_QUIET && (speak || !count)) text = 'No sound arrived. Play the song, then press Find rings.';
        else if (!count) text = result === RING_NONE ? 'Nothing rings here. Nothing was changed.' : IDLE;

        const key = [listening, Math.round(progress * 100), amt, solo, text].concat(st.slice(ringBase + 3)).join();
        if (key !== drawn) {
          drawn = key;
          find.classList.toggle('listening', listening);
          findTxt.textContent = listening ? 'Stop' : 'Find rings';
          fill.style.width = `${listening ? Math.round(progress * 100) : 0}%`;
          if (!sliding) amount.value = String(Math.round(amt));
          amountVal.textContent = `${Math.round(amt)}%`;
          note.textContent = text;
          note.style.display = text ? '' : 'none';
          list.style.display = text ? 'none' : '';
          clear.disabled = !count;
          chips.forEach(({ chip, on, solo: ear }, b) => {
            const cut = st[R.cut(b)], isOn = st[R.on(b)] > 0.5, hz = st[R.freq(b)];
            chip.style.display = cut > 0 ? '' : 'none';
            chip.classList.toggle('off', !isOn);
            chip.classList.toggle('solo', solo === b + 1);
            on.textContent = `${fmtHz(hz)} \u2212${Math.round(cut * amt / 100)}`;
            on.title = `${Math.round(hz)} Hz: ${isOn ? `cut by ${(cut * amt / 100).toFixed(1)} dB. Click to switch this cut off` : 'not cut. Click to switch this cut on'}`;
            on.setAttribute('aria-pressed', String(isOn));
            ear.title = solo === b + 1 ? 'Back to the full sound' : `Listen to ${Math.round(hz)} Hz alone (at a safe level, for up to 15 seconds)`;
            ear.setAttribute('aria-label', ear.title);
            ear.setAttribute('aria-pressed', String(solo === b + 1));
          });
        }

        /* the same rings in the display */
        ctx.save();
        for (let b = 0; b < RINGS; b++) {
          const cut = st[R.cut(b)];
          if (cut <= 0) continue;
          const x = freqToX(st[R.freq(b)], W), heard = solo === b + 1;
          ctx.globalAlpha = st[R.on(b)] > 0.5 ? 1 : 0.35;
          ctx.strokeStyle = ctx.fillStyle = heard ? '#ffffff' : '#ff7a86';
          ctx.lineWidth = heard ? 2 : 1.2;
          ctx.beginPath(); ctx.moveTo(x - 4, 0); ctx.lineTo(x + 4, 0); ctx.lineTo(x, 7); ctx.closePath(); ctx.fill();
          ctx.beginPath(); ctx.moveTo(x, 7); ctx.lineTo(x, 7 + (H - 14) * Math.min(1, (cut * amt / 100) / 14)); ctx.stroke();
        }
        ctx.restore();
      }
      return { frame: frameRings, reset() { result = 0; askUntil = 0; demoUntil = 0; stopped = true; state[R.FIND] = targetState[R.FIND] = 0; state[R.SOLO] = targetState[R.SOLO] = 0; } };
    }

    /* Preset Browser (Factory + User Presets persisted per plugin) */
    const presetSel = document.getElementById('preset-select');
    const presetPrev = document.getElementById('preset-prev');
    const presetNext = document.getElementById('preset-next');
    const flatPresets = [];
    const userKey = 'hr_user_presets_' + String(spec.id || spec.name || 'rack').toLowerCase().replace(/[^a-z0-9]+/g, '_');

    function loadUserPresets() {
      try {
        const raw = localStorage.getItem(userKey);
        const arr = raw ? JSON.parse(raw) : [];
        return Array.isArray(arr) ? arr.filter((x) => x && typeof x.name === 'string' && Array.isArray(x.values)) : [];
      } catch (_) {
        return [];
      }
    }
    function saveUserPresets(list) {
      try { localStorage.setItem(userKey, JSON.stringify(list)); } catch (_) {}
    }

    let userOptGroup = null;
    let userDelBtn = null;
    function syncDelBtn() {
      if (!userDelBtn || !presetSel) return;
      const pr = flatPresets[Number(presetSel.value)];
      userDelBtn.disabled = !(pr && pr._user);
    }

    function rebuildPresetSelect(selectIdx) {
      if (!presetSel) return;
      flatPresets.length = 0;
      presetSel.innerHTML = '';
      if (spec.presets && spec.presets.length) {
        spec.presets.forEach((group) => {
          const og = document.createElement('optgroup');
          og.label = group.category;
          group.items.forEach((item) => {
            const idx = flatPresets.length;
            flatPresets.push(item);
            const opt = document.createElement('option');
            opt.value = String(idx);
            opt.textContent = item.name;
            og.appendChild(opt);
          });
          presetSel.appendChild(og);
        });
      }
      const userList = loadUserPresets();
      if (userList.length) {
        userOptGroup = document.createElement('optgroup');
        userOptGroup.label = 'User Presets';
        userList.forEach((item) => {
          const idx = flatPresets.length;
          flatPresets.push({ name: item.name, values: item.values, _user: true });
          const opt = document.createElement('option');
          opt.value = String(idx);
          opt.textContent = '★ ' + item.name;
          userOptGroup.appendChild(opt);
        });
        presetSel.appendChild(userOptGroup);
      }
      if (selectIdx != null && selectIdx >= 0 && selectIdx < flatPresets.length) {
        presetSel.value = String(selectIdx);
      }
      syncDelBtn();
    }

    function applyPresetIndex(idx) {
      if (!flatPresets.length) return;
      const wrapped = (idx + flatPresets.length) % flatPresets.length;
      const pr = flatPresets[wrapped];
      if (presetSel) presetSel.value = String(wrapped);
      const next = spec.defaults.slice();
      if (pr.values) {
        if (Array.isArray(pr.values)) {
          for (let i = 0; i < Math.min(pr.values.length, next.length); i++) next[i] = pr.values[i];
        } else {
          Object.keys(pr.values).forEach((k) => { next[Number(k)] = pr.values[k]; });
        }
      }
      if (R) for (let i = ringBase; i < next.length; i++) next[i] = targetState[i]; /* rings belong to the recording, not to a preset */
      loadSnapshot(next, true);
      markModified(false);
      pushUndoSnapshot();
      syncDelBtn();
    }

    if (presetSel && spec.presets && spec.presets.length) {
      rebuildPresetSelect(0);
      presetSel.addEventListener('change', () => applyPresetIndex(Number(presetSel.value)));
      if (presetPrev) presetPrev.addEventListener('click', () => applyPresetIndex(Number(presetSel.value) - 1));
      if (presetNext) presetNext.addEventListener('click', () => applyPresetIndex(Number(presetSel.value) + 1));

      if (presetSel.parentElement && !document.getElementById('preset-save-btn')) {
        const saveBtn = document.createElement('button');
        saveBtn.id = 'preset-save-btn';
        saveBtn.type = 'button';
        saveBtn.className = 'hw-btn mini';
        saveBtn.title = 'Save current settings as a User Preset';
        saveBtn.textContent = '+Save';
        let savePop = null;
        saveBtn.addEventListener('click', () => {
          if (savePop && savePop.parentElement) { savePop.remove(); savePop = null; return; }
          savePop = document.createElement('div');
          savePop.className = 'hr-user-preset-pop';
          savePop.style.cssText = 'position:fixed;top:46px;right:14px;z-index:9999;display:flex;gap:6px;align-items:center;padding:8px 10px;border-radius:8px;background:#141821;border:1px solid rgba(255,196,92,0.55);box-shadow:0 8px 28px rgba(0,0,0,0.65);';
          const inp = document.createElement('input');
          inp.type = 'text';
          inp.maxLength = 48;
          inp.placeholder = 'Preset name…';
          inp.value = 'My Preset';
          inp.style.cssText = 'width:150px;padding:4px 7px;border-radius:4px;border:1px solid #475569;background:#0b0f17;color:#f8fafc;font-size:12px;';
          const ok = document.createElement('button');
          ok.type = 'button';
          ok.className = 'hw-btn mini';
          ok.textContent = 'Save';
          const cancel = document.createElement('button');
          cancel.type = 'button';
          cancel.className = 'hw-btn mini';
          cancel.textContent = '✕';
          const commitSave = () => {
            const clean = (inp.value || '').trim().slice(0, 48);
            if (clean) {
              const list = loadUserPresets().filter((x) => x.name !== clean);
              list.push({ name: clean, values: settled(state) });
              saveUserPresets(list);
              rebuildPresetSelect(flatPresets.length);
              const newIdx = flatPresets.findIndex((p) => p._user && p.name === clean);
              if (newIdx >= 0) presetSel.value = String(newIdx);
              markModified(false);
              syncDelBtn();
            }
            if (savePop) { savePop.remove(); savePop = null; }
          };
          ok.addEventListener('click', commitSave);
          cancel.addEventListener('click', () => { if (savePop) { savePop.remove(); savePop = null; } });
          inp.addEventListener('keydown', (ev) => {
            if (ev.key === 'Enter') { ev.preventDefault(); commitSave(); }
            else if (ev.key === 'Escape') { ev.preventDefault(); if (savePop) { savePop.remove(); savePop = null; } }
          });
          savePop.appendChild(inp);
          savePop.appendChild(ok);
          savePop.appendChild(cancel);
          document.body.appendChild(savePop);
          inp.focus();
          inp.select();
        });
        userDelBtn = document.createElement('button');
        userDelBtn.id = 'preset-del-btn';
        userDelBtn.type = 'button';
        userDelBtn.className = 'hw-btn mini';
        userDelBtn.title = 'Delete selected User Preset (click twice to confirm)';
        userDelBtn.textContent = '×';
        userDelBtn.disabled = true;
        let delConfirmTimer = 0;
        userDelBtn.addEventListener('click', () => {
          const pr = flatPresets[Number(presetSel.value)];
          if (!pr || !pr._user) return;
          if (!userDelBtn.dataset.armed) {
            userDelBtn.dataset.armed = '1';
            userDelBtn.textContent = 'Del?';
            clearTimeout(delConfirmTimer);
            delConfirmTimer = setTimeout(() => { delete userDelBtn.dataset.armed; userDelBtn.textContent = '×'; }, 2500);
            return;
          }
          clearTimeout(delConfirmTimer);
          delete userDelBtn.dataset.armed;
          userDelBtn.textContent = '×';
          const list = loadUserPresets().filter((x) => x.name !== pr.name);
          saveUserPresets(list);
          rebuildPresetSelect(0);
        });
        const anchor = presetNext || presetSel;
        anchor.insertAdjacentElement('afterend', userDelBtn);
        anchor.insertAdjacentElement('afterend', saveBtn);
      }
    }

    const genreSel = document.getElementById('ai-target-select');
    if (genreSel && spec.aiTargets) {
      spec.aiTargets.forEach((t, idx) => {
        const o = document.createElement('option');
        o.value = idx; o.textContent = t;
        genreSel.appendChild(o);
      });
      genreSel.value = Math.round(state[spec.aiTargetParamId] || 0);
      genreSel.addEventListener('change', () => {
        setParam(spec.aiTargetParamId, Number(genreSel.value));
        pushUndoSnapshot();
      });
    }

    /* Live-Listen Assistant Dock + Post-Listen Diagnostics & AI Intensity Macro */
    const aiBtn = document.getElementById('ai-assist-btn');
    const canvasWrap = document.querySelector('.oled-canvas-wrap');
    let demoAiMode = 0, demoAiStart = 0, demoAiDur = 3.0;
    let listenStartMs = 0; // Prevents 60fps-vs-30Hz native bridge auto-close race
    let preAiSnapshot = null;
    let aiResultSnapshot = null;
    let listenDock = null, progWrap = null, progFill = null, progMeta = null, applyNowBtn = null;
    let resStrip = null, aiBadgesEl = null, aiIntSlider = null, aiIntVal = null;

    if (canvasWrap) {
      const bypassBadge = document.createElement('div');
      bypassBadge.id = 'bypass-badge';
      bypassBadge.className = 'bypass-badge';
      bypassBadge.textContent = 'BYPASSED';
      canvasWrap.appendChild(bypassBadge);
    }

    if (canvasWrap && aiBtn) {
      listenDock = document.createElement('div');
      listenDock.className = 'listen-dock';
      listenDock.innerHTML = `
        <div class="listen-row">
          <div class="listen-title"><span class="ai-orb"></span><span>NON-LLM DSP LIVE LISTEN</span></div>
          <div class="listen-actions">
            <button class="listen-mode-btn quick" type="button">⚡ Quick Listen (3s)</button>
            <button class="listen-mode-btn full" type="button">◎ Full Track Scan (15s)</button>
            <button class="listen-mode-btn apply" type="button" style="display:none">✓ Stop &amp; Apply</button>
            <button class="listen-mode-btn cancel" type="button">✕</button>
          </div>
        </div>
        <div class="listen-progress-wrap">
          <div class="listen-bar"><div class="listen-bar-fill"></div></div>
          <div class="listen-meta">LISTENING 0.0s</div>
        </div>
        <div class="listen-results">
          <div class="ai-badges"></div>
          <div class="ai-intensity-wrap">
            <span class="hud-k">AI AMOUNT</span>
            <input class="ai-intensity-slider" type="range" min="0" max="100" value="100">
            <span class="ai-int-val" style="color:var(--accent);min-width:30px;">100%</span>
            <button class="listen-mode-btn cancel ai-done-btn" type="button">Done</button>
          </div>
        </div>
      `;
      canvasWrap.appendChild(listenDock);
      progWrap = listenDock.querySelector('.listen-progress-wrap');
      progFill = listenDock.querySelector('.listen-bar-fill');
      progMeta = listenDock.querySelector('.listen-meta');
      applyNowBtn = listenDock.querySelector('.listen-mode-btn.apply');
      resStrip = listenDock.querySelector('.listen-results');
      aiBadgesEl = listenDock.querySelector('.ai-badges');
      aiIntSlider = listenDock.querySelector('.ai-intensity-slider');
      aiIntVal = listenDock.querySelector('.ai-int-val');

      function showAiResults(afterArr, tick) {
        aiResultSnapshot = afterArr.slice();
        if (resStrip && aiBadgesEl) {
          const lufs = (tick && tick.lufsS !== undefined) ? tick.lufsS.toFixed(1) : '-10.0';
          const crest = (tick && tick.crest !== undefined && tick.crest > 0.1) ? tick.crest.toFixed(1) : '8.5';
          const corr = (tick && tick.corr !== undefined) ? (tick.corr >= 0 ? '+' : '') + tick.corr.toFixed(2) : '+0.85';
          aiBadgesEl.innerHTML = `
            <span class="ai-badge">LUFS ${lufs}</span>
            <span class="ai-badge">CREST ${crest} dB</span>
            <span class="ai-badge">CORR ${corr}</span>
          `;
          if (aiIntSlider) aiIntSlider.value = '100';
          if (aiIntVal) aiIntVal.textContent = '100%';
          resStrip.classList.add('active');
          listenDock.classList.add('open');
        }
      }

      if (aiIntSlider) {
        aiIntSlider.addEventListener('input', () => {
          if (!preAiSnapshot || !aiResultSnapshot) return;
          const t = Number(aiIntSlider.value) / 100;
          if (aiIntVal) aiIntVal.textContent = `${Math.round(t * 100)}%`;
          const blended = preAiSnapshot.map((v0, i) => {
            if (isRing(i)) return targetState[i];
            const v1 = aiResultSnapshot[i];
            if (v1 === undefined) return v0;
            // Stepped params (power/mode) switch cleanly at t >= 0.5
            const isStepped = (i === 0 || i === spec.aiTargetParamId || leds.has(i) || pills.has(i) || toggles.has(i));
            return isStepped ? (t >= 0.5 ? v1 : v0) : (v0 + (v1 - v0) * t);
          });
          loadSnapshot(blended, true);
        });
      }

      listenDock.querySelector('.ai-done-btn').addEventListener('click', () => {
        resStrip.classList.remove('active');
        listenDock.classList.remove('open');
        pushUndoSnapshot();
      });

      function startListen(mode) {
        preAiSnapshot = state.slice();
        if (resStrip) resStrip.classList.remove('active');
        listenStartMs = performance.now();
        aiBtn.classList.add('listening');
        progWrap.classList.add('active');
        applyNowBtn.style.display = 'inline-block';
        if (isNative) {
          postNative({ type: mode === 2 ? 'aiStartFull' : 'aiStartQuick' });
        } else {
          demoAiMode = mode;
          demoAiDur = mode === 2 ? 15.0 : 3.0;
          demoAiStart = performance.now();
        }
      }

      function finishListen(apply) {
        aiBtn.classList.remove('listening');
        progWrap.classList.remove('active');
        applyNowBtn.style.display = 'none';
        demoAiMode = 0;
        listenStartMs = 0;
        if (apply) {
          if (isNative) {
            postNative({ type: 'aiApplyNow' });
          } else if (spec.demoAiPreset) {
            const g = genreSel ? Number(genreSel.value) : 0;
            const next = spec.demoAiPreset(g, state);
            applyStateAnimated(next);
            showAiResults(next, latestTick);
          }
        } else {
          if (isNative) postNative({ type: 'aiCancel' });
          if (resStrip) resStrip.classList.remove('active');
          listenDock.classList.remove('open');
        }
      }

      aiBtn.addEventListener('click', () => {
        listenDock.classList.toggle('open');
      });
      listenDock.querySelector('.listen-mode-btn.quick').addEventListener('click', () => startListen(1));
      listenDock.querySelector('.listen-mode-btn.full').addEventListener('click', () => startListen(2));
      applyNowBtn.addEventListener('click', () => finishListen(true));
      listenDock.querySelector('.listen-mode-btn.cancel').addEventListener('click', () => finishListen(false));

      // Expose hook for native state push right after AI finishes
      spec._showAiResults = showAiResults;
    }

    const bypassBtn = document.getElementById('bypass-btn');
    if (bypassBtn) {
      bypassBtn.addEventListener('click', () => {
        const nv = state[0] > 0.5 ? 0 : 1;
        setParam(0, nv);
        pushUndoSnapshot();
      });
    }

    const resetBtn = document.getElementById('reset-btn');
    if (resetBtn) {
      resetBtn.addEventListener('click', () => {
        loadSnapshot(spec.defaults, false);
        if (rings) rings.reset();
        postNative({ type: 'reset' });
        if (presetSel && flatPresets.length) presetSel.value = '0';
        markModified(false);
        pushUndoSnapshot();
      });
    }

    /* 60fps OLED Canvas Renderer + Interactive EQ Node Dragging */
    const canvas = document.getElementById('oled-canvas');
    const ctx = canvas.getContext('2d');
    let latestTick = {
      pkL: 0.18, pkR: 0.17, lufsM: -11.4, lufsS: -10.8, corr: 0.84, width: 0.38,
      grC: -2.1, grM: -1.4, grS1: 0.0, grS2: -1.4, tube: 0.52, ai: 0, aiP: 0, crest: 8.6, sib: 0.32,
      t4: [-16, -18, -21, -24],
      spec: new Array(32).fill(-38)
    };
    const peakHoldSpec = new Array(32).fill(-58);
    let phase = 0;

    /* Cache theme colors & gradient outside 60fps loop */
    const bodyStyle = getComputedStyle(document.body);
    const cachedAccent = bodyStyle.getPropertyValue('--accent').trim() || '#38e8ff';
    const cachedAccent2 = bodyStyle.getPropertyValue('--accent-2').trim() || '#f4be5e';
    let cachedGrad = null, cachedGradH = 0;

    function resizeCanvas() {
      const rect = canvas.parentElement.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const cw = Math.max(1, Math.floor(rect.width));
      const ch = Math.max(1, Math.floor(rect.height));
      canvas.width = Math.floor(cw * dpr);
      canvas.height = Math.floor(ch * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      cachedGradH = 0;
    }
    if (window.ResizeObserver) {
      new ResizeObserver(resizeCanvas).observe(canvas.parentElement);
    } else {
      window.addEventListener('resize', resizeCanvas);
    }
    resizeCanvas();

    /* Interactive Direct-Manipulation EQ Nodes on OLED */
    let hoveredNode = null, draggedNode = null;
    if (spec.eqNodes && spec.eqNodes.length) {
      const dbSpan = spec.eqDbSpan || 10;
      const yScale = spec.eqYScale || 0.38;

      function nodePos(node, W, H) {
        const x = freqToX(node.hz, W);
        const y = H * 0.5 - (state[node.id] / dbSpan) * (H * yScale);
        return [x, y];
      }

      function hitTestNode(mx, my) {
        const W = canvas.clientWidth, H = canvas.clientHeight;
        let best = null, bestD = 16;
        for (const node of spec.eqNodes) {
          const [nx, ny] = nodePos(node, W, H);
          const d = Math.hypot(mx - nx, my - ny);
          if (d < bestD) { bestD = d; best = node; }
        }
        return best;
      }

      canvas.addEventListener('pointermove', (e) => {
        const rect = canvas.getBoundingClientRect();
        const mx = e.clientX - rect.left, my = e.clientY - rect.top;
        if (draggedNode) {
          const H = canvas.clientHeight || 1;
          const rawDb = ((H * 0.5 - my) / (H * yScale)) * dbSpan;
          const nv = Math.max(draggedNode.min, Math.min(draggedNode.max, rawDb));
          state[draggedNode.id] = nv;
          targetState[draggedNode.id] = nv;
          syncVisualForParam(draggedNode.id, nv);
          postNative({ type: 'param', id: draggedNode.id, value: nv });
          markModified(true);
          return;
        }
        hoveredNode = hitTestNode(mx, my);
        canvas.style.cursor = hoveredNode ? 'ns-resize' : 'default';
      });

      canvas.addEventListener('pointerdown', (e) => {
        const rect = canvas.getBoundingClientRect();
        const hit = hitTestNode(e.clientX - rect.left, e.clientY - rect.top);
        if (!hit) return;
        draggedNode = hit;
        activeDrags.add(hit.id);
        canvas.setPointerCapture(e.pointerId);
        postNative({ type: 'paramBegin', id: hit.id });
      });

      function endNodeDrag() {
        if (!draggedNode) return;
        const id = draggedNode.id;
        draggedNode = null;
        activeDrags.delete(id);
        postNative({ type: 'paramEnd', id });
        pushUndoSnapshot();
      }
      canvas.addEventListener('pointerup', endNodeDrag);
      canvas.addEventListener('pointercancel', endNodeDrag);
      canvas.addEventListener('lostpointercapture', endNodeDrag);
      canvas.addEventListener('dblclick', (e) => {
        const rect = canvas.getBoundingClientRect();
        const hit = hitTestNode(e.clientX - rect.left, e.clientY - rect.top);
        if (!hit) return;
        setParam(hit.id, hit.def !== undefined ? hit.def : 0);
        pushUndoSnapshot();
      });
    }

    let awaitingNativeAiResult = false;
    window.__hrApplyState = (arr) => {
      const searched = R && targetState[R.FIND] > 0.5 && arr[R.FIND] <= 0.5;
      applyStateAnimated(arr);
      if (searched) pushUndoSnapshot();
      if (!userEdited && undoStack.length <= 1) {
        undoStack[0] = settled(targetState);
        abSlots[0] = settled(targetState);
        abSlots[1] = settled(targetState);
        undoIdx = 0;
        updateUndoUi();
      }
      if (genreSel && spec.aiTargetParamId !== undefined) {
        genreSel.value = Math.round(arr[spec.aiTargetParamId] || 0);
      }
      syncVisualForParam(0, arr[0] || 0);
      if (awaitingNativeAiResult && spec._showAiResults) {
        awaitingNativeAiResult = false;
        spec._showAiResults(arr, latestTick);
      }
    };
    window.__hrTick = (t) => { latestTick = t; };

    if (isNative) postNative({ type: 'getState' });

    const elLufs = document.getElementById('hud-lufs');
    const elPeak = document.getElementById('hud-peak');
    const elCorr = document.getElementById('hud-corr');
    const elGr   = document.getElementById('hud-gr');
    const elTubeGlow = document.getElementById('tube-glow');
    const elTubeRead = document.getElementById('tube-read');

    /* Integrated LUFS (EBU R128 2-pass: -70 LUFS absolute gate + -10 LU relative gate, click to reset) */
    let elIntLufs = null;
    const INT_MIN_DB = -70, INT_BINS = 77; // -70..+6 LUFS in 1 dB bins
    const intHist = new Uint32Array(INT_BINS);
    let intLastSampleMs = 0;
    let peakHoldDb = -80.0;
    function computeRelGatedIntLufs() {
      let sumAbs = 0, cntAbs = 0;
      for (let b = 0; b < INT_BINS; b++) {
        if (intHist[b]) {
          sumAbs += intHist[b] * Math.pow(10, (INT_MIN_DB + b + 0.5) / 10);
          cntAbs += intHist[b];
        }
      }
      if (!cntAbs) return null;
      const ungated = 10 * Math.log10(sumAbs / cntAbs);
      const relGate = ungated - 10.0;
      let sumRel = 0, cntRel = 0;
      for (let b = 0; b < INT_BINS; b++) {
        const binDb = INT_MIN_DB + b + 0.5;
        if (intHist[b] && binDb >= relGate) {
          sumRel += intHist[b] * Math.pow(10, binDb / 10);
          cntRel += intHist[b];
        }
      }
      return cntRel ? 10 * Math.log10(sumRel / cntRel) : ungated;
    }
    let elDr = null;
    if (elLufs && elLufs.parentElement && elLufs.parentElement.parentElement) {
      const intStat = document.createElement('div');
      intStat.className = 'hud-stat';
      intStat.style.cursor = 'pointer';
      intStat.title = 'Integrated LUFS (R128 gated, click to reset)';
      intStat.innerHTML = '<span class="hud-k">INT</span><span id="hud-lufs-int" class="hud-v">--.- LUFS</span>';
      elLufs.parentElement.insertAdjacentElement('afterend', intStat);
      elIntLufs = intStat.querySelector('#hud-lufs-int');
      intStat.addEventListener('click', () => {
        intHist.fill(0);
        if (elIntLufs) elIntLufs.textContent = '--.- LUFS';
      });
      const drStat = document.createElement('div');
      drStat.className = 'hud-stat';
      drStat.title = 'Dynamic Range / Crest Factor (peak-to-RMS punch in dB)';
      drStat.innerHTML = '<span class="hud-k">DR</span><span id="hud-dr" class="hud-v">--.- dB</span>';
      intStat.insertAdjacentElement('afterend', drStat);
      elDr = drStat.querySelector('#hud-dr');
    }
    if (elPeak && elPeak.parentElement) {
      elPeak.parentElement.style.cursor = 'pointer';
      elPeak.parentElement.title = 'True-Peak Hold (click to reset)';
      elPeak.parentElement.addEventListener('click', () => {
        peakHoldDb = -80.0;
        peakClipped = false;
        if (clipLed) clipLed.classList.remove('clipped');
      });
    }

    const GRID_FREQS = [60, 250, 1000, 4000, 12000];
    const GRID_LBLS  = ['60Hz', '250Hz', '1kHz', '4kHz', '12kHz'];

    function frame() {
      phase += 0.045;

      /* Smooth knob animation */
      if (morphing) {
        let still = false;
        for (let i = 0; i < state.length; i++) {
          const diff = targetState[i] - state[i];
          if (Math.abs(diff) > 0.02) {
            state[i] += diff * 0.24;
            still = true;
          } else {
            state[i] = targetState[i];
          }
          syncVisualForParam(i, state[i]);
        }
        morphing = still;
      }

      /* Live Demo telemetry when viewed in browser (outside DAW) */
      if (!isNative) {
        const beat = Math.pow(0.5 + 0.5 * Math.sin(phase * 2.2), 3);
        const s = latestTick.spec;
        for (let i = 0; i < 32; i++) {
          const tilt = -14 - i * 0.55;
          const kick = i < 6 ? beat * 11 : 0;
          const vocal = (i > 12 && i < 23) ? Math.sin(phase * 1.4 + i * 0.5) * 4.2 : 0;
          const air = i > 24 ? Math.cos(phase * 2.1 + i) * 2.8 : 0;
          s[i] = tilt + kick + vocal + air;
        }
        latestTick.pkL = 0.42 + beat * 0.36;
        latestTick.pkR = 0.40 + beat * 0.33;
        latestTick.lufsM = -9.8 + beat * 2.1;
        latestTick.lufsS = -9.4 + Math.sin(phase * 0.3) * 0.6;
        latestTick.corr = 0.78 + Math.sin(phase * 0.7) * 0.12;
        latestTick.width = 0.36 + beat * 0.14;
        latestTick.grC = -(1.5 + beat * 3.0);
        const shaveActive = (state[32] > 0.5 && state[33] > 0.5);
        latestTick.grS1 = shaveActive ? -(0.4 + beat * (state[33] / 100) * 2.4) : 0.0;
        latestTick.grS2 = -(0.8 + beat * 2.1);
        latestTick.grM = latestTick.grS1 + latestTick.grS2;
        latestTick.tube = 0.42 + beat * 0.45;
        latestTick.t4 = [
          -14 + beat * 3,
          -17 + Math.sin(phase * 0.8) * 1.5,
          -19 + Math.cos(phase * 0.9) * 1.5,
          -22 + Math.sin(phase * 1.2) * 1.8
        ];
      }

      /* Update Calibrated Analog VUs & Vacuum Tube */
      const pkLDb = 20 * Math.log10(Math.max(1e-4, latestTick.pkL));
      const pkRDb = 20 * Math.log10(Math.max(1e-4, latestTick.pkR));
      const pkDb = Math.max(pkLDb, pkRDb);
      if (pkDb > peakHoldDb) peakHoldDb = pkDb;
      if (pkDb > -0.1 && !peakClipped) {
        peakClipped = true;
        if (clipLed) clipLed.classList.add('clipped');
      }
      const nowMs = performance.now();
      if (nowMs - intLastSampleMs >= 100) {
        intLastSampleMs = nowMs;
        const mLufs = (latestTick.lufsM !== undefined) ? latestTick.lufsM : latestTick.lufsS;
        if (isFinite(mLufs) && mLufs >= INT_MIN_DB) {
          const bin = Math.max(0, Math.min(INT_BINS - 1, Math.floor(mLufs - INT_MIN_DB)));
          intHist[bin] += 1;
        }
      }
      vuLeft.setDb(spec.vuRightIsGR ? pkDb : pkLDb);
      const rightDb = spec.vuRightIsGR ? (latestTick.grC + latestTick.grM) : pkRDb;
      vuRight.setDb(rightDb);

      if (elLufs) elLufs.textContent = `${latestTick.lufsS.toFixed(1)} LUFS`;
      if (elIntLufs) {
        const intDb = computeRelGatedIntLufs();
        if (intDb !== null) elIntLufs.textContent = `${intDb.toFixed(1)} LUFS`;
      }
      if (elDr && latestTick.crest !== undefined && latestTick.crest > 0.1) {
        elDr.textContent = `${latestTick.crest.toFixed(1)} dB`;
        elDr.style.color = latestTick.crest < 5.0 ? '#f59e0b' : '';
      }
      if (elPeak) elPeak.textContent = `${peakHoldDb.toFixed(1)} dBTP`;
      if (elCorr) {
        elCorr.textContent = spec.hudCorrIsWidth
          ? `${Math.round((latestTick.width || 0) * 100)}%`
          : `${latestTick.corr >= 0 ? '+' : ''}${latestTick.corr.toFixed(2)}`;
      }
      if (elGr) elGr.textContent = `${(latestTick.grC + latestTick.grM).toFixed(1)} dB`;
      if (elTubeGlow) elTubeGlow.style.opacity = (0.28 + latestTick.tube * 0.72).toFixed(2);
      if (elTubeRead) elTubeRead.textContent = spec.tubeReadFmt ? spec.tubeReadFmt(latestTick) : `${Math.round(28 + latestTick.tube * 68)}% WARMTH`;

      if (spec.onTick) spec.onTick(state, latestTick);

      /* Draw OLED Display */
      const W = canvas.clientWidth, H = canvas.clientHeight;
      ctx.clearRect(0, 0, W, H);

      /* Exact Log-Frequency & dB Grid */
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.055)';
      ctx.lineWidth = 1;
      for (let g = 1; g < 4; g++) {
        const y = (H / 4) * g;
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
      }
      ctx.fillStyle = 'rgba(217, 203, 184, 0.36)';
      ctx.font = '9px SF Mono, monospace';
      GRID_FREQS.forEach((hz, idx) => {
        const x = freqToX(hz, W);
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
        ctx.fillText(GRID_LBLS[idx], x + 4, H - 5);
      });

      /* 32-band holographic spectrum (exact log-Hz X, matched smooth fill+stroke + peak hold) */
      const sp = latestTick.spec || [];
      if (sp.length === 32) {
        if (!cachedGrad || cachedGradH !== H) {
          cachedGrad = ctx.createLinearGradient(0, 0, 0, H);
          cachedGrad.addColorStop(0, cachedAccent + '66');
          cachedGrad.addColorStop(0.65, cachedAccent + '1c');
          cachedGrad.addColorStop(1, 'rgba(0,0,0,0)');
          cachedGradH = H;
        }
        const ptsX = new Array(32), ptsY = new Array(32);
        for (let i = 0; i < 32; i++) {
          const val = sp[i];
          if (val > peakHoldSpec[i]) peakHoldSpec[i] = val;
          else peakHoldSpec[i] += (-58 - peakHoldSpec[i]) * 0.015;
          ptsX[i] = freqToX(SPEC_FREQS[i], W);
          const norm = Math.max(0, Math.min(1, (val + 58) / 56));
          ptsY[i] = H - norm * (H - 14) - 4;
        }

        /* Peak-hold ghost trace */
        ctx.beginPath();
        for (let i = 0; i < 32; i++) {
          const pnorm = Math.max(0, Math.min(1, (peakHoldSpec[i] + 58) / 56));
          const py = H - pnorm * (H - 14) - 4;
          if (i === 0) ctx.moveTo(ptsX[i], py);
          else ctx.quadraticCurveTo(ptsX[i - 1], (H - Math.max(0, Math.min(1, (peakHoldSpec[i - 1] + 58) / 56)) * (H - 14) - 4), (ptsX[i - 1] + ptsX[i]) * 0.5, (py + (H - Math.max(0, Math.min(1, (peakHoldSpec[i - 1] + 58) / 56)) * (H - 14) - 4)) * 0.5);
        }
        ctx.strokeStyle = cachedAccent + '38';
        ctx.lineWidth = 1;
        ctx.stroke();

        /* Main spectrum smooth fill */
        ctx.beginPath();
        ctx.moveTo(ptsX[0], H);
        ctx.lineTo(ptsX[0], ptsY[0]);
        for (let i = 1; i < 32; i++) {
          ctx.quadraticCurveTo(ptsX[i - 1], ptsY[i - 1], (ptsX[i - 1] + ptsX[i]) * 0.5, (ptsY[i - 1] + ptsY[i]) * 0.5);
        }
        ctx.lineTo(ptsX[31], ptsY[31]);
        ctx.lineTo(ptsX[31], H);
        ctx.closePath();
        ctx.fillStyle = cachedGrad;
        ctx.fill();

        /* Matched smooth stroke */
        ctx.beginPath();
        ctx.moveTo(ptsX[0], ptsY[0]);
        for (let i = 1; i < 32; i++) {
          ctx.quadraticCurveTo(ptsX[i - 1], ptsY[i - 1], (ptsX[i - 1] + ptsX[i]) * 0.5, (ptsY[i - 1] + ptsY[i]) * 0.5);
        }
        ctx.lineTo(ptsX[31], ptsY[31]);
        ctx.strokeStyle = cachedAccent;
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }

      if (spec.drawOverlay) {
        spec.drawOverlay(ctx, W, H, state, latestTick, cachedAccent, cachedAccent2, phase, { freqToX, hoveredNode, draggedNode });
      }

      if (rings) rings.frame(ctx, W, H);

      /* Floating Tooltip for Hovered / Dragged Interactive EQ Node */
      const activeNode = draggedNode || hoveredNode;
      if (activeNode) {
        const dbSpan = spec.eqDbSpan || 10;
        const yScale = spec.eqYScale || 0.38;
        const nx = freqToX(activeNode.hz, W);
        const ny = H * 0.5 - (state[activeNode.id] / dbSpan) * (H * yScale);
        const hzTxt = activeNode.hz >= 1000 ? `${(activeNode.hz / 1000).toFixed(1)}k` : `${activeNode.hz}Hz`;
        const v = state[activeNode.id];
        const txt = `${hzTxt}  ${v > 0.05 ? '+' : ''}${v.toFixed(1)} dB`;
        ctx.save();
        ctx.font = 'bold 9.5px SF Mono, monospace';
        const tw = ctx.measureText(txt).width + 12;
        const tx = Math.max(6, Math.min(W - tw - 6, nx - tw * 0.5));
        const ty = Math.max(6, ny - 26);
        ctx.fillStyle = 'rgba(7, 11, 18, 0.92)';
        ctx.strokeStyle = cachedAccent2;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(tx, ty, tw, 18, 4);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = '#fff5e0';
        ctx.fillText(txt, tx + 6, ty + 12);
        ctx.restore();
      }

      /* Live-Listen Progress & DSP Telemetry (with 600ms grace window preventing native auto-close race) */
      if (listenDock && progWrap) {
        if (isNative) {
          if (latestTick.ai > 0) {
            awaitingNativeAiResult = true;
            aiBtn.classList.add('listening');
            listenDock.classList.add('open');
            progWrap.classList.add('active');
            applyNowBtn.style.display = 'inline-block';
            progFill.style.width = `${Math.round((latestTick.aiP || 0) * 100)}%`;
            const modeTag = latestTick.ai === 2 ? 'FULL SCAN' : 'QUICK LISTEN';
            const sigWarn = (pkDb < -55) ? ' · PLAY AUDIO' : '';
            progMeta.textContent = `${modeTag} ${(latestTick.aiSec || 0).toFixed(1)}s · CREST ${(latestTick.crest || 0).toFixed(1)}dB · ${latestTick.lufsS.toFixed(1)} LUFS${sigWarn}`;
          } else if (aiBtn.classList.contains('listening') && (performance.now() - listenStartMs) > 600) {
            aiBtn.classList.remove('listening');
            progWrap.classList.remove('active');
            applyNowBtn.style.display = 'none';
            if (!awaitingNativeAiResult) listenDock.classList.remove('open');
          }
        } else if (demoAiMode > 0) {
          const elap = (performance.now() - demoAiStart) * 0.001;
          const pct = Math.min(1, elap / demoAiDur);
          progFill.style.width = `${Math.round(pct * 100)}%`;
          const modeTag = demoAiMode === 2 ? 'FULL SCAN' : 'QUICK LISTEN';
          progMeta.textContent = `${modeTag} ${elap.toFixed(1)}s / ${demoAiDur.toFixed(0)}s · ${latestTick.lufsS.toFixed(1)} LUFS`;
          if (pct >= 1) {
            demoAiMode = 0;
            aiBtn.classList.remove('listening');
            progWrap.classList.remove('active');
            applyNowBtn.style.display = 'none';
            if (spec.demoAiPreset) {
              const g = genreSel ? Number(genreSel.value) : 0;
              const next = spec.demoAiPreset(g, state);
              applyStateAnimated(next);
              if (spec._showAiResults) spec._showAiResults(next, latestTick);
            } else {
              listenDock.classList.remove('open');
            }
          }
        }
      }

      /* AI Scanning laser sweep */
      if (latestTick.ai || demoAiMode > 0) {
        const scanX = ((Math.sin(phase * 2.8) * 0.5 + 0.5)) * W;
        const sg = ctx.createLinearGradient(scanX - 40, 0, scanX + 40, 0);
        sg.addColorStop(0, 'transparent');
        sg.addColorStop(0.5, cachedAccent + 'aa');
        sg.addColorStop(1, 'transparent');
        ctx.fillStyle = sg;
        ctx.fillRect(scanX - 40, 0, 80, H);
      }

      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  return { boot, freqToX, xToFreq };
})();
