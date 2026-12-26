/* Hypnomix · shared helpers. Classic scripts on one namespace so index.html opens from file:// */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  /* seeded RNG (mulberry32) so mock audio looks identical on every load */
  HX.rng = function (seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  };
  HX.hash = function (s) { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; };

  /* the viewer's layout (dock hidden, bottom panel tab, Follow) in localStorage; every read and write is guarded, so a page without storage still works */
  HX.prefs = {
    get(k, d) { try { const v = localStorage.getItem('hx.pref.' + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem('hx.pref.' + k, JSON.stringify(v)); } catch (e) {} },
  };

  HX.clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
  HX.lerp = (a, b, t) => a + (b - a) * t;
  HX.dbToGain = (db) => (db <= -192 ? 0 : Math.pow(10, db / 20));
  HX.gainToDb = (g) => (g <= 0.0000001 ? -193 : 20 * Math.log10(g));
  /* Ardour's fader law (gain_to_slider_position): +6 dB at the top, log-ish below */
  HX.dbToPos = function (db) {
    const g = HX.dbToGain(db);
    if (g === 0) return 0;
    return Math.pow((6 * Math.log2(g) + 192) / 198, 8);
  };
  HX.posToDb = function (pos) {
    if (pos <= 0) return -193;
    const g = Math.pow(2, (Math.pow(pos, 1 / 8) * 198 - 192) / 6);
    return HX.clamp(HX.gainToDb(g), -193, 6);
  };
  HX.fmtDb = function (db, signed) {
    if (db <= -120) return '-∞';
    const s = (Math.round(db * 10) / 10).toFixed(1);
    return signed && db > 0 ? '+' + s : s;
  };
  HX.fmtDelta = (d, unit) => (d > 0 ? '+' : d < 0 ? '−' : '±') + Math.abs(Math.round(d * 10) / 10).toFixed(1) + (unit || '');
  HX.fmtPan = function (p) {
    if (Math.abs(p) < 0.005) return 'C';
    return Math.round(Math.abs(p) * 50) + (p < 0 ? 'L' : 'R');
  };
  /* How a plug-in is called on the page. The name in the engine (small m) stays its identifier; people read
     "HypnoMix Chorus". The maker: ours for our own plug-ins (six of their files carry the engine's stock credit), the
     name its file gives for everybody else's, and nothing where the engine knows none. */
  HX.plugName = (n) => String(n == null ? '' : n).replace(/^hypnomix(?= )/i, 'HypnoMix');
  HX.plugMaker = (p) => {
    const by = String((p && (p.creator || p.maker)) || '').trim();
    if (/^hypnomix\b/i.test(by) || /^HypnoMix /i.test(String((p && p.name) || '')) || /urn:hypnomix:/.test(String((p && p.uniqueId) || ''))) return 'HypnoMix';
    return /^unknown$/i.test(by) ? '' : by;
  };
  HX.esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  /* tiny element builder: h('div.cls#id', {attrs}, children...) */
  HX.h = function (sel, attrs, ...kids) {
    let m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    /* 'button.btn.primary big' (a space where a dot was meant) used to match nothing and give a bare <div>:
       read the space as a dot. Only tried when the selector did not match, so the usual path costs nothing more. */
    if (!m && /\s/.test(sel)) m = sel.trim().replace(/\s+/g, '.').match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const el = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => { if (t === '.') el.classList.add(n); else el.id = n; });
    if (attrs) for (const k in attrs) {
      const v = attrs[k];
      if (v == null || v === false) continue;
      if (k === 'style' && typeof v === 'object') { for (const sk in v) { if (v[sk] == null) continue; if (sk.startsWith('--')) el.style.setProperty(sk, v[sk]); else el.style[sk] = v[sk]; } }
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'html') el.innerHTML = v;
      else if (k === 'text') el.textContent = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const k of kids.flat()) if (k != null && k !== false) el.append(k.nodeType ? k : document.createTextNode(k));
    return el;
  };
  HX.$ = (s, r) => (r || document).querySelector(s);
  HX.$$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  /* event bus */
  const subs = {};
  HX.on = (ev, fn) => { (subs[ev] = subs[ev] || []).push(fn); return () => (subs[ev] = subs[ev].filter((f) => f !== fn)); };
  const isFocusableEl = (el) => {
    if (!el || el.disabled || el.hidden) return false;
    if (el.closest && el.closest('[hidden]')) return false;
    if (el.getAttribute && el.getAttribute('tabindex') === '-1') return false;
    const tag = String(el.tagName || el.tag || '').toUpperCase();
    const isNative = tag === 'BUTTON' || tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA' || tag === 'A';
    if (isNative) {
      if (tag === 'A' && el.getAttribute && el.getAttribute('href') == null && el.href == null) return false;
      return typeof el.tabIndex !== 'number' || el.tabIndex >= 0 || el.tag != null;
    }
    if (typeof el.tabIndex === 'number') return el.tabIndex >= 0;
    const ti = el.getAttribute && el.getAttribute('tabindex');
    return ti != null && Number(ti) >= 0;
  };
  const docHasFocusable = () => {
    const root = typeof document !== 'undefined' ? (document.body || document.documentElement) : null;
    const qa = (typeof document !== 'undefined' && typeof document.querySelectorAll === 'function' && ((s) => document.querySelectorAll(s)))
      || (root && typeof root.querySelectorAll === 'function' && ((s) => root.querySelectorAll(s)));
    if (!qa) return false;
    const sels = ['a', 'button', 'input', 'select', 'textarea', '.cell-k', '[tabindex]'];
    for (let i = 0; i < sels.length; i++) {
      let list;
      try { list = qa(sels[i]); } catch (_) { list = null; }
      if (!list) continue;
      for (let j = 0; j < list.length; j++) {
        if (isFocusableEl(list[j])) return true;
      }
    }
    return false;
  };
  HX.tabTogglesView = (el, popOpen) => {
    if (popOpen) return false;
    if (!el || el === document.body || el === document.documentElement) return !docHasFocusable();
    const tag = String(el.tagName || el.tag || '').toUpperCase();
    if (tag === 'CANVAS') return !(typeof el.tabIndex === 'number' && el.tabIndex >= 0);
    return !!(el.dataset && el.dataset.tabSurface);
  };
  /* a crash autosave waits while the transport plays or records, unless the engine has session_autosave (0.4.0: safe during playback) */
  HX.autosaveWaitsForTransport = (T, toolList) => !!(T && (T.playing || T.recording)) && !(Array.isArray(toolList) && toolList.includes('session_autosave'));
  const emitWarned = new Set();
  const emitSafe = (ev, f, args) => {
    try { f(...args); } catch (err) {
      const k = ev + '|' + (f.name || String(f).slice(0, 80));
      if (!emitWarned.has(k)) { emitWarned.add(k); if (typeof console !== 'undefined' && console.error) console.error('HX.emit ' + ev + ' handler failed:', err); }
    }
  };
  HX.emit = (ev, data) => { (subs[ev] || []).slice().forEach((f) => emitSafe(ev, f, [data])); (subs['*'] || []).slice().forEach((f) => emitSafe('*', f, [ev, data])); };

  /* hi-dpi canvas sizing; returns ctx scaled to CSS pixels */
  HX.fitCanvas = function (cv, w, h) {
    w = Math.max(1, Math.round(w)); h = Math.max(1, Math.round(h));
    /* a browser refuses a canvas past about 32767 px a side or its area limit (a drawing that tall, such as the lanes
       of a few hundred tracks, would go blank): the pixel ratio comes down to fit, the picture a little softer */
    const dpr = Math.min(window.devicePixelRatio || 1, 2, 30000 / Math.max(w, h), Math.sqrt(1e8 / (w * h)));
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
      cv.style.width = w + 'px'; cv.style.height = h + 'px';
    }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return ctx;
  };
  /* which elements are on screen (a meter scrolled out of view is not drawn): IntersectionObserver keeps el._vis */
  const vio = (() => { try { return new IntersectionObserver((es) => es.forEach((e) => { e.target._vis = e.isIntersecting; })); } catch (e) { return null; } })();
  HX.watchVisible = (el) => { if (vio) vio.observe(el); };
  HX.unwatchVisible = (el) => { if (vio) vio.unobserve(el); };
  HX.isVisible = (el) => el._vis !== false;   // unknown (not reported yet, or no observer) counts as visible
  HX.css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  /* vertical drag on a value; onDelta(dyPixels, fine) */
  HX.dragY = function (el, onStart, onDelta, onEnd) {
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      el.setPointerCapture(e.pointerId);
      let lastY = e.clientY;
      onStart && onStart(e);
      const move = (ev) => { const dy = lastY - ev.clientY; lastY = ev.clientY; onDelta(dy, ev.shiftKey, ev); };
      const up = (ev) => { el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', up); el.removeEventListener('pointercancel', up); onEnd && onEnd(ev); };
      el.addEventListener('pointermove', move);
      el.addEventListener('pointerup', up);
      el.addEventListener('pointercancel', up);
    });
  };

  HX.toast = function (msg, ms, opts) {
    const t = HX.$('#toast');
    if (!t) return;
    const o = (opts && typeof opts === 'object') ? opts : null;
    const acts = [];
    if (o && Array.isArray(o.actions)) {
      o.actions.forEach((a) => { if (a && a.label) acts.push(a); });
    } else if (o && o.action && o.action.label) {
      acts.push(o.action);
    }
    if (t.classList && t.classList.toggle) {
      t.classList.toggle('subtle', !!(o && o.subtle));
      t.classList.toggle('has-action', acts.length > 0);
    }
    if (acts.length) {
      t.textContent = '';
      const span = HX.h('span.toast-msg', null, String(msg));
      const btns = acts.map((act) => HX.h('button.toast-act', {
        type: 'button',
        onclick: (e) => {
          if (e && e.stopPropagation) e.stopPropagation();
          clearTimeout(HX.toast._t);
          t.hidden = true;
          if (typeof act.onClick === 'function') act.onClick();
        },
      }, String(act.label)));
      t.append(span, ...btns);
    } else {
      t.textContent = msg;
    }
    t.hidden = false;
    clearTimeout(HX.toast._t);
    HX.toast._t = setTimeout(() => { t.hidden = true; }, ms || (acts.length ? 4800 : 1800));
  };

  /* ── dialogs ──
     HX.dialog({ title, body, buttons: [{ label, value, kind, focus }], cancel }) → a promise of the chosen button's value
     (cancel: Esc, a click outside). Focus starts on the button marked `focus` (the safe one). Tab and Shift+Tab go round
     every control of the dialog in page order (a name box, check boxes, the buttons) and stay inside it. Enter and Space
     press the FOCUSED button only (never a default one); in a text box Space types a space and on a check box it ticks
     it. Enter in a single-line text box (a name, a search) submits: it presses the dialog's OK button (the one whose
     value is true, else the primary one) when it has one, and does nothing when it has none (never Cancel, never a
     dangerous button by guess); Enter while an input method is composing is left to it. The page's own shortcuts are dead while a dialog is open (HX.modalOpen), and focus
     goes back to where it was. */
  HX.dialog = function (o) {
    return new Promise((resolve) => {
      const before = document.activeElement;
      const ov = HX.h('div.overlay.hx-confirm', { role: 'alertdialog', 'aria-modal': 'true' });
      const id = 'hxd' + Math.random().toString(36).slice(2, 8);
      ov.setAttribute('aria-labelledby', id);
      const done = (v) => { ov.remove(); document.removeEventListener('keydown', key, true); try { before && before.focus && before.focus(); } catch (e) {} resolve(v); };
      const btns = (o.buttons || [{ label: 'OK', value: true }]).map((b) => HX.h('button.btn' + (b.kind ? '.' + b.kind : ''), { type: 'button', onclick: () => done(b.value) }, b.label));
      const first = (o.buttons || []).findIndex((b) => b.focus);
      /* the dialog's controls in page order, looked up on each Tab (the body can change) */
      const ring = () => [...ov.querySelectorAll('button, input, select, textarea, a[href], [tabindex]')]
        .filter((el) => !el.disabled && el.tabIndex >= 0 && !el.closest('[hidden]'));
      const isTextBox = (el) => String(el.tagName || el.tag || '').toLowerCase() === 'input'
        && ['', 'text', 'search', 'url', 'email', 'number'].includes(String(el.type || (el.getAttribute && el.getAttribute('type')) || '').toLowerCase());
      const key = (e) => {
        if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); done(o.cancel); return; }
        if (e.key === 'Tab') {                         // every control in page order, round and round, kept inside the dialog (also where the browser's own Tab skips buttons)
          e.stopPropagation(); e.preventDefault();
          const list = ring(), i = list.indexOf(document.activeElement);
          if (list.length) list[i < 0 ? (e.shiftKey ? list.length - 1 : 0) : (i + (e.shiftKey ? -1 : 1) + list.length) % list.length].focus();
          return;
        }
        if (e.key === 'Enter' || e.key === ' ') {      // the focused button does its own click; a text box types the space (Enter submits), a check box ticks
          e.stopPropagation();
          const t = document.activeElement;
          if (btns.includes(document.activeElement)) return;
          if (t && ov.contains(t) && t.matches && t.matches('button')) return;                  // a button in the body of the dialog, too
          if (e.key === 'Enter' && !e.isComposing && t && ov.contains(t) && isTextBox(t)) {
            e.preventDefault();
            const bs = o.buttons || [];
            let okIdx = bs.findIndex((b) => b.value === true);
            if (okIdx < 0) okIdx = bs.findIndex((b) => b.kind === 'primary');
            if (okIdx >= 0 && btns[okIdx]) btns[okIdx].click();
            return;
          }
          if (e.key === ' ' && t && ov.contains(t) && t.matches && t.matches('input, textarea, select')) return;
          e.preventDefault();
          return;
        }
        if (!e.metaKey && !e.ctrlKey) e.stopPropagation();
      };
      ov.append(HX.h('div.confirm', null, HX.h('h3#' + id, null, o.title), HX.h('div.confirm-body', null, ...[].concat(o.body || []).map((p) => (p && p.nodeType ? p : HX.h('p', null, p)))), HX.h('div.row', null, btns)));
      ov.addEventListener('pointerdown', (e) => { if (e.target === ov) done(o.cancel); });
      document.body.append(ov);
      document.addEventListener('keydown', key, true);
      (btns[first >= 0 ? first : 0]).focus();
    });
  };
  /* things a Save, a scan or a closing page must put back first (the Assistant's Hear it, the Review's A/B flip):
     HX.onEnd(fn) adds one; HX.endAuditions(why) runs them all and waits for every one, a failing one included */
  const endHooks = [];
  HX.onEnd = (fn) => { endHooks.push(fn); };
  HX.endAuditions = (why) => Promise.all(endHooks.map((fn) => Promise.resolve().then(() => fn(why)).catch(() => {}))).then(() => undefined);

  /* a dialog, the shortcuts list, a clip menu, the colour swatches or a popover is open: the page's keys (play, mute, delete a clip…) do nothing */
  const MODAL_SEL_NO_PICKER = '#su, .hx-confirm, .connect-pop, .clip-menu, .hx-swatches, .hx-more-pop:not([hidden]), .rv-wiki-ov:not([hidden]), .dev-win-ov, .cr-part-ov, .sv-modal-backdrop, #helpOverlay:not([hidden]), #listenOverlay:not([hidden]), #exportOverlay:not([hidden]), #settingsOverlay:not([hidden]), #appOverlay:not([hidden]), .hx-open-ov:not([hidden]), .ct-dlg-back:not([hidden]), #grooveDrummerOverlay:not([hidden]), #cmdPaletteOverlay:not([hidden]), #hxPromptDialogOverlay:not([hidden]), #hxRangeSecOverlay:not([hidden]), #hxAskAiSelectionModal';
  HX.modalOpen = () => !!document.querySelector(MODAL_SEL_NO_PICKER + ', .ct-pop:not([hidden])');
  /* the Chord Track's chord picker is open and nothing else is (app.js lets Undo / Redo through for it) */
  HX.onlyChordPickerOpen = () => !!document.querySelector('.ct-pop:not([hidden])') && !document.querySelector(MODAL_SEL_NO_PICKER);

  /* ── Universal single-row button toolbar with right-end "More ▾" overflow folder ──
     Enforces single-row layout (never jumps to a 2nd row): any trailing controls that would
     overflow the bar's width are moved live (preserving IDs, state & handlers) into a "More ▾"
     folder popover pinned to the right edge, and restored automatically as width expands. */
  const overflowBars = new Set();
  let overflowHooksBound = false;
  function isBarOverflowing(barEl) {
    if (!barEl) return false;
    const cw = barEl.clientWidth;
    if (barEl.scrollWidth > cw + 1) return true;
    if (typeof barEl.getBoundingClientRect !== 'function') return false;
    const barRect = barEl.getBoundingClientRect();
    if (!barRect || barRect.width <= 0) return false;
    const cs = typeof getComputedStyle === 'function' ? getComputedStyle(barEl) : null;
    const padL = cs ? (parseFloat(cs.paddingLeft) || 0) : 0;
    const padR = cs ? (parseFloat(cs.paddingRight) || 0) : 0;
    const gap = cs ? (parseFloat(cs.columnGap || cs.gap) || 0) : 0;
    const kids = barEl.children ? Array.from(barEl.children) : [];
    let visCount = 0;
    let sumW = 0;
    for (let i = 0; i < kids.length; i++) {
      const ch = kids[i];
      if (!ch || ch.hidden) continue;
      if (typeof getComputedStyle === 'function' && getComputedStyle(ch).display === 'none') continue;
      const r = typeof ch.getBoundingClientRect === 'function' ? ch.getBoundingClientRect() : null;
      if (!r || (r.width <= 0 && r.height <= 0)) continue;
      const isSpacer = !!(ch.classList && (ch.classList.contains('hx-bar-spacer') || ch.classList.contains('arr-break') || ch.classList.contains('pr-top-spacer')));
      if (!isSpacer && (r.left < barRect.left - 0.5 || r.right > barRect.right + 0.5)) return true;
      if (!isSpacer) sumW += r.width;
      visCount++;
    }
    if (visCount > 0) {
      const needed = sumW + Math.max(0, visCount - 1) * gap + padL + padR;
      if (needed > cw + 0.5) return true;
    }
    return false;
  }
  function closeAllOverflowPops(exceptPop) {
    overflowBars.forEach((st) => {
      if (st.pop && st.pop !== exceptPop && !st.pop.hidden) st.close();
    });
  }
  /* Moving a control into or out of the More folder takes it out of the page for a moment, and the browser then
     drops the focus: the button a closed window had just given the focus back to was left without it, and the next
     Tab began at the top of the page. */
  function focusInside(bar, pop) {
    const a = document.activeElement;
    if (!a || a === document.body || typeof a.focus !== 'function') return null;
    return ((bar.contains && bar.contains(a)) || (pop.contains && pop.contains(a))) ? a : null;
  }
  function keepFocus(el, pop, moreBtn) {
    if (!el || document.activeElement === el || !el.isConnected) return;
    const inClosedFolder = pop.hidden && pop.contains && pop.contains(el);
    const to = inClosedFolder ? moreBtn : el;
    try { to.focus({ preventScroll: true }); } catch (_) {}
  }
  function reflowAllOverflowBars() {
    overflowBars.forEach((st) => {
      if (!st.bar || !st.bar.isConnected) {
        if (st.ro) st.ro.disconnect();
        if (st.mo) st.mo.disconnect();
        overflowBars.delete(st);
        return;
      }
      st.reflow();
    });
  }
  /* after a view switch: only a bar whose width changed since its last fit needs re-fitting (a hidden bar is skipped) */
  function reflowResizedOverflowBars() {
    overflowBars.forEach((st) => {
      if (!st.bar || !st.bar.isConnected) {
        if (st.ro) st.ro.disconnect();
        if (st.mo) st.mo.disconnect();
        overflowBars.delete(st);
        return;
      }
      (st.reflowIfResized || st.reflow)();
    });
  }
  function ensureOverflowGlobalHooks() {
    if (overflowHooksBound || typeof document === 'undefined') return;
    overflowHooksBound = true;
    document.addEventListener('pointerdown', (e) => {
      if (e && e.target && e.target.closest && e.target.closest('.top-pop[data-portaled-from-more="1"]')) return;
      overflowBars.forEach((st) => {
        if (!st.pop || st.pop.hidden) return;
        if (st.wrap.contains(e.target) || st.pop.contains(e.target)) return;
        st.close();
      });
    }, true);
    document.addEventListener('keydown', (e) => {
      if ((HX.modalOpen() && e.key !== 'Escape') || (HX.noEngineScreen && HX.noEngineScreen())) return;
      if (e.key === 'Escape') closeAllOverflowPops(null);
    });
    if (typeof window !== 'undefined' && window.addEventListener) {
      let rt = null;
      window.addEventListener('resize', () => {
        clearTimeout(rt);
        rt = setTimeout(reflowAllOverflowBars, 40);
      });
    }
    if (HX.on) {
      HX.on('theme', () => setTimeout(reflowAllOverflowBars, 50));
      HX.on('view', () => setTimeout(reflowResizedOverflowBars, 40));
      HX.on('scale', () => setTimeout(reflowAllOverflowBars, 40));
      HX.on('layoutMode', () => { reflowAllOverflowBars(); setTimeout(reflowAllOverflowBars, 50); });
      HX.on('emulator', () => setTimeout(reflowAllOverflowBars, 40));
    }
    if (document.fonts && document.fonts.ready && typeof document.fonts.ready.then === 'function') {
      document.fonts.ready.then(() => setTimeout(reflowAllOverflowBars, 0));
    }
  }

  HX.bindToolbarOverflow = function (barEl, opts) {
    if (!barEl || typeof document === 'undefined') return null;
    if (barEl._hxOverflow) { barEl._hxOverflow.reflow(); return barEl._hxOverflow; }
    ensureOverflowGlobalHooks();
    const o = opts || {};
    const keepFirst = Math.max(0, o.keepFirst != null ? o.keepFirst : 1);
    const labelText = o.label || 'More';
    const showCount = o.showCount === true;
    barEl.classList.add('hx-single-row');

    const moreBtn = HX.h('button.hx-more-btn', {
      type: 'button',
      'aria-haspopup': 'true',
      'aria-expanded': 'false',
      'data-info': o.info || (labelText + ' toolbar controls'),
    }, labelText + ' ▾');
    const morePop = HX.h('div.hx-more-pop', {
      hidden: true,
      role: 'menu',
      'aria-label': 'More toolbar controls',
    });
    const moreWrap = HX.h('div.hx-more-wrap', { hidden: true }, moreBtn, morePop);
    barEl.append(moreWrap);

    const items = [];
    let inReflow = false;
    let lastW = -1;
    let st = null;

    const adoptChildren = () => {
      Array.from(barEl.children || []).forEach((ch) => {
        if (ch === moreWrap) return;
        if (!items.includes(ch)) items.push(ch);
      });
      for (let i = items.length - 1; i >= 0; i--) {
        const el = items[i];
        if (!el || (el.parentNode !== barEl && el.parentNode !== morePop)) items.splice(i, 1);
      }
    };

    const positionPop = () => {
      if (morePop.hidden) return;
      const r = moreBtn.getBoundingClientRect();
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 800;
      morePop.style.left = '';
      morePop.style.right = Math.max(8, Math.round(vw - r.right)) + 'px';
      morePop.style.top = Math.round(r.bottom + 5) + 'px';
      morePop.style.bottom = '';
      morePop.style.maxHeight = Math.max(160, vh - 24) + 'px';
      morePop.style.overflowY = 'auto';
      const pr = morePop.getBoundingClientRect();
      if (pr.bottom > vh - 12 && r.top > pr.height + 16) {
        morePop.style.top = '';
        morePop.style.bottom = Math.round(vh - r.top + 5) + 'px';
      } else if (pr.bottom > vh - 12) {
        morePop.style.top = Math.max(12, Math.round(vh - pr.height - 12)) + 'px';
      }
      if (pr.left < 8) {
        morePop.style.right = '';
        morePop.style.left = '8px';
      }
    };

    const close = () => {
      morePop.hidden = true;
      moreBtn.classList.remove('on');
      moreBtn.setAttribute('aria-expanded', 'false');
    };
    const open = () => {
      closeAllOverflowPops(morePop);
      morePop.hidden = false;
      moreBtn.classList.add('on');
      moreBtn.setAttribute('aria-expanded', 'true');
      positionPop();
    };
    moreBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (morePop.hidden) open(); else close();
    });

    const reflow = (force) => {
      if (inReflow || !barEl.isConnected || !barEl.children || typeof barEl.insertBefore !== 'function') return;
      const cw = barEl.clientWidth;
      if (cw < 40) return; /* hidden view or headless mock */
      if (!force && Math.abs(cw - lastW) < 2) return;
      lastW = cw;
      inReflow = true;
      if (st && st.mo) st.mo.disconnect();
      const hadFocus = focusInside(barEl, morePop);
      try {
        const wasOpen = !morePop.hidden;
        /* opts.dropWhenTight: a kept, nice-to-have item (the top bar's logo) that steps aside when the bar still
           overflows with everything else in More ▾; it is shown again on every reflow and measured afresh */
        const tightEl = o.dropWhenTight ? barEl.querySelector(o.dropWhenTight) : null;
        if (tightEl) tightEl.classList.remove('hx-squeezed');
        adoptChildren();
        /* Restore non-secondary items back to barEl before moreWrap in original order;
           items tagged data-hx-more="1" stay cleanly inside the More ▾ popdown */
        let moved = 0;
        const primary = [];
        items.forEach((el) => {
          if (el && el.dataset && el.dataset.hxMore === '1') {
            morePop.appendChild(el);
            moved++;
          } else primary.push(el);
        });
        /* a control that already stands in its place is not taken out and put back: that costs a button its focus
           and a text field its cursor */
        for (let i = primary.length - 1, next = moreWrap; i >= 0; i--) {
          const el = primary[i];
          if (el.parentNode !== barEl || el.nextSibling !== next) barEl.insertBefore(el, next);
          next = el;
        }
        moreWrap.hidden = moved === 0;
        if (!isBarOverflowing(barEl)) {
          moreBtn.textContent = (showCount && moved > 0) ? (labelText + ' (' + moved + ') ▾') : (labelText + ' ▾');
          if (moved === 0) close();
          else if (wasOpen) positionPop();
          return;
        }
        /* Overflowing: reveal right-end More ▾ folder and batch-move trailing primary items right-to-left
           using a single pre-measurement pass to avoid O(N^2) forced synchronous layouts. */
        moreWrap.hidden = false;
        const barRight = barEl.getBoundingClientRect ? barEl.getBoundingClientRect().right : 0;
        const moreW = (moreWrap.getBoundingClientRect ? moreWrap.getBoundingClientRect().width : 0) || 64;
        const gapPx = (typeof getComputedStyle === 'function') ? (parseFloat(getComputedStyle(barEl).columnGap || getComputedStyle(barEl).gap) || 4) : 4;
        let overflowPx = Math.max(0, (barEl.scrollWidth || 0) - (barEl.clientWidth || 0));
        if (barRight > 0 && moreWrap.getBoundingClientRect) {
          const mr = moreWrap.getBoundingClientRect().right;
          if (mr - barRight > overflowPx) overflowPx = mr - barRight;
        }
        const candidates = [];
        for (let i = primary.length - 1; i >= keepFirst; i--) {
          const el = primary[i];
          if (!el || el.hidden) continue;
          if (el.dataset && el.dataset.pin === '1') continue;
          if (el.classList && (el.classList.contains('hx-bar-spacer') || el.classList.contains('arr-break') || el.classList.contains('pr-top-spacer') || el.classList.contains('appbar-sep'))) continue;
          const ew = el.getBoundingClientRect ? el.getBoundingClientRect().width : (el.offsetWidth || 0);
          if (ew > 0 || !el.getBoundingClientRect) candidates.push({ el, w: ew + gapPx });
        }
        let freed = 0;
        let idx = 0;
        if (overflowPx > 1 && candidates.length) {
          const frag = (typeof document !== 'undefined' && document.createDocumentFragment) ? document.createDocumentFragment() : null;
          const batch = [];
          while (idx < candidates.length && freed < overflowPx + 4) {
            batch.push(candidates[idx].el);
            freed += candidates[idx].w || moreW;
            idx++;
          }
          for (let b = batch.length - 1; b >= 0; b--) {
            if (frag) frag.appendChild(batch[b]);
            else morePop.insertBefore(batch[b], morePop.firstChild);
            moved++;
          }
          if (frag) morePop.insertBefore(frag, morePop.firstChild);
        }
        /* Final safety pass (at most 1-2 items if flex shrinking differed slightly) */
        while (idx < candidates.length && isBarOverflowing(barEl)) {
          morePop.insertBefore(candidates[idx].el, morePop.firstChild);
          moved++;
          idx++;
        }
        /* Reclaim pass: if the pre-measured batch over-moved an item (e.g., because of a flex
           margin or wide group), pull leading non-forced items back while they fit cleanly. */
        while (moved > 0 && morePop.firstChild) {
          const cand = morePop.firstChild;
          if (cand.dataset && cand.dataset.hxMore === '1') break;
          barEl.insertBefore(cand, moreWrap);
          if (isBarOverflowing(barEl)) {
            morePop.insertBefore(cand, morePop.firstChild);
            break;
          }
          moved--;
        }
        if (moved === 0) {
          moreWrap.hidden = true;
          close();
        } else {
          moreBtn.textContent = showCount ? (labelText + ' (' + moved + ') ▾') : (labelText + ' ▾');
          if (wasOpen) positionPop();
        }
        if (tightEl && isBarOverflowing(barEl)) tightEl.classList.add('hx-squeezed');
      } finally {
        keepFocus(hadFocus, morePop, moreBtn);
        if (st && st.mo) {
          st.mo.takeRecords();
          st.mo.observe(barEl, { childList: true });
        }
        inReflow = false;
      }
    };

    const rafFn = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    let roPending = false;
    st = { bar: barEl, wrap: moreWrap, btn: moreBtn, pop: morePop, reflow: () => reflow(true), reflowIfResized: () => reflow(false), close, ro: null, mo: null };
    if (typeof ResizeObserver === 'function') {
      st.ro = new ResizeObserver(() => {
        if (roPending) return;
        roPending = true;
        rafFn(() => { roPending = false; reflow(false); });
      });
      st.ro.observe(barEl);
    }
    if (typeof MutationObserver === 'function') {
      st.mo = new MutationObserver((muts) => {
        if (inReflow) return;
        const external = muts.some((m) => Array.from(m.addedNodes || []).some((n) => n !== moreWrap && !items.includes(n)));
        if (external) reflow(true);
      });
      st.mo.observe(barEl, { childList: true });
    }
    barEl._hxOverflow = st;
    overflowBars.add(st);
    rafFn(() => reflow(true));
    return st;
  };
  HX.reflowToolbars = reflowAllOverflowBars;
  HX.reflowToolbarsIfResized = reflowResizedOverflowBars;

  HX.timeStr = function (sec) {
    const m = Math.floor(sec / 60), s = sec - m * 60;
    return m + ':' + (s < 10 ? '0' : '') + s.toFixed(3);
  };
  HX.bbtStr = function (beats) {
    if (HX.grid) return HX.grid.bbt(beats);   /* the tempo map's bars (js/tempogrid.js) */
    const bar = Math.floor(beats / 4) + 1;
    const beat = Math.floor(beats % 4) + 1;
    const six = Math.floor((beats % 1) * 4) + 1;
    return bar + '. ' + beat + '. ' + six;
  };

  /* WKWebView-safe async modal prompt (replaces window.prompt which returns null in macOS WKWebView) */
  HX.promptDialog = function (opts) {
    const o = (typeof opts === 'string') ? { title: opts, label: opts } : (opts || {});
    if (typeof document === 'undefined' || !document.body) return Promise.resolve(null);
    return new Promise((resolve) => {
      const ov = HX.h('div.overlay#hxPromptDialogOverlay', {
        role: 'dialog',
        'aria-modal': 'true',
        'aria-label': String(o.title || 'Input'),
        style: 'position:fixed;inset:0;z-index:1200;background:rgba(0,0,0,0.52);display:flex;align-items:center;justify-content:center;',
      });
      const initVal = o.defaultValue != null ? String(o.defaultValue) : (o.value != null ? String(o.value) : '');
      const inp = o.multiline
        ? HX.h('textarea#hxPromptDialogInput', {
            rows: '5',
            placeholder: String(o.placeholder || ''),
            style: 'width:100%;padding:8px 10px;border-radius:7px;border:1px solid var(--line2,#374357);background:var(--bg0,#0f1217);color:var(--tx0,#f2f5fa);font-family:var(--mono,monospace);font-size:12px;resize:vertical;',
          })
        : HX.h('input#hxPromptDialogInput', {
            type: 'text',
            value: initVal,
            placeholder: String(o.placeholder || ''),
            style: 'width:100%;padding:8px 10px;border-radius:7px;border:1px solid var(--line2,#374357);background:var(--bg0,#0f1217);color:var(--tx0,#f2f5fa);font-size:13px;',
          });
      if (o.multiline && initVal) inp.value = initVal;
      const prevFocus = document.activeElement;
      let done = false;
      const finish = (val) => {
        if (done) return;
        done = true;
        document.removeEventListener('keydown', onKey, true);
        ov.remove();
        if (prevFocus && typeof prevFocus.focus === 'function' && prevFocus.isConnected) {
          try { prevFocus.focus(); } catch (_) {}
        }
        resolve(val);
      };
      const onKey = (e) => {
        if (e.isComposing) return;
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(null); }
        else if (e.key === 'Enter' && (!o.multiline || e.metaKey || e.ctrlKey)) {
          if (document.activeElement && document.activeElement.tagName === 'BUTTON') return;
          e.preventDefault(); e.stopPropagation(); finish(inp.value);
        }
      };
      document.addEventListener('keydown', onKey, true);
      const box = HX.h('div.hx-prompt-box', {
        style: 'width:min(420px,calc(100vw - 32px));background:var(--bg1,#171b24);color:var(--tx0,#f2f5fa);border:1px solid var(--line2,#374357);border-radius:10px;padding:14px 16px;box-shadow:0 16px 40px rgba(0,0,0,0.45);display:flex;flex-direction:column;gap:10px;',
      },
        HX.h('div', { style: 'display:flex;align-items:center;justify-content:space-between;gap:8px;' },
          HX.h('strong', { style: 'font-size:13px;' }, String(o.title || 'Enter value')),
          HX.h('button.btn.ghost.sm', { type: 'button', 'aria-label': 'Cancel', onclick: () => finish(null) }, '×')),
        o.label ? HX.h('label', { for: 'hxPromptDialogInput', style: 'font-size:12px;color:var(--tx2,#9aa4b8);' }, String(o.label)) : null,
        inp,
        HX.h('div', { style: 'display:flex;justify-content:flex-end;gap:8px;margin-top:2px;' },
          HX.h('button.btn.sm', { type: 'button', onclick: () => finish(null) }, 'Cancel'),
          HX.h('button.btn.primary.sm#hxPromptDialogOk', { type: 'button', onclick: () => finish(inp.value) }, String(o.okLabel || o.confirmLabel || 'OK'))));
      ov.addEventListener('click', (e) => { if (e.target === ov) finish(null); });
      ov.appendChild(box);
      document.body.appendChild(ov);
      setTimeout(() => { try { inp.focus(); if (inp.select) inp.select(); } catch (_) {} }, 10);
    });
  };
})();
