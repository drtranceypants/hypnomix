/* Hypnomix Studio · Themes & per-theme color schemes (accents).
   5 themes (data-theme on <html>, localStorage hx_theme):
     dark (Studio Dark, default), midnight (Deep Midnight), slate (Cool Slate),
     light (Daylight), paper (Warm Paper).
   6 color schemes (data-scheme on <html>, localStorage hx_scheme):
     amber (default), cyan, emerald, violet, rose, cobalt. */
(function () {
  const HX = window.HX || (window.HX = {});

  const THEME_KEY = 'hx_theme';
  const LEGACY_THEME_KEY = 'hx.theme';
  const SCHEME_KEY = 'hx_scheme';

  const THEMES = [
    { id: 'dark',     label: 'Studio Dark',   light: false },
    { id: 'midnight', label: 'Deep Midnight', light: false },
    { id: 'slate',    label: 'Cool Slate',    light: false },
    { id: 'light',    label: 'Daylight',      light: true  },
    { id: 'paper',    label: 'Warm Paper',    light: true  },
  ];

  const SCHEMES = [
    { id: 'amber',   label: 'Amber',   swatch: '#e0895d' },
    { id: 'cyan',    label: 'Cyan',    swatch: '#5cc8d8' },
    { id: 'emerald', label: 'Emerald', swatch: '#5bc98c' },
    { id: 'violet',  label: 'Violet',  swatch: '#b098f0' },
    { id: 'rose',    label: 'Rose',    swatch: '#f07b94' },
    { id: 'cobalt',  label: 'Cobalt',  swatch: '#6fa3f5' },
  ];

  const THEME_IDS = new Set(THEMES.map((t) => t.id));
  const SCHEME_IDS = new Set(SCHEMES.map((s) => s.id));
  const LIGHT_THEMES = new Set(THEMES.filter((t) => t.light).map((t) => t.id));

  function readStorage(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
  }
  function writeStorage(key, val) {
    try { localStorage.setItem(key, val); } catch (e) {}
  }

  function isLightTheme(t) {
    return LIGHT_THEMES.has(t || getTheme());
  }

  function getTheme() {
    const cur = document.documentElement.dataset.theme;
    if (THEME_IDS.has(cur)) return cur;
    const saved = readStorage(THEME_KEY) || readStorage(LEGACY_THEME_KEY);
    if (THEME_IDS.has(saved)) return saved;
    return 'dark';
  }

  function getScheme() {
    const cur = document.documentElement.dataset.scheme;
    if (SCHEME_IDS.has(cur)) return cur;
    const saved = readStorage(SCHEME_KEY);
    if (SCHEME_IDS.has(saved)) return saved;
    return 'amber';
  }

  let popEl = null;
  let anchorEl = null;
  let zoomPopEl = null;
  let zoomAnchorEl = null;

  function syncPopover() {
    if (!popEl) return;
    const curT = getTheme();
    const curS = getScheme();
    popEl.querySelectorAll('[data-theme-pick]').forEach((b) => {
      const on = b.dataset.themePick === curT;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
    });
    popEl.querySelectorAll('[data-scheme-pick]').forEach((b) => {
      const on = b.dataset.schemePick === curS;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
    });
  }

  function syncZoomPopover() {
    if (!zoomPopEl) return;
    const curVal = HX.getUiScaleValue ? HX.getUiScaleValue() : 1.50;
    if (zoomPopEl.querySelector) {
      const valEl = zoomPopEl.querySelector('[data-scale-val]');
      if (valEl) valEl.textContent = Math.round(curVal * 100) + '%';
      const sliderEl = zoomPopEl.querySelector('[data-scale-slider]');
      if (sliderEl) sliderEl.value = String(Math.round(curVal * 100));
      const decBtn = zoomPopEl.querySelector('[data-scale-delta="-0.05"]');
      const incBtn = zoomPopEl.querySelector('[data-scale-delta="0.05"]');
      if (decBtn) decBtn.disabled = curVal <= 0.851;
      if (incBtn) incBtn.disabled = curVal >= 1.499;
    }
    zoomPopEl.querySelectorAll('[data-scale-pick]').forEach((b) => {
      const on = !document.documentElement.dataset.customScale && document.documentElement.dataset.scale === b.dataset.scalePick;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
    });
  }

  function applyTheme(t, persist) {
    const next = THEME_IDS.has(t) ? t : 'dark';
    document.documentElement.dataset.theme = next;
    if (HX.S && HX.S.ui) HX.S.ui.theme = next;
    if (persist !== false) {
      writeStorage(THEME_KEY, next);
      writeStorage(LEGACY_THEME_KEY, next);
    }
    syncPopover();
    if (HX.emit) HX.emit('theme', next);
    return next;
  }

  function applyScheme(s, persist) {
    const next = SCHEME_IDS.has(s) ? s : 'amber';
    document.documentElement.dataset.scheme = next;
    if (HX.S && HX.S.ui) HX.S.ui.scheme = next;
    if (persist !== false) writeStorage(SCHEME_KEY, next);
    syncPopover();
    if (HX.emit) {
      HX.emit('scheme', next);
      HX.emit('theme', getTheme());
    }
    return next;
  }

  function setTheme(t) { return applyTheme(t, true); }
  function setScheme(s) { return applyScheme(s, true); }

  function toggleTheme(force) {
    if (force && THEME_IDS.has(force)) return setTheme(force);
    return setTheme(isLightTheme(getTheme()) ? 'dark' : 'light');
  }

  function closePopover(refocus) {
    if (!popEl) return;
    popEl.hidden = true;
    if (anchorEl) {
      anchorEl.setAttribute('aria-expanded', 'false');
      if (refocus) anchorEl.focus();
    }
  }

  function ensurePopover() {
    if (popEl) return popEl;
    const el = document.createElement('div');
    el.id = 'themePopover';
    el.className = 'theme-pop';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-label', 'Theme and color scheme');
    el.hidden = true;

    const tHead = document.createElement('div');
    tHead.className = 'theme-pop-h';
    tHead.textContent = 'Theme';
    el.appendChild(tHead);

    const tList = document.createElement('div');
    tList.className = 'theme-pop-list';
    THEMES.forEach((t) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'theme-opt';
      b.dataset.themePick = t.id;
      b.textContent = t.label;
      b.addEventListener('click', () => setTheme(t.id));
      tList.appendChild(b);
    });
    el.appendChild(tList);

    const sHead = document.createElement('div');
    sHead.className = 'theme-pop-h';
    sHead.textContent = 'Accent';
    el.appendChild(sHead);

    const sGrid = document.createElement('div');
    sGrid.className = 'theme-pop-swatches';
    SCHEMES.forEach((s) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'scheme-chip';
      b.dataset.schemePick = s.id;
      b.setAttribute('aria-label', s.label);
      b.title = s.label;
      const dot = document.createElement('i');
      dot.className = 'scheme-dot';
      dot.style.background = s.swatch;
      b.appendChild(dot);
      const lbl = document.createElement('span');
      lbl.textContent = s.label;
      b.appendChild(lbl);
      b.addEventListener('click', () => setScheme(s.id));
      sGrid.appendChild(b);
    });
    el.appendChild(sGrid);

    document.body.appendChild(el);
    popEl = el;
    syncPopover();
    return el;
  }

  function closeZoomPopover(refocus) {
    if (!zoomPopEl) return;
    zoomPopEl.hidden = true;
    if (zoomAnchorEl) {
      zoomAnchorEl.setAttribute('aria-expanded', 'false');
      if (refocus) zoomAnchorEl.focus();
    }
  }

  function ensureZoomPopover() {
    if (zoomPopEl) return zoomPopEl;
    const el = document.createElement('div');
    el.id = 'zoomPopover';
    el.className = 'theme-pop zoom-pop';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-label', 'UI Zoom');
    el.hidden = true;

    const szHead = document.createElement('div');
    szHead.className = 'theme-pop-h';
    szHead.textContent = 'UI Zoom';
    el.appendChild(szHead);

    const stepper = document.createElement('div');
    stepper.className = 'scale-stepper';
    const mkStep = (label, delta, aria) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'scale-step-btn';
      b.dataset.scaleDelta = String(delta);
      b.setAttribute('aria-label', aria);
      b.textContent = label;
      b.addEventListener('click', () => {
        const cur = HX.getUiScaleValue ? HX.getUiScaleValue() : 1.50;
        if (HX.setUiScaleValue) HX.setUiScaleValue(cur + delta);
        syncZoomPopover();
      });
      return b;
    };
    const valBtn = document.createElement('button');
    valBtn.type = 'button';
    valBtn.className = 'scale-val';
    valBtn.dataset.scaleVal = '1';
    valBtn.title = 'Click to reset to Default (150%)';
    valBtn.addEventListener('click', () => {
      if (HX.setScale) HX.setScale('xlarge');
      syncZoomPopover();
    });
    stepper.appendChild(mkStep('−', -0.05, 'Smaller UI'));
    stepper.appendChild(valBtn);
    stepper.appendChild(mkStep('+', 0.05, 'Larger UI'));
    el.appendChild(stepper);

    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = '85';
    slider.max = '150';
    slider.step = '5';
    slider.className = 'hx-width-slider zoom-pop-slider';
    slider.dataset.scaleSlider = '1';
    slider.setAttribute('aria-label', 'UI Zoom percentage');
    slider.addEventListener('input', () => {
      const v = parseInt(slider.value, 10) / 100;
      if (HX.setUiScaleValue && isFinite(v)) HX.setUiScaleValue(v);
      syncZoomPopover();
    });
    el.appendChild(slider);

    const presets = document.createElement('div');
    presets.className = 'scale-presets';
    [
      { id: 'compact', label: '100%' },
      { id: 'comfortable', label: '115%' },
      { id: 'large', label: '130%' },
      { id: 'xlarge', label: '150%' },
    ].forEach((p) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'scale-preset-btn';
      b.dataset.scalePick = p.id;
      b.textContent = p.label;
      b.addEventListener('click', () => {
        if (HX.setScale) HX.setScale(p.id);
        syncZoomPopover();
      });
      presets.appendChild(b);
    });
    el.appendChild(presets);

    document.body.appendChild(el);
    zoomPopEl = el;
    syncZoomPopover();
    return el;
  }

  function positionBox(box, anchor) {
    if (!box || !anchor || !anchor.getBoundingClientRect) return;
    const r = anchor.getBoundingClientRect();
    const top = Math.round(r.bottom + 6);
    const right = Math.max(8, Math.round(window.innerWidth - r.right));
    box.style.top = top + 'px';
    box.style.right = right + 'px';
  }

  function openPopover(anchor) {
    closeZoomPopover(false);
    const el = ensurePopover();
    anchorEl = anchor || document.getElementById('btnTheme');
    syncPopover();
    el.hidden = false;
    positionBox(el, anchorEl);
    if (anchorEl) anchorEl.setAttribute('aria-expanded', 'true');
  }

  function togglePopover(anchor) {
    const el = ensurePopover();
    if (!el.hidden) closePopover(false);
    else openPopover(anchor);
  }

  function openZoomPopover(anchor) {
    closePopover(false);
    const el = ensureZoomPopover();
    zoomAnchorEl = anchor || document.getElementById('btnZoom');
    syncZoomPopover();
    el.hidden = false;
    positionBox(el, zoomAnchorEl);
    if (zoomAnchorEl) zoomAnchorEl.setAttribute('aria-expanded', 'true');
  }

  function toggleZoomPopover(anchor) {
    const el = ensureZoomPopover();
    if (!el.hidden) closeZoomPopover(false);
    else openZoomPopover(anchor);
  }

  function bindButton(btn) {
    const b = btn || document.getElementById('btnTheme');
    if (!b || b.dataset.themeBound) return;
    b.dataset.themeBound = '1';
    b.setAttribute('aria-haspopup', 'dialog');
    b.setAttribute('aria-expanded', 'false');
    b.addEventListener('click', (e) => {
      e.stopPropagation();
      togglePopover(b);
    });
  }

  function bindZoomButton(btn) {
    const b = btn || document.getElementById('btnZoom');
    if (!b || b.dataset.zoomBound) return;
    b.dataset.zoomBound = '1';
    b.setAttribute('aria-haspopup', 'dialog');
    b.setAttribute('aria-expanded', 'false');
    b.addEventListener('click', (e) => {
      e.stopPropagation();
      toggleZoomPopover(b);
    });
  }

  document.addEventListener('keydown', (e) => {
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (e.key === 'Escape') {
      if (popEl && !popEl.hidden) {
        e.preventDefault();
        e.stopPropagation();
        closePopover(true);
      } else if (zoomPopEl && !zoomPopEl.hidden) {
        e.preventDefault();
        e.stopPropagation();
        closeZoomPopover(true);
      }
    }
  });

  document.addEventListener('click', (e) => {
    if (popEl && !popEl.hidden && !popEl.contains(e.target) && !(anchorEl && anchorEl.contains(e.target))) {
      closePopover(false);
    }
    if (zoomPopEl && !zoomPopEl.hidden && !zoomPopEl.contains(e.target) && !(zoomAnchorEl && zoomAnchorEl.contains(e.target))) {
      closeZoomPopover(false);
    }
  });

  if (HX.on) HX.on('scale', syncZoomPopover);

  window.addEventListener('storage', (e) => {
    if (!e) return;
    if (e.key === THEME_KEY || e.key === LEGACY_THEME_KEY) {
      if (e.newValue && THEME_IDS.has(e.newValue)) applyTheme(e.newValue, false);
    } else if (e.key === SCHEME_KEY) {
      if (e.newValue && SCHEME_IDS.has(e.newValue)) applyScheme(e.newValue, false);
    }
  });

  /* Apply initial saved theme & scheme */
  applyTheme(getTheme(), false);
  applyScheme(getScheme(), false);

  HX.themes = {
    THEMES,
    SCHEMES,
    THEME_KEY,
    SCHEME_KEY,
    getTheme,
    getScheme,
    isLightTheme,
    setTheme,
    setScheme,
    toggleTheme,
    openPopover,
    closePopover,
    togglePopover,
    bindButton,
    openZoomPopover,
    closeZoomPopover,
    toggleZoomPopover,
    bindZoomButton,
  };

  /* Backward-compatible top-level helpers */
  HX.setTheme = setTheme;
  HX.setScheme = setScheme;
  HX.toggleTheme = toggleTheme;
})();
