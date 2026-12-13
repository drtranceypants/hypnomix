/* Hypnomix Studio · Themes & per-theme color schemes (accents).
   12 distinct themes (data-theme on <html>, localStorage hx_theme), including
   Ableton-style mid-gray (session-classic) & mid-dark (session-mid-dark).
   6 color schemes (data-scheme on <html>, localStorage hx_scheme):
     amber (default), cyan, emerald, violet, rose, cobalt. */
(function () {
  const HX = window.HX || (window.HX = {});

  const THEME_KEY = 'hx_theme';
  const LEGACY_THEME_KEY = 'hx.theme';
  const SCHEME_KEY = 'hx_scheme';
  const DENSITY_KEY = 'hx_ui_density';
  const CUSTOM_COLORS_KEY = 'hx_custom_colors';
  const CUSTOM_COLOR_FIELDS = [
    { token: '--bg0',  label: 'Canvas BG', fallback: '#14171d' },
    { token: '--bg1',  label: 'Panels',    fallback: '#1a1e26' },
    { token: '--acc',  label: 'Accent',    fallback: '#f5a623' },
    { token: '--tx0',  label: 'Text',      fallback: '#f2eee6' },
    { token: '--m-lo', label: 'Meters',    fallback: '#52c97a' },
  ];
  const DENSITIES = [
    { id: 'compact',     label: 'Compact' },
    { id: 'default',     label: 'Default' },
    { id: 'comfortable', label: 'Cozy' },
  ];

  const THEMES = [
    { id: 'dark',             label: 'Studio Dark',             light: false, scheme: 'amber',   chip: '#161a22', accent: '#f5a623' },
    { id: 'session-classic',  label: 'Ableton Classic (Gray)',  light: true,  scheme: 'amber',   chip: '#a4a4a4', accent: '#ff9d1c' },
    { id: 'session-mid-dark', label: 'Ableton Dark (Mid-Gray)', light: false, scheme: 'amber',   chip: '#4b4b4b', accent: '#ff9e1b' },
    { id: 'midnight',         label: 'Deep Midnight',           light: false, scheme: 'cobalt',  chip: '#0c2147', accent: '#38bdf8' },
    { id: 'forest',           label: 'Emerald Studio',          light: false, scheme: 'emerald', chip: '#0f2a1f', accent: '#34d399' },
    { id: 'crimson',          label: 'Obsidian Crimson',        light: false, scheme: 'rose',    chip: '#281018', accent: '#ff4d6d' },
    { id: 'slate',            label: 'Teal Hardware',           light: false, scheme: 'cyan',    chip: '#20363e', accent: '#2dd4bf' },
    { id: 'analog',           label: 'Analog Console (Wood)',   light: false, scheme: 'amber',   chip: '#302015', accent: '#f4b942' },
    { id: 'psychedelic',      label: 'Psychedelic Future',      light: false, scheme: 'cyan',    chip: '#160738', accent: '#00f5ff' },
    { id: 'rainbow',          label: 'Maximum Rainbow',         light: false, scheme: 'rose',    chip: '#16161f', accent: '#ff4fd8' },
    { id: 'light',            label: 'Crisp Daylight (White)',  light: true,  scheme: 'cobalt',  chip: '#f2f4f7', accent: '#2563eb' },
    { id: 'paper',            label: 'Warm Parchment',          light: true,  scheme: 'amber',   chip: '#e8d7ba', accent: '#b24921' },
    { id: 'high-contrast',    label: 'High Contrast (WCAG AAA)', light: false, scheme: 'amber',  chip: '#000000', accent: '#ffe600' },
  ];

  const SCHEMES = [
    { id: 'amber',   label: 'Amber',   swatch: '#f5a623' },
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

  function getDensity() {
    const cur = document.documentElement.dataset.density;
    if (cur === 'compact' || cur === 'comfortable' || cur === 'default') return cur;
    const saved = readStorage(DENSITY_KEY);
    if (saved === 'compact' || saved === 'comfortable' || saved === 'default') return saved;
    return 'default';
  }

  function setDensity(d, persist) {
    const next = (d === 'compact' || d === 'comfortable') ? d : 'default';
    if (next === 'default') delete document.documentElement.dataset.density;
    else document.documentElement.dataset.density = next;
    if (persist !== false) writeStorage(DENSITY_KEY, next);
    syncPopover();
    if (typeof HX.reflowToolbars === 'function') HX.reflowToolbars();
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.emit) HX.emit('density', next);
    return next;
  }

  function getCustomColors() {
    try {
      const raw = readStorage(CUSTOM_COLORS_KEY);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return (parsed && typeof parsed === 'object') ? parsed : {};
    } catch (e) { return {}; }
  }

  function applyCustomColors(colors, persist) {
    const clean = {};
    const validHex = /^#[0-9a-fA-F]{6}$/;
    CUSTOM_COLOR_FIELDS.forEach((f) => {
      const v = colors && colors[f.token];
      if (typeof v === 'string' && validHex.test(v.trim())) {
        clean[f.token] = v.trim();
        document.documentElement.style.setProperty(f.token, v.trim());
      } else {
        document.documentElement.style.removeProperty(f.token);
      }
    });
    if (persist !== false) {
      if (Object.keys(clean).length) writeStorage(CUSTOM_COLORS_KEY, JSON.stringify(clean));
      else try { localStorage.removeItem(CUSTOM_COLORS_KEY); } catch (e) {}
    }
    syncPopover();
    if (HX.emit) HX.emit('theme', getTheme());
    return clean;
  }

  function resetCustomColors() {
    return applyCustomColors({}, true);
  }

  function exportThemeJson() {
    return JSON.stringify({
      version: 1,
      theme: getTheme(),
      scheme: getScheme(),
      density: getDensity(),
      customColors: getCustomColors(),
    }, null, 2);
  }

  function importThemeJson(raw) {
    try {
      const obj = typeof raw === 'string' ? JSON.parse(raw) : raw;
      if (!obj || typeof obj !== 'object') return false;
      if (obj.theme && THEME_IDS.has(obj.theme)) applyTheme(obj.theme, true);
      if (obj.scheme && SCHEME_IDS.has(obj.scheme)) applyScheme(obj.scheme, true);
      if (obj.density) setDensity(obj.density, true);
      if (obj.customColors && typeof obj.customColors === 'object') applyCustomColors(obj.customColors, true);
      return true;
    } catch (e) { return false; }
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
    const curD = getDensity();
    popEl.querySelectorAll('[data-density-pick]').forEach((b) => {
      const on = b.dataset.densityPick === curD;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
    });
    const customMap = getCustomColors();
    const cs = typeof getComputedStyle === 'function' ? getComputedStyle(document.documentElement) : null;
    popEl.querySelectorAll('[data-custom-token]').forEach((inp) => {
      const tok = inp.dataset.customToken;
      const val = customMap[tok] || (cs && cs.getPropertyValue(tok).trim()) || inp.dataset.fallback || '#161a22';
      if (/^#[0-9a-fA-F]{6}$/.test(val) && document.activeElement !== inp) inp.value = val;
    });
  }

  function currentZoomPct() {
    if (HX.getUiZoomPct) return HX.getUiZoomPct();
    const curVal = HX.getUiScaleValue ? HX.getUiScaleValue() : 1.50;
    return Math.round(Math.max(70, Math.min(130, (curVal / 1.5) * 100)));
  }

  function syncZoomButton() {
    const valEl = document.getElementById('btnZoomVal');
    if (valEl) valEl.textContent = currentZoomPct() + '%';
  }

  function syncZoomPopover() {
    syncZoomButton();
    if (!zoomPopEl) return;
    const pct = currentZoomPct();
    if (zoomPopEl.querySelector) {
      const valEl = zoomPopEl.querySelector('[data-scale-val]');
      if (valEl) valEl.textContent = pct + '%';
      const sliderEl = zoomPopEl.querySelector('[data-scale-slider]');
      if (sliderEl) sliderEl.value = String(pct);
      const decBtn = zoomPopEl.querySelector('[data-zoom-delta="-10"]');
      const incBtn = zoomPopEl.querySelector('[data-zoom-delta="10"]');
      if (decBtn) decBtn.disabled = pct <= 70;
      if (incBtn) incBtn.disabled = pct >= 130;
    }
    zoomPopEl.querySelectorAll('[data-zoom-pick]').forEach((b) => {
      const on = Number(b.dataset.zoomPick) === pct;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
    });
    if (!zoomPopEl.hidden && zoomAnchorEl) {
      const reposition = () => {
        if (zoomPopEl && !zoomPopEl.hidden && zoomAnchorEl) positionBox(zoomPopEl, zoomAnchorEl);
      };
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(reposition);
      else reposition();
    }
  }

  function syncNativeChrome(themeId) {
    try {
      const h = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.hxWindowChrome;
      if (!h) return;
      const appbar = document.querySelector('.appbar') || document.querySelector('header');
      const bg = (appbar && getComputedStyle(appbar).backgroundColor)
        || getComputedStyle(document.documentElement).getPropertyValue('--bg2').trim()
        || getComputedStyle(document.documentElement).getPropertyValue('--bg1').trim();
      h.postMessage({ bg, light: isLightTheme(themeId || getTheme()) });
    } catch (e) {}
  }

  function applyTheme(t, persist) {
    const next = THEME_IDS.has(t) ? t : 'dark';
    document.documentElement.dataset.theme = next;
    if (HX.S && HX.S.ui) HX.S.ui.theme = next;
    if (persist !== false) {
      writeStorage(THEME_KEY, next);
      writeStorage(LEGACY_THEME_KEY, next);
      const def = THEMES.find((x) => x.id === next);
      if (def && def.scheme && SCHEME_IDS.has(def.scheme)) {
        document.documentElement.dataset.scheme = def.scheme;
        if (HX.S && HX.S.ui) HX.S.ui.scheme = def.scheme;
        writeStorage(SCHEME_KEY, def.scheme);
      }
      if ((next === 'rainbow' || next === 'psychedelic') && typeof HX.setMeterStyle === 'function') {
        HX.setMeterStyle('rainbow');
      }
    }
    syncPopover();
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(() => syncNativeChrome(next));
    else syncNativeChrome(next);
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
      const chip = document.createElement('i');
      chip.className = 'theme-opt-chip';
      chip.style.display = 'inline-block';
      chip.style.width = '14px';
      chip.style.height = '14px';
      chip.style.borderRadius = '3px';
      chip.style.marginRight = '7px';
      chip.style.verticalAlign = '-2px';
      chip.style.flexShrink = '0';
      chip.style.border = '1px solid rgba(128,128,128,.45)';
      chip.style.background = `linear-gradient(135deg, ${t.chip || '#161a22'} 58%, ${t.accent || '#f5a623'} 58%)`;
      b.appendChild(chip);
      const lbl = document.createElement('span');
      lbl.textContent = t.label;
      b.appendChild(lbl);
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

    /* UI Density selector */
    const dHead = document.createElement('div');
    dHead.className = 'theme-pop-h';
    dHead.textContent = 'UI Density';
    el.appendChild(dHead);

    const dRow = document.createElement('div');
    dRow.className = 'theme-density-row';
    DENSITIES.forEach((d) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'scheme-chip';
      b.dataset.densityPick = d.id;
      b.textContent = d.label;
      b.addEventListener('click', () => setDensity(d.id, true));
      dRow.appendChild(b);
    });
    el.appendChild(dRow);

    /* Collapsible Custom Theme Color Builder + Export/Import */
    const customBox = document.createElement('details');
    customBox.className = 'theme-custom-box';
    const customSum = document.createElement('summary');
    customSum.className = 'theme-pop-h theme-custom-sum';
    customSum.textContent = 'Customize Colors & Export…';
    customBox.appendChild(customSum);

    const pickGrid = document.createElement('div');
    pickGrid.className = 'theme-custom-grid';
    CUSTOM_COLOR_FIELDS.forEach((f) => {
      const row = document.createElement('label');
      row.className = 'theme-custom-row';
      const span = document.createElement('span');
      span.textContent = f.label;
      const inp = document.createElement('input');
      inp.type = 'color';
      inp.className = 'theme-color-inp';
      inp.dataset.customToken = f.token;
      inp.dataset.fallback = f.fallback;
      inp.value = f.fallback;
      inp.addEventListener('input', () => {
        const cur = getCustomColors();
        cur[f.token] = inp.value;
        applyCustomColors(cur, true);
      });
      row.appendChild(span);
      row.appendChild(inp);
      pickGrid.appendChild(row);
    });
    customBox.appendChild(pickGrid);

    const actRow = document.createElement('div');
    actRow.className = 'theme-custom-acts';
    const mkAct = (label, fn) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'scheme-chip';
      b.textContent = label;
      b.addEventListener('click', fn);
      return b;
    };
    actRow.appendChild(mkAct('Reset', () => {
      resetCustomColors();
      if (HX.toast) HX.toast('Custom theme colors reset');
    }));
    actRow.appendChild(mkAct('Copy JSON', () => {
      const txt = exportThemeJson();
      if (navigator && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(() => HX.toast && HX.toast('Theme JSON copied to clipboard')).catch(() => {});
      } else if (HX.toast) {
        HX.toast('Theme JSON ready');
      }
    }));
    actRow.appendChild(mkAct('Import…', async () => {
      if (typeof HX.promptDialog !== 'function') return;
      const raw = await HX.promptDialog({ title: 'Import Custom Theme', label: 'Paste HypnoMix Theme JSON:', multiline: true, okLabel: 'Import' });
      if (!raw) return;
      if (importThemeJson(raw)) {
        if (HX.toast) HX.toast('Imported custom theme');
      } else if (HX.toast) {
        HX.toast('Invalid theme JSON');
      }
    }));
    customBox.appendChild(actRow);
    el.appendChild(customBox);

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
      b.dataset.zoomDelta = String(delta);
      b.setAttribute('aria-label', aria);
      b.textContent = label;
      b.addEventListener('click', () => {
        const next = currentZoomPct() + delta;
        if (HX.setUiZoomPct) HX.setUiZoomPct(next);
        else if (HX.setUiScaleValue) HX.setUiScaleValue(1.5 * (next / 100));
        syncZoomPopover();
      });
      return b;
    };
    const valBtn = document.createElement('button');
    valBtn.type = 'button';
    valBtn.className = 'scale-val';
    valBtn.dataset.scaleVal = '1';
    valBtn.title = 'Click to reset to Default (100%)';
    valBtn.addEventListener('click', () => {
      if (HX.setScale) HX.setScale('xlarge');
      else if (HX.setUiZoomPct) HX.setUiZoomPct(100);
      syncZoomPopover();
    });
    stepper.appendChild(mkStep('−', -10, 'Smaller UI'));
    stepper.appendChild(valBtn);
    stepper.appendChild(mkStep('+', 10, 'Larger UI'));
    el.appendChild(stepper);

    const slider = document.createElement('input');
    slider.type = 'range';
    slider.min = '70';
    slider.max = '130';
    slider.step = '10';
    slider.className = 'hx-width-slider zoom-pop-slider';
    slider.dataset.scaleSlider = '1';
    slider.setAttribute('aria-label', 'UI Zoom percentage');
    slider.addEventListener('input', () => {
      const pct = parseInt(slider.value, 10);
      if (isFinite(pct)) {
        if (HX.setUiZoomPct) HX.setUiZoomPct(pct);
        else if (HX.setUiScaleValue) HX.setUiScaleValue(1.5 * (pct / 100));
      }
      syncZoomPopover();
    });
    el.appendChild(slider);

    const presets = document.createElement('div');
    presets.className = 'scale-presets';
    [70, 80, 90, 100, 110, 120, 130].forEach((pct) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'scale-preset-btn';
      b.dataset.zoomPick = String(pct);
      b.textContent = pct + '%';
      if (pct === 100) b.title = '100% (Default)';
      b.addEventListener('click', () => {
        if (pct === 100 && HX.setScale) HX.setScale('xlarge');
        else if (HX.setUiZoomPct) HX.setUiZoomPct(pct);
        else if (HX.setUiScaleValue) HX.setUiScaleValue(1.5 * (pct / 100));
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
    let r = anchor.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) {
      const moreWrap = anchor.closest && anchor.closest('.hx-more-wrap');
      const fallbackBtn = moreWrap && moreWrap.querySelector && moreWrap.querySelector('.hx-more-btn');
      if (fallbackBtn && fallbackBtn.getBoundingClientRect) r = fallbackBtn.getBoundingClientRect();
    }
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 800;
    const top = r.height > 0 ? Math.round(r.bottom + 6) : 48;
    const right = r.width > 0 ? Math.max(8, Math.round(vw - r.right)) : 8;
    box.style.top = top + 'px';
    box.style.right = right + 'px';
    box.style.left = '';
    const br = box.getBoundingClientRect ? box.getBoundingClientRect() : null;
    if (br) {
      if (br.left < 8) {
        box.style.right = '';
        box.style.left = '8px';
      }
      if (br.bottom > vh - 12) {
        box.style.top = Math.max(8, Math.round(vh - br.height - 12)) + 'px';
      }
    }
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
    syncZoomButton();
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

  if (HX.on) {
    HX.on('scale', syncZoomPopover);
    HX.on('zoom', syncZoomPopover);
  }

  window.addEventListener('storage', (e) => {
    if (!e) return;
    if (e.key === THEME_KEY || e.key === LEGACY_THEME_KEY) {
      if (e.newValue && THEME_IDS.has(e.newValue)) applyTheme(e.newValue, false);
    } else if (e.key === SCHEME_KEY) {
      if (e.newValue && SCHEME_IDS.has(e.newValue)) applyScheme(e.newValue, false);
    }
  });

  /* Apply initial saved theme, scheme, density & custom colors */
  applyTheme(getTheme(), false);
  applyScheme(getScheme(), false);
  setDensity(getDensity(), false);
  const savedCustom = getCustomColors();
  if (Object.keys(savedCustom).length) applyCustomColors(savedCustom, false);

  /* Native macOS unified titlebar: drag window from empty .appbar space & double-click to zoom */
  if (typeof document !== 'undefined' && document.addEventListener) {
    const isInteractive = (el) => !!(el && el.closest && el.closest('a, button, input, select, textarea, [role="button"], [role="menuitem"]'));
    document.addEventListener('mousedown', (e) => {
      if (e.button !== 0 || document.documentElement.dataset.macApp !== '1') return;
      const bar = e.target && e.target.closest && e.target.closest('.appbar, body > header');
      if (!bar || isInteractive(e.target)) return;
      try {
        const h = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.hxWindowChrome;
        if (h) h.postMessage({ drag: true });
      } catch (_) {}
    });
    document.addEventListener('dblclick', (e) => {
      if (document.documentElement.dataset.macApp !== '1') return;
      const bar = e.target && e.target.closest && e.target.closest('.appbar, body > header');
      if (!bar || isInteractive(e.target)) return;
      try {
        const h = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.hxWindowChrome;
        if (h) h.postMessage({ doubleClickTitlebar: true });
      } catch (_) {}
    });
    window.addEventListener('load', () => syncNativeChrome(getTheme()));
  }

  HX.themes = {
    THEMES,
    SCHEMES,
    THEME_KEY,
    SCHEME_KEY,
    getTheme,
    getScheme,
    getDensity,
    setDensity,
    getCustomColors,
    applyCustomColors,
    resetCustomColors,
    exportThemeJson,
    importThemeJson,
    isLightTheme,
    applyTheme,
    applyScheme,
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
