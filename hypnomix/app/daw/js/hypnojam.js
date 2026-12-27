/* HypnoDAW · Embedded HypnoJam (Magenta RealTime 3) Live AI Bandmate.
   Self-contained Studio UI & client:
     - Exposes window.HX.hypnoJam = { open, close, toggle, addJamTrack, getState, setConfig, refresh }
     - Self-wires click listeners onto #btnCreateHypnoJam and #btnTopHypnoJam
     - Zero-daemon auto-start, live conditioning sliders, vibe chips, role presets,
       and 1-click zero-feedback DAW jam & record setup (with instant local Demo mode) */
(function () {
  'use strict';

  var HX = (window.HX = window.HX || {});

  var ROLE_PRESETS = [
    {
      id: 'drums',
      role: 2,
      label: 'Drums (Human-Tempo Follower)',
      prompt: 'tight organic acoustic drums following my groove',
    },
    {
      id: 'bass',
      role: 1,
      label: 'Analog Synth Bass',
      prompt: 'deep analog synth bass',
    },
    {
      id: 'keys',
      role: 3,
      label: 'Keys / Pads / Chords',
      prompt: 'warm Rhodes chords',
    },
    {
      id: 'rhythm',
      role: 4,
      label: 'Bass + Drums Rhythm Section',
      prompt: 'tight organic bass and drums rhythm section',
    },
    {
      id: 'full_band',
      role: 7,
      label: 'Full Band Accompaniment',
      prompt: 'full live studio band accompaniment',
    },
    {
      id: 'texture',
      role: 6,
      label: 'Texture / Percussion',
      prompt: 'ambient shimmer pads and organic percussion',
    },
  ];

  var VIBE_CHIPS = [
    'tight organic acoustic drums following my groove',
    'deep analog synth bass',
    'warm Rhodes chords',
    'breakbeat jungle drums',
    'ambient shimmer pads',
  ];

  var SLIDER_SPECS = [
    { key: 'audio_follow', label: 'Audio Follow', min: 0.0, max: 4.0, step: 0.05, decimals: 2 },
    { key: 'role_strength', label: 'Role Strength', min: -1.0, max: 6.0, step: 0.1, decimals: 1 },
    { key: 'style_strength', label: 'Style Strength', min: 0.0, max: 4.0, step: 0.05, decimals: 2 },
    { key: 'creativity', label: 'Creativity', min: 0.5, max: 1.5, step: 0.02, decimals: 2 },
  ];

  var SLIDER_BOUNDS = {
    audio_follow: [0.0, 4.0],
    role_strength: [-1.0, 6.0],
    style_strength: [0.0, 4.0],
    creativity: [0.05, 2.0],
    temperature: [0.05, 2.0],
    mirror: [0.0, 1.0],
  };

  var state = {
    open: false,
    available: true,
    liveAvailable: false,
    offlineAvailable: false,
    mrt2Available: false,
    running: false,
    starting: false,
    managed: false,
    state: 'standby',
    backend: '',
    computeBackend: '',
    appleSilicon: true,
    reason: '',
    setupHint: '',
    prompt: 'tight organic acoustic drums following my groove',
    role: 2,
    audio_follow: 0.6,
    role_strength: 3.6,
    style_strength: 1.4,
    creativity: 1.0,
    temperature: 1.0,
    mirror: 0.0,
    sourceTrack: 'all_music',
    silentGuide: false,
    recordJam: true,
    renderInputPath: '',
    primeBars: 0,
    primeBpm: '',
    mrt2Seconds: 8,
    mrt2Drums: 'auto',
    rendering: false,
    busyMs: null,
    frameMs: null,
    latencyMs: null,
    framesGenerated: 0,
    resyncEvents: 0,
    tracks: [],
    lastSetup: null,
    busy: false,
    error: '',
  };

  var drawerEl = null;
  var refs = {};
  var pollTimer = null;
  var returnFocusEl = null;
  var triggersWired = false;
  var keyListenerWired = false;
  var configSeq = 0;

  function hasKey(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function isFiniteNum(v) {
    return typeof v === 'number' && isFinite(v);
  }

  function appendEl(parent, child) {
    if (!parent || child == null || child === false) return;
    if (typeof child === 'string' || typeof child === 'number') {
      child = document.createTextNode(String(child));
    }
    if (typeof parent.appendChild === 'function') {
      parent.appendChild(child);
    } else if (typeof parent.append === 'function') {
      parent.append(child);
    }
  }

  function clearChildren(el) {
    if (!el) return;
    if (typeof el.replaceChildren === 'function') {
      el.replaceChildren();
    } else if (Array.isArray(el.kids)) {
      el.kids = [];
    } else {
      while (el.firstChild) el.removeChild(el.firstChild);
    }
  }

  function makeEl(tag, attrs, kids) {
    var el = document.createElement(tag);
    if (attrs) {
      var keys = Object.keys(attrs);
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        var v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'className') {
          var parts = String(v).split(/\s+/);
          for (var j = 0; j < parts.length; j++) {
            if (parts[j]) el.classList.add(parts[j]);
          }
        } else if (k === 'text') {
          el.textContent = String(v);
        } else if (k.indexOf('on') === 0 && typeof v === 'function') {
          el.addEventListener(k.slice(2), v);
        } else if (k === 'checked') {
          el.checked = !!v;
          if (v) el.setAttribute('checked', '');
        } else if (k === 'value') {
          el.value = String(v);
          el.setAttribute('value', String(v));
        } else {
          el.setAttribute(k, v === true ? '' : String(v));
        }
      }
    }
    if (kids) {
      var list = Array.isArray(kids) ? kids : [kids];
      for (var c = 0; c < list.length; c++) {
        appendEl(el, list[c]);
      }
    }
    return el;
  }

  function authHeaders(isPost) {
    var hdrs = { Accept: 'application/json' };
    if (isPost) hdrs['Content-Type'] = 'application/json';
    var tok = typeof window !== 'undefined' && window.HX_TOKEN && !/^__/.test(window.HX_TOKEN)
      ? window.HX_TOKEN
      : '';
    if (tok) hdrs['X-Hypnomix'] = tok;
    return hdrs;
  }

  function apiGet(url) {
    if (typeof fetch !== 'function') {
      return Promise.resolve(null);
    }
    return fetch(url, {
      method: 'GET',
      cache: 'no-store',
      headers: authHeaders(false),
    }).then(function (res) {
      // A proxy/500 HTML page is not JSON: keep the status/ok flags instead of dropping the whole
      // response to null, so callers can still show the failure.
      return res.json().catch(function () { return null; }).then(function (data) {
        return { status: res.status, ok: res.ok, data: data && typeof data === 'object' ? data : {} };
      });
    }).catch(function () {
      return null;
    });
  }

  function apiPost(url, payload) {
    if (typeof fetch !== 'function') {
      return Promise.resolve(null);
    }
    return fetch(url, {
      method: 'POST',
      cache: 'no-store',
      headers: authHeaders(true),
      body: JSON.stringify(payload || {}),
    }).then(function (res) {
      // A proxy/500 HTML page is not JSON: keep the status/ok flags instead of dropping the whole
      // response to null, so callers can still show the failure.
      return res.json().catch(function () { return null; }).then(function (data) {
        return { status: res.status, ok: res.ok, data: data && typeof data === 'object' ? data : {} };
      });
    }).catch(function () {
      return null;
    });
  }

  function sessionTracks() {
    var tracks = HX.S && HX.S.session && Array.isArray(HX.S.session.tracks)
      ? HX.S.session.tracks
      : [];
    var out = [];
    for (var i = 0; i < tracks.length; i++) {
      var tr = tracks[i];
      if (!tr || !tr.id) continue;
      if (tr.isMaster || tr.isReturn) continue;
      var nm = String(tr.name || '');
      if (nm === 'Master' || nm === 'HypnoJam AI' || nm === 'HypnoJam Rec') continue;
      out.push({
        id: String(tr.id),
        name: nm || ('Track ' + (i + 1)),
        type: tr.kind === 'midi' ? 'midi_track' : 'audio_track',
      });
    }
    return out;
  }

  function mergedSourceTracks() {
    var seen = {};
    var out = [];
    var local = sessionTracks();
    for (var i = 0; i < local.length; i++) {
      seen[local[i].id] = true;
      out.push(local[i]);
    }
    var remote = Array.isArray(state.tracks) ? state.tracks : [];
    for (var j = 0; j < remote.length; j++) {
      var rt = remote[j];
      if (!rt || !rt.id) continue;
      var id = String(rt.id);
      var nm = String(rt.name || '');
      if (nm === 'Master' || nm === 'HypnoJam AI' || nm === 'HypnoJam Rec') continue;
      if (!seen[id]) {
        seen[id] = true;
        out.push({ id: id, name: nm || id, type: String(rt.type || 'audio_track') });
      }
    }
    return out;
  }

  function setTriggerExpanded(isOpen) {
    if (typeof document === 'undefined' || typeof document.getElementById !== 'function') return;
    var ids = ['btnTopHypnoJam', 'btnCreateHypnoJam'];
    for (var i = 0; i < ids.length; i++) {
      var el = document.getElementById(ids[i]);
      if (el && typeof el.setAttribute === 'function') {
        el.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
        if (el.classList && typeof el.classList.toggle === 'function') {
          el.classList.toggle('on', !!isOpen);
        }
      }
    }
  }

  function inRealSong() { return HX.mode === 'engine'; }

  // For the places that suggest a jam: only where an engine was found here (the panel asks each time it opens, this remembers the answer).
  var CAN_KEY = 'hx.hypnojam.can';
  function canPlay() {
    try { return localStorage.getItem(CAN_KEY) === '1'; } catch (_) { return false; }   // state.available is true before anybody asked
  }

  function statusLabelText() {
    if (state.running) {
      if (state.starting) return 'Loading Model...';
      if (isFiniteNum(state.busyMs)) {
        return 'Running · ' + state.busyMs.toFixed(1) + ' ms';
      }
      return 'Running';
    }
    if (state.starting) return 'Starting...';
    if (!state.available) return state.reason ? 'Can not play yet' : 'Checking\u2026';
    if (state.offlineAvailable && !state.liveAvailable) return 'Ready (Offline)';
    if (state.state === 'error') return 'Engine Error';
    return 'Standby';
  }

  function statusPillClass() {
    if (state.running && !state.starting) return 'hj-status-pill is-running';
    if (!state.available) return 'hj-status-pill is-unavailable';
    if (state.state === 'error') return 'hj-status-pill is-error';
    return 'hj-status-pill is-standby';
  }

  function renderSourceOptions() {
    var sel = refs.sourceSelect;
    if (!sel) return;
    var prev = state.sourceTrack || 'all_music';
    clearChildren(sel);

    var opts = [
      { value: 'all_music', label: 'All Music Tracks' },
      { value: 'new', label: 'New "Jam Input" Track' },
      { value: 'guide', label: 'New "HypnoJam Guide" Track (Silent)' },
    ];
    var list = mergedSourceTracks();
    for (var i = 0; i < list.length; i++) {
      opts.push({ value: list[i].id, label: 'Track: ' + list[i].name });
    }

    var foundPrev = false;
    for (var k = 0; k < opts.length; k++) {
      if (opts[k].value === prev) foundPrev = true;
      var optEl = makeEl('option', { value: opts[k].value, text: opts[k].label });
      if (opts[k].value === prev) optEl.setAttribute('selected', '');
      appendEl(sel, optEl);
    }
    sel.value = foundPrev ? prev : 'all_music';
    if (!foundPrev) state.sourceTrack = 'all_music';
  }

  function renderSetupResult(res) {
    var box = refs.resultBox;
    if (!box) return;
    if (!res) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    box.classList.toggle('is-error', !res.ok);
    clearChildren(box);

    if (!res.ok) {
      appendEl(box, makeEl('div', { text: res.error || 'HypnoJam setup failed.' }));
      return;
    }

    var headline = res.demo
      ? 'Demo Jam & Recording tracks added to Studio:'
      : 'HypnoJam live AI track & recording wired:';
    appendEl(box, makeEl('strong', { text: headline }));

    var steps = Array.isArray(res.steps) ? res.steps : [];
    if (steps.length) {
      var ul = makeEl('ul');
      for (var i = 0; i < steps.length; i++) {
        appendEl(ul, makeEl('li', { text: String(steps[i]) }));
      }
      appendEl(box, ul);
    }
  }

  function syncUI() {
    if (!drawerEl) return;

    if (refs.statusPill) {
      refs.statusPill.className = statusPillClass();
      clearChildren(refs.statusPill);
      appendEl(refs.statusPill, makeEl('span', { className: 'hj-status-dot', 'aria-hidden': 'true' }));
      appendEl(refs.statusPill, makeEl('span', { text: statusLabelText() }));
    }

    if (refs.noticeBox) {
      var showNotice = !state.available && !state.running && !!(state.reason || state.setupHint);
      refs.noticeBox.hidden = !showNotice;
      if (showNotice) {
        clearChildren(refs.noticeBox);
        if (state.reason) {
          appendEl(refs.noticeBox, makeEl('div', { text: state.reason }));
        }
        if (state.setupHint) {
          appendEl(refs.noticeBox, makeEl('div', { className: 'hj-notice-hint', text: state.setupHint }));
        }
      }
    }

    if (refs.promptInput && document.activeElement !== refs.promptInput) {
      refs.promptInput.value = state.prompt;
    }

    if (refs.roleBtns) {
      for (var i = 0; i < refs.roleBtns.length; i++) {
        var rb = refs.roleBtns[i];
        var active = rb._roleId === state.role;
        rb.classList.toggle('is-active', active);
        rb.setAttribute('aria-pressed', active ? 'true' : 'false');
      }
    }

    if (refs.vibeBtns) {
      var normPrompt = String(state.prompt || '').trim().toLowerCase();
      for (var v = 0; v < refs.vibeBtns.length; v++) {
        var vb = refs.vibeBtns[v];
        var vActive = String(vb._vibe || '').toLowerCase() === normPrompt;
        vb.classList.toggle('is-active', vActive);
        vb.setAttribute('aria-pressed', vActive ? 'true' : 'false');
      }
    }

    for (var s = 0; s < SLIDER_SPECS.length; s++) {
      var spec = SLIDER_SPECS[s];
      var inp = refs['slider_' + spec.key];
      var valEl = refs['val_' + spec.key];
      var cur = isFiniteNum(state[spec.key]) ? state[spec.key] : 0;
      if (inp && document.activeElement !== inp) {
        inp.value = String(cur);
      }
      if (valEl) {
        valEl.textContent = cur.toFixed(spec.decimals);
      }
    }

    if (refs.recordCheck) {
      refs.recordCheck.checked = !!state.recordJam;
    }
    if (refs.silentGuideCheck) {
      refs.silentGuideCheck.checked = !!state.silentGuide;
    }

    renderSourceOptions();

    if (refs.telemetryRow) {
      var busyTxt = isFiniteNum(state.busyMs) ? (state.busyMs.toFixed(1) + ' ms / 40 ms') : '-- ms / 40 ms';
      var frameTxt = 'Frames: ' + (state.framesGenerated || 0);
      var backendTxt = state.computeBackend ? ('  ·  ' + String(state.computeBackend).toUpperCase()) : '';
      refs.telemetryRow.textContent = 'Compute ' + busyTxt + '  ·  ' + frameTxt + backendTxt;
    }

    // In a real song nothing is added for an engine that is not there: the track would stay silent. The demo song shows how it would look.
    if (refs.ctaBtn) {
      refs.ctaBtn.disabled = !!state.busy || (inRealSong() && !state.available);
      refs.ctaBtn.textContent = state.busy
        ? 'Wiring HypnoJam Track...'
        : '+ Add AI Jam Track & Wire Recording';
    }

    if (refs.stopBtn) {
      refs.stopBtn.disabled = !state.available && !state.running;
      refs.stopBtn.textContent = state.running ? 'Stop Engine' : 'Start Engine';
      refs.stopBtn.setAttribute('data-action', state.running ? 'stop' : 'start');
    }

    if (refs.renderOfflineBtn) {
      refs.renderOfflineBtn.disabled = !!state.rendering || (!state.offlineAvailable && inRealSong());
      refs.renderOfflineBtn.textContent = state.rendering ? 'Rendering...' : 'Render Accompaniment (MRT3)';
    }

    if (refs.renderMrt2Btn) {
      refs.renderMrt2Btn.disabled = !!state.rendering || (!state.mrt2Available && inRealSong());
      refs.renderMrt2Btn.textContent = state.rendering ? 'Rendering...' : 'Render from MIDI (MRT2)';
    }

    renderSetupResult(state.lastSetup);
  }

  function applyStatusPayload(data, opts) {
    if (!data || typeof data !== 'object') return;
    var skipConfig = !!(opts && opts.skipConfig);
    if (typeof data.available === 'boolean') {
      state.available = data.available;
      try { if (data.available) localStorage.setItem(CAN_KEY, '1'); else localStorage.removeItem(CAN_KEY); } catch (_) {}
    }
    if (typeof data.live_available === 'boolean') state.liveAvailable = data.live_available;
    if (typeof data.offline_available === 'boolean') state.offlineAvailable = data.offline_available;
    if (typeof data.mrt2_available === 'boolean') state.mrt2Available = data.mrt2_available;
    if (typeof data.backend === 'string') state.backend = data.backend;
    if (typeof data.compute_backend === 'string') state.computeBackend = data.compute_backend;
    if (typeof data.running === 'boolean') state.running = data.running;
    if (typeof data.starting === 'boolean') state.starting = data.starting;
    if (typeof data.managed === 'boolean') state.managed = data.managed;
    if (typeof data.apple_silicon === 'boolean') state.appleSilicon = data.apple_silicon;
    if (typeof data.state === 'string') state.state = data.state;
    if (typeof data.reason === 'string') state.reason = data.reason;
    if (typeof data.setup_hint === 'string') state.setupHint = data.setup_hint;
    if (typeof data.error === 'string') state.error = data.error;

    if (!skipConfig) {
      if (typeof data.prompt === 'string' && data.prompt.trim()) {
        state.prompt = data.prompt.trim();
      }
      if (typeof data.role === 'number' && isFinite(data.role)) {
        var rInt = Math.round(data.role);
        if (rInt >= 0 && rInt <= 7) state.role = rInt;
      }
      if (data.config && typeof data.config === 'object') {
        var c = data.config;
        if (typeof c.prompt === 'string' && c.prompt.trim()) state.prompt = c.prompt.trim();
        if (typeof c.role === 'number' && isFinite(c.role)) {
          var crInt = Math.round(c.role);
          if (crInt >= 0 && crInt <= 7) state.role = crInt;
        }
        if (isFiniteNum(c.audio_follow)) state.audio_follow = c.audio_follow;
        if (isFiniteNum(c.role_strength)) state.role_strength = c.role_strength;
        if (isFiniteNum(c.style_strength)) state.style_strength = c.style_strength;
        if (isFiniteNum(c.creativity)) state.creativity = c.creativity;
        if (isFiniteNum(c.temperature)) state.temperature = c.temperature;
        if (isFiniteNum(c.mirror)) state.mirror = c.mirror;
      }
    }

    var tel = data.telemetry && typeof data.telemetry === 'object' ? data.telemetry : data;
    state.busyMs = isFiniteNum(tel.busy_ms) ? tel.busy_ms : (isFiniteNum(data.busy_ms) ? data.busy_ms : null);
    state.frameMs = isFiniteNum(tel.frame_ms) ? tel.frame_ms : (isFiniteNum(data.frame_ms) ? data.frame_ms : null);
    state.latencyMs = isFiniteNum(tel.latency_ms) ? tel.latency_ms : (isFiniteNum(data.latency_ms) ? data.latency_ms : state.frameMs);
    if (typeof tel.frames_generated === 'number') state.framesGenerated = tel.frames_generated;
    if (typeof tel.resync_events === 'number') state.resyncEvents = tel.resync_events;
  }

  function buildDrawer() {
    if (drawerEl || typeof document === 'undefined' || !document.body) return drawerEl;

    var closeBtn = makeEl('button', {
      type: 'button',
      id: 'btnCloseHypnoJam',
      className: 'hj-close',
      'aria-label': 'Close HypnoJam',
      text: '\u00d7',
      onclick: function () { close(); },
    });

    var statusPill = makeEl('span', {
      id: 'hjStatusPill',
      className: statusPillClass(),
      role: 'status',
      'aria-live': 'polite',
    });

    var titleEl = makeEl('h2', {
      id: 'hypnoJamTitle',
      className: 'hj-title',
      text: 'HypnoJam \u00b7 Live AI Bandmate',
    });

    var titleRow = makeEl('div', { className: 'hj-title-row' }, [titleEl, statusPill]);
    var titleWrap = makeEl('div', { className: 'hj-title-wrap' }, [titleRow]);
    var head = makeEl('div', { className: 'hj-head' }, [titleWrap, closeBtn]);

    var headlineBadge = makeEl('div', {
      id: 'hjHeadlineBadge',
      className: 'hj-headline-badge',
      text: 'Follows Human Tempo \u00b7 Zero-Grid AI Accompaniment (Magenta RealTime 3)',
    });

    var noticeBox = makeEl('div', {
      id: 'hjUnavailableNotice',
      className: 'hj-notice',
      hidden: true,
    });

    // Quick Role Presets card
    var roleGrid = makeEl('div', { className: 'hj-role-grid', role: 'group', 'aria-label': 'Quick Role Presets' });
    var roleBtns = [];
    for (var i = 0; i < ROLE_PRESETS.length; i++) {
      (function (preset) {
        var btn = makeEl('button', {
          type: 'button',
          className: 'hj-role-btn',
          'data-role-preset': preset.id,
          'aria-pressed': preset.role === state.role ? 'true' : 'false',
          text: preset.label,
          onclick: function () {
            setConfig({ role: preset.role, prompt: preset.prompt });
          },
        });
        btn._roleId = preset.role;
        roleBtns.push(btn);
        appendEl(roleGrid, btn);
      })(ROLE_PRESETS[i]);
    }
    var roleCard = makeEl('div', { className: 'hj-card' }, [
      makeEl('div', { className: 'hj-card-label', text: 'Quick Role Presets' }),
      roleGrid,
    ]);

    // Prompt + Vibe Chips card
    var promptInput = makeEl('input', {
      id: 'hjPromptInput',
      type: 'text',
      className: 'hj-input',
      value: state.prompt,
      placeholder: 'Describe your live AI bandmate vibe...',
      'aria-label': 'Accompaniment style prompt',
      onkeydown: function (e) {
        if (e && e.key === 'Enter') {
          if (e.preventDefault) e.preventDefault();
          setConfig({ prompt: promptInput.value });
        }
      },
    });
    var applyPromptBtn = makeEl('button', {
      type: 'button',
      id: 'hjApplyPrompt',
      className: 'hj-btn-sm',
      text: 'Apply',
      onclick: function () {
        setConfig({ prompt: promptInput.value });
      },
    });
    var promptRow = makeEl('div', { className: 'hj-prompt-row' }, [promptInput, applyPromptBtn]);

    var vibeWrap = makeEl('div', { className: 'hj-vibes', role: 'group', 'aria-label': 'Quick Vibe Chips' });
    var vibeBtns = [];
    for (var v = 0; v < VIBE_CHIPS.length; v++) {
      (function (vibe) {
        var chip = makeEl('button', {
          type: 'button',
          className: 'hj-vibe-chip',
          text: vibe,
          onclick: function () {
            if (promptInput) promptInput.value = vibe;
            setConfig({ prompt: vibe });
          },
        });
        chip._vibe = vibe;
        vibeBtns.push(chip);
        appendEl(vibeWrap, chip);
      })(VIBE_CHIPS[v]);
    }
    var promptCard = makeEl('div', { className: 'hj-card' }, [
      makeEl('div', { className: 'hj-card-label', text: 'Style Prompt & Quick Vibes' }),
      promptRow,
      vibeWrap,
    ]);

    // Conditioning Sliders card
    var slidersBox = makeEl('div', { className: 'hj-sliders' });
    for (var s = 0; s < SLIDER_SPECS.length; s++) {
      (function (spec) {
        var sliderId = 'hjSlider_' + spec.key;
        var lbl = makeEl('label', { className: 'hj-slider-name', 'for': sliderId, text: spec.label });
        var valSpan = makeEl('span', {
          className: 'hj-slider-val',
          text: Number(state[spec.key]).toFixed(spec.decimals),
        });
        var range = makeEl('input', {
          id: sliderId,
          type: 'range',
          className: 'hj-slider-input',
          min: String(spec.min),
          max: String(spec.max),
          step: String(spec.step),
          value: String(state[spec.key]),
          'aria-label': spec.label,
          oninput: function () {
            var num = parseFloat(range.value);
            if (!isFinite(num)) return;
            valSpan.textContent = num.toFixed(spec.decimals);
            var patch = {};
            patch[spec.key] = num;
            setConfig(patch);
          },
        });
        refs['slider_' + spec.key] = range;
        refs['val_' + spec.key] = valSpan;
        appendEl(slidersBox, makeEl('div', { className: 'hj-slider-row' }, [lbl, range, valSpan]));
      })(SLIDER_SPECS[s]);
    }
    var slidersCard = makeEl('div', { className: 'hj-card' }, [
      makeEl('div', { className: 'hj-card-label', text: 'Conditioning Controls' }),
      slidersBox,
    ]);

    // Routing & Record Jam card
    var sourceSelect = makeEl('select', {
      id: 'hjSourceSelect',
      className: 'hj-select',
      'aria-label': 'Audio source feeding HypnoJam',
      onchange: function () {
        state.sourceTrack = sourceSelect.value || 'all_music';
        if (state.sourceTrack === 'guide' && !state.silentGuide) {
          state.silentGuide = true;
          if (refs.silentGuideCheck) refs.silentGuideCheck.checked = true;
        }
      },
    });
    var silentGuideCheck = makeEl('input', {
      id: 'hjSilentGuide',
      type: 'checkbox',
      checked: state.silentGuide,
      onchange: function () {
        state.silentGuide = !!silentGuideCheck.checked;
      },
    });
    var silentGuideLbl = makeEl('label', { className: 'hj-check-label', 'for': 'hjSilentGuide' }, [
      silentGuideCheck,
      'Silent Guide Track (mute guide in mix, feed pre-fader to HypnoJam)',
    ]);
    var recordCheck = makeEl('input', {
      id: 'hjRecordJam',
      type: 'checkbox',
      checked: state.recordJam,
      onchange: function () {
        state.recordJam = !!recordCheck.checked;
      },
    });
    var recordLbl = makeEl('label', { className: 'hj-check-label', 'for': 'hjRecordJam' }, [
      recordCheck,
      'Record Jam (wire & arm HypnoJam Rec track)',
    ]);
    var routingCard = makeEl('div', { className: 'hj-card' }, [
      makeEl('div', { className: 'hj-card-label', text: 'Zero-Feedback DAW Routing' }),
      makeEl('div', { className: 'hj-routing-row' }, [sourceSelect, silentGuideLbl, recordLbl]),
    ]);

    // Offline Accompaniment (MRT3) & MRT2 MIDI-to-Audio card
    var renderInput = makeEl('input', {
      id: 'hjRenderInput',
      type: 'text',
      className: 'hj-input',
      value: state.renderInputPath,
      placeholder: 'Path to clip or guide WAV (for offline MRT3 accompaniment)...',
      'aria-label': 'Input WAV path for offline HypnoJam accompaniment',
      oninput: function () { state.renderInputPath = renderInput.value; },
    });
    var primeBarsInput = makeEl('input', {
      id: 'hjPrimeBars',
      type: 'number',
      className: 'hj-input hj-input-narrow',
      min: '0',
      max: '16',
      step: '1',
      value: String(state.primeBars),
      'aria-label': 'Prime bars',
      oninput: function () {
        var v = parseInt(primeBarsInput.value, 10);
        state.primeBars = isFinite(v) && v >= 0 && v <= 16 ? v : 0;
      },
    });
    var primeBpmInput = makeEl('input', {
      id: 'hjPrimeBpm',
      type: 'number',
      className: 'hj-input hj-input-narrow',
      min: '30',
      max: '300',
      step: '1',
      value: String(state.primeBpm),
      placeholder: 'BPM',
      'aria-label': 'Prime BPM',
      oninput: function () { state.primeBpm = primeBpmInput.value; },
    });
    var renderOfflineBtn = makeEl('button', {
      type: 'button',
      id: 'hjBtnRenderOffline',
      className: 'hj-btn-sm',
      text: 'Render Accompaniment (MRT3)',
      onclick: function () { renderOfflineAccompaniment(); },
    });

    var mrt2SecInput = makeEl('input', {
      id: 'hjMrt2Seconds',
      type: 'number',
      className: 'hj-input hj-input-narrow',
      min: '1',
      max: '120',
      step: '1',
      value: String(state.mrt2Seconds),
      'aria-label': 'MRT2 render length in seconds',
      oninput: function () {
        var v = parseFloat(mrt2SecInput.value);
        state.mrt2Seconds = isFinite(v) && v >= 1 && v <= 120 ? v : 8;
      },
    });
    var mrt2DrumsSelect = makeEl('select', {
      id: 'hjMrt2Drums',
      className: 'hj-select hj-select-narrow',
      'aria-label': 'MRT2 drums mode',
      onchange: function () { state.mrt2Drums = mrt2DrumsSelect.value || 'auto'; },
    }, [
      makeEl('option', { value: 'auto', text: 'Drums: Auto' }),
      makeEl('option', { value: 'on', text: 'Drums: On' }),
      makeEl('option', { value: 'off', text: 'Drums: Off' }),
    ]);
    var renderMrt2Btn = makeEl('button', {
      type: 'button',
      id: 'hjBtnRenderMrt2',
      className: 'hj-btn-sm',
      text: 'Render from MIDI (MRT2)',
      onclick: function () { renderMrt2FromMidi(); },
    });

    var offlineCard = makeEl('div', { className: 'hj-card' }, [
      makeEl('div', { className: 'hj-card-label', text: 'Offline Render (MRT3) & MIDI-to-Audio (MRT2)' }),
      renderInput,
      makeEl('div', { className: 'hj-inline-row' }, [
        makeEl('span', { className: 'hj-inline-lbl', text: 'Prime Bars' }),
        primeBarsInput,
        makeEl('span', { className: 'hj-inline-lbl', text: 'BPM' }),
        primeBpmInput,
        renderOfflineBtn,
      ]),
      makeEl('div', { className: 'hj-inline-row' }, [
        makeEl('span', { className: 'hj-inline-lbl', text: 'Sec' }),
        mrt2SecInput,
        mrt2DrumsSelect,
        renderMrt2Btn,
      ]),
    ]);

    var telemetryRow = makeEl('div', {
      id: 'hjTelemetry',
      className: 'hj-telemetry',
      text: 'Compute -- ms / 40 ms  ·  Frames: 0',
    });

    var resultBox = makeEl('div', {
      id: 'hjSetupResult',
      className: 'hj-result',
      role: 'status',
      'aria-live': 'polite',
      hidden: true,
    });

    var feedbackHost = makeEl('div', { id: 'hjHumanFeedbackHost', className: 'hj-feedback-host' });
    if (HX.humanFeel && typeof HX.humanFeel.renderFeedbackBar === 'function') {
      appendEl(feedbackHost, HX.humanFeel.renderFeedbackBar('hypnojam', 'hypnojam_live', {
        context: { role: 'hypnojam_bandmate' },
      }));
    }

    var body = makeEl('div', { className: 'hj-body' }, [
      noticeBox,
      roleCard,
      promptCard,
      slidersCard,
      routingCard,
      offlineCard,
      telemetryRow,
      feedbackHost,
      resultBox,
    ]);

    var ctaBtn = makeEl('button', {
      type: 'button',
      id: 'hjBtnAddTrack',
      className: 'hj-cta',
      text: '+ Add AI Jam Track & Wire Recording',
      onclick: function () { addJamTrack(); },
    });

    var syncHumanBtn = makeEl('button', {
      type: 'button',
      id: 'hjBtnSyncHumanFeel',
      className: 'hj-btn-sm',
      text: 'Sync Human Feel',
      onclick: function () { syncHumanFeel(); },
    });

    var resetBtn = makeEl('button', {
      type: 'button',
      id: 'hjBtnResetGroove',
      className: 'hj-btn-sm',
      text: 'Reset Groove',
      onclick: function () { resetGroove(); },
    });

    var stopBtn = makeEl('button', {
      type: 'button',
      id: 'hjBtnEngineToggle',
      className: 'hj-btn-sm',
      text: 'Stop Engine',
      onclick: function () {
        if (state.running) stopEngine();
        else startEngine();
      },
    });

    var foot = makeEl('div', { className: 'hj-foot' }, [
      ctaBtn,
      makeEl('div', { className: 'hj-foot-actions' }, [syncHumanBtn, resetBtn, stopBtn]),
    ]);

    drawerEl = makeEl('aside', {
      id: 'hypnoJamDrawer',
      className: 'hj-drawer',
      role: 'dialog',
      'aria-modal': 'false',
      'aria-labelledby': 'hypnoJamTitle',
      hidden: true,
    }, [head, headlineBadge, body, foot]);

    refs.closeBtn = closeBtn;
    refs.statusPill = statusPill;
    refs.noticeBox = noticeBox;
    refs.promptInput = promptInput;
    refs.roleBtns = roleBtns;
    refs.vibeBtns = vibeBtns;
    refs.sourceSelect = sourceSelect;
    refs.silentGuideCheck = silentGuideCheck;
    refs.recordCheck = recordCheck;
    refs.renderInput = renderInput;
    refs.renderOfflineBtn = renderOfflineBtn;
    refs.renderMrt2Btn = renderMrt2Btn;
    refs.telemetryRow = telemetryRow;
    refs.resultBox = resultBox;
    refs.ctaBtn = ctaBtn;
    refs.resetBtn = resetBtn;
    refs.stopBtn = stopBtn;

    appendEl(document.body, drawerEl);
    syncUI();
    return drawerEl;
  }

  function onGlobalKeyDown(e) {
    if (!state.open || !e) return;
    if (e.key === 'Escape') {
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      if (typeof e.preventDefault === 'function') e.preventDefault();
      close();
    }
  }

  function ensureKeyListener() {
    if (keyListenerWired || typeof document === 'undefined' || typeof document.addEventListener !== 'function') return;
    keyListenerWired = true;
    document.addEventListener('keydown', onGlobalKeyDown, true);
  }

  var pollInFlight = false;

  function stopPolling() {
    pollInFlight = false;
    if (pollTimer != null) {
      if (typeof clearInterval === 'function') clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function startPolling() {
    stopPolling();
    if (typeof setInterval !== 'function' || typeof fetch !== 'function') return;
    pollTimer = setInterval(function () {
      // Skip a tick while the previous poll is still in flight: a slow engine (>2 s) otherwise piles
      // up overlapping status requests whose late replies overwrite newer state.
      if (pollInFlight) return;
      if (state.open && !(typeof document !== 'undefined' && document.hidden)) {
        pollInFlight = true;
        var done = function () { pollInFlight = false; };
        refresh().then(done, done);
      }
    }, 2000);
    if (pollTimer && typeof pollTimer.unref === 'function') {
      pollTimer.unref();
    }
  }

  function getState() {
    return {
      open: !!state.open,
      available: !!state.available,
      running: !!state.running,
      starting: !!state.starting,
      managed: !!state.managed,
      state: state.state,
      appleSilicon: !!state.appleSilicon,
      reason: state.reason,
      setupHint: state.setupHint,
      prompt: state.prompt,
      role: state.role,
      audio_follow: state.audio_follow,
      role_strength: state.role_strength,
      style_strength: state.style_strength,
      creativity: state.creativity,
      temperature: state.temperature,
      mirror: state.mirror,
      sourceTrack: state.sourceTrack,
      recordJam: !!state.recordJam,
      busyMs: state.busyMs,
      frameMs: state.frameMs,
      latencyMs: state.latencyMs,
      framesGenerated: state.framesGenerated,
      resyncEvents: state.resyncEvents,
      tracks: mergedSourceTracks(),
      lastSetup: state.lastSetup,
      busy: !!state.busy,
      error: state.error,
    };
  }

  /* Whose Human Feel profile applies (human_feel.js owns the rule) */
  function contextIds() {
    if (HX.humanFeel && typeof HX.humanFeel.getContextIds === 'function') return HX.humanFeel.getContextIds();
    var sess = (HX.S && HX.S.session) || {};
    return {
      artist_id: String(sess.artist_id || 'default'),
      project_id: String(sess.path || sess.id || sess.name || 'default'),
    };
  }

  function statusUrl() {
    var ids = contextIds();
    var url = '/api/daw/hypnojam/status';
    if (ids.artist_id === 'default' && ids.project_id === 'default') return url;   // the server's own default
    return url + '?artist_id=' + encodeURIComponent(ids.artist_id)
      + '&project_id=' + encodeURIComponent(ids.project_id);
  }

  function refresh() {
    var seqAtStart = configSeq;
    return Promise.all([
      apiGet(statusUrl()),
      apiGet('/api/daw/hypnojam/tracks'),
    ]).then(function (results) {
      var stRes = results[0];
      var trRes = results[1];
      if (stRes && stRes.ok && stRes.data) {
        applyStatusPayload(stRes.data, { skipConfig: seqAtStart !== configSeq });
      }
      if (trRes && trRes.ok && trRes.data && Array.isArray(trRes.data.tracks)) {
        state.tracks = trRes.data.tracks;
      }
      syncUI();
      return getState();
    });
  }

  function setConfig(patch) {
    if (!patch || typeof patch !== 'object') {
      return Promise.resolve({ ok: false, error: 'config patch must be an object' });
    }

    var validated = {};
    if (hasKey(patch, 'prompt') && patch.prompt != null) {
      if (typeof patch.prompt !== 'string') {
        return Promise.resolve({ ok: false, error: 'prompt must be a string' });
      }
      validated.prompt = patch.prompt.trim().slice(0, 255);
    }

    if (hasKey(patch, 'role') && patch.role != null) {
      if (typeof patch.role !== 'number' || !isFinite(patch.role) || Math.floor(patch.role) !== patch.role || patch.role < 0 || patch.role > 7) {
        return Promise.resolve({ ok: false, error: 'role must be an integer between 0 and 7' });
      }
      validated.role = patch.role;
    }

    var sliderKeys = Object.keys(SLIDER_BOUNDS);
    for (var i = 0; i < sliderKeys.length; i++) {
      var k = sliderKeys[i];
      if (hasKey(patch, k) && patch[k] != null) {
        var val = patch[k];
        if (typeof val !== 'number' || !isFinite(val)) {
          return Promise.resolve({ ok: false, error: k + ' must be a finite number' });
        }
        var bounds = SLIDER_BOUNDS[k];
        if (val < bounds[0] || val > bounds[1]) {
          return Promise.resolve({ ok: false, error: k + ' out of range' });
        }
        validated[k] = val;
      }
    }

    if (hasKey(validated, 'creativity') && !hasKey(validated, 'temperature')) {
      validated.temperature = validated.creativity;
    } else if (hasKey(validated, 'temperature') && !hasKey(validated, 'creativity')) {
      validated.creativity = validated.temperature;
    }

    configSeq += 1;
    var reqSeq = configSeq;
    var vKeys = Object.keys(validated);
    for (var j = 0; j < vKeys.length; j++) {
      state[vKeys[j]] = validated[vKeys[j]];
    }
    syncUI();

    return apiPost('/api/daw/hypnojam/config', validated).then(function (res) {
      if (res && res.data && res.data.config) {
        applyStatusPayload({ config: res.data.config, running: res.data.running }, { skipConfig: reqSeq !== configSeq });
        syncUI();
      }
      if (res && !res.ok) {
        return {
          ok: false,
          error: (res.data && res.data.error) || ('HTTP ' + res.status),
          config: getState(),
        };
      }
      return {
        ok: true,
        config: {
          prompt: state.prompt,
          role: state.role,
          audio_follow: state.audio_follow,
          role_strength: state.role_strength,
          style_strength: state.style_strength,
          creativity: state.creativity,
          temperature: state.temperature,
          mirror: state.mirror,
        },
        remote: res ? res.data : null,
      };
    });
  }

  function startEngine() {
    state.starting = true;
    syncUI();
    return apiPost('/api/daw/hypnojam/start', {
      prompt: state.prompt,
      role: state.role,
    }).then(function (res) {
      state.starting = false;
      if (res && res.ok && res.data) {
        applyStatusPayload(res.data);
      }
      syncUI();
      if (HX.toast) {
        HX.toast(state.running ? 'HypnoJam AI engine running' : (state.reason || 'HypnoJam engine in standby'));
      }
      return getState();
    });
  }

  function stopEngine() {
    return apiPost('/api/daw/hypnojam/stop', {}).then(function (res) {
      if (res && res.ok && res.data) {
        applyStatusPayload(res.data);
      } else {
        state.running = false;
        state.managed = false;
        state.state = state.available ? 'standby' : 'unavailable';
      }
      syncUI();
      if (HX.toast) HX.toast('HypnoJam AI engine stopped');
      return getState();
    });
  }

  function syncHumanFeel() {
    return apiPost('/api/daw/hypnojam/human-feel-sync', contextIds()).then(function (res) {
      if (res && res.ok && res.data && res.data.ok && res.data.config) {
        applyStatusPayload({ config: res.data.config, running: res.data.running });
        syncUI();
        if (HX.toast) HX.toast('HypnoJam synced to your Human Feel profile');
        return res.data;
      }
      return { ok: false, error: (res && res.data && res.data.error) || 'Human Feel sync unavailable' };
    });
  }

  function renderOfflineAccompaniment() {
    var inputPath = String((refs.renderInput ? refs.renderInput.value : state.renderInputPath) || '').trim();
    if (!inputPath) {
      state.lastSetup = { ok: false, error: 'Enter a WAV file path first to render offline MRT3 accompaniment.' };
      syncUI();
      return Promise.resolve(state.lastSetup);
    }
    state.renderInputPath = inputPath;
    state.rendering = true;
    syncUI();
    var payload = {
      input_path: inputPath,
      role: state.role,
      silent_guide: !!state.silentGuide,
      audio_follow: state.audio_follow,
      role_strength: state.role_strength,
      style_strength: state.style_strength,
      temperature: state.temperature,
      prime_bars: state.primeBars || 0,
    };
    var bpmNum = parseFloat(String(state.primeBpm || ''));
    if (isFinite(bpmNum) && bpmNum >= 30 && bpmNum <= 300) {
      payload.prime_bpm = bpmNum;
    }
    return apiPost('/api/daw/hypnojam/render', payload).then(function (res) {
      state.rendering = false;
      var data = res && res.data ? res.data : null;
      if (res && res.ok && data && data.ok) {
        state.lastSetup = {
          ok: true,
          steps: [
            'Rendered MRT3 accompaniment (' + (data.role_cli || 'drums') + ', ' + (data.compute_backend || 'ggml') + ') in ' + (data.elapsed_s || 0) + 's.',
            'Output WAV: ' + data.output_path,
          ],
        };
        if (HX.toast) HX.toast('HypnoJam MRT3 accompaniment rendered');
      } else {
        state.lastSetup = { ok: false, error: (data && data.error) || 'Offline MRT3 render failed.' };
      }
      syncUI();
      return state.lastSetup;
    });
  }

  function collectSelectedMidiNotes() {
    var out = [];
    var tracks = HX.S && HX.S.session && Array.isArray(HX.S.session.tracks) ? HX.S.session.tracks : [];
    var bpm = (HX.S && HX.S.session && isFiniteNum(HX.S.session.bpm) && HX.S.session.bpm > 0) ? HX.S.session.bpm : 120;
    var secPerBeat = 60.0 / bpm;
    for (var i = 0; i < tracks.length; i++) {
      var tr = tracks[i];
      if (!tr || tr.kind !== 'midi' || !Array.isArray(tr.clips)) continue;
      for (var c = 0; c < tr.clips.length; c++) {
        var cl = tr.clips[c];
        if (!cl || !Array.isArray(cl.notes)) continue;
        for (var n = 0; n < cl.notes.length; n++) {
          var nt = cl.notes[n];
          if (!nt || typeof nt.pitch !== 'number') continue;
          var start = isFiniteNum(nt.start) ? nt.start * secPerBeat : 0;
          var dur = isFiniteNum(nt.dur) ? nt.dur * secPerBeat : (isFiniteNum(nt.duration) ? nt.duration * secPerBeat : 0.25);
          if (dur > 0 && nt.pitch >= 0 && nt.pitch <= 127) {
            out.push({ start: Math.max(0, start), duration: dur, pitch: Math.round(nt.pitch) });
          }
        }
      }
    }
    return out;
  }

  function renderMrt2FromMidi() {
    state.rendering = true;
    syncUI();
    var notes = collectSelectedMidiNotes();
    var payload = {
      seconds: state.mrt2Seconds || 8,
      drums: state.mrt2Drums || 'auto',
      temperature: Math.max(0.05, Math.min(2.0, state.temperature || 1.3)),
    };
    if (notes.length) {
      payload.notes = notes;
    }
    return apiPost('/api/daw/hypnojam/generate', payload).then(function (res) {
      state.rendering = false;
      var data = res && res.data ? res.data : null;
      if (res && res.ok && data && data.ok) {
        state.lastSetup = {
          ok: true,
          steps: [
            'Rendered MRT2 audio (' + (data.seconds || 8) + 's, ' + (data.note_count || 0) + ' MIDI note(s), ' + (data.compute_backend || 'ggml') + ') in ' + (data.elapsed_s || 0) + 's.',
            'Output WAV: ' + data.output_path,
          ],
        };
        if (HX.toast) HX.toast('HypnoJam MRT2 audio rendered');
      } else {
        state.lastSetup = { ok: false, error: (data && data.error) || 'MRT2 MIDI render failed.' };
      }
      syncUI();
      return state.lastSetup;
    });
  }

  function resetGroove() {
    return apiPost('/api/daw/hypnojam/reset', {}).then(function (res) {
      // An HTTP error (engine down, 500) must not toast success or report ok:true.
      if (res && !res.ok) {
        var errMsg = (res.data && res.data.error) || ('HTTP ' + res.status);
        if (HX.toast) HX.toast('HypnoJam reset failed: ' + errMsg);
        return { ok: false, reset: false, error: errMsg };
      }
      if (HX.toast) HX.toast('HypnoJam groove context reset');
      return res && res.data && Object.keys(res.data).length ? res.data : { ok: true, reset: true };
    });
  }

  function makeDemoTrack(id, name, role, kind, color, opts) {
    var o = opts || {};
    return {
      id: id,
      name: name,
      role: role,
      kind: kind,
      color: color,
      faderDb: 0,
      pan: 0,
      mute: false,
      solo: false,
      arm: !!o.arm,
      monitor: o.monitor || 'auto',
      inputSource: o.inputSource || '',
      clips: [],
      devices: Array.isArray(o.devices) ? o.devices : [],
      sends: Array.isArray(o.sends) ? o.sends : [],
      height: 60,
      meter: { l: -100, r: -100, pk: -100, pkT: 0, clip: false },
    };
  }

  function applyDemoJamTracks(sourceTrack, recordJam, silentGuide) {
    var steps = [];
    var isSilent = !!silentGuide || sourceTrack === 'guide';
    var session = HX.S && HX.S.session;
    if (!session || !Array.isArray(session.tracks)) {
      HX.S = HX.S || {};
      HX.S.session = HX.S.session || { tracks: [], returns: [] };
      if (!Array.isArray(HX.S.session.tracks)) HX.S.session.tracks = [];
      session = HX.S.session;
    }

    var tracks = session.tracks;
    function findByName(name) {
      for (var i = 0; i < tracks.length; i++) {
        if (tracks[i] && tracks[i].name === name) return tracks[i];
      }
      return null;
    }

    var sourceTracks = [];
    if (sourceTrack === 'new' || sourceTrack === 'guide') {
      var wantName = isSilent ? 'HypnoJam Guide' : 'Jam Input';
      var jamIn = findByName(wantName);
      if (!jamIn) {
        jamIn = makeDemoTrack(isSilent ? 'hj_guide_track' : 'hj_jam_input', wantName, 'guitar', 'audio', '#56b986', {
          monitor: 'in',
          mute: isSilent,
        });
        tracks.push(jamIn);
        steps.push('Created stereo audio track "' + wantName + '"' + (isSilent ? ' (Silent Guide muted at Master)' : ' (Monitor: In)'));
      } else {
        if (isSilent) jamIn.mute = true;
        steps.push('Reused existing "' + wantName + '" track');
      }
      sourceTracks.push(jamIn);
    } else if (sourceTrack === 'all_music') {
      for (var t = 0; t < tracks.length; t++) {
        var tr = tracks[t];
        if (!tr || tr.isMaster || tr.isReturn) continue;
        if (tr.name === 'Master' || tr.name === 'HypnoJam AI' || tr.name === 'HypnoJam Rec') continue;
        sourceTracks.push(tr);
      }
      steps.push('Routed ' + sourceTracks.length + ' music track(s) -> "HypnoJam AI" (zero feedback)');
    } else {
      for (var u = 0; u < tracks.length; u++) {
        if (tracks[u] && String(tracks[u].id) === String(sourceTrack)) {
          sourceTracks.push(tracks[u]);
          steps.push('Routed "' + tracks[u].name + '" -> "HypnoJam AI"');
          break;
        }
      }
    }

    var roleLabel = 'Drums';
    for (var r = 0; r < ROLE_PRESETS.length; r++) {
      if (ROLE_PRESETS[r].role === state.role) {
        roleLabel = ROLE_PRESETS[r].label;
        break;
      }
    }

    var hypnoDevice = {
      id: 'dev_hypnojam_mrt3',
      name: 'HypnoJam (MRT3)',
      kind: 'ai',
      on: true,
      params: [
        { n: 'Role', v: state.role, min: 0, max: 7, unit: '', text: roleLabel },
        { n: 'Wet Mix', v: 100, min: 0, max: 100, unit: '%' },
        { n: 'Dry Mix', v: 0, min: 0, max: 100, unit: '%' },
        { n: 'Input Source', v: 1, min: 0, max: 1, unit: '', text: 'Sidechain' },
        { n: 'Audio Follow', v: state.audio_follow, min: 0, max: 4, unit: '' },
        { n: 'Role Strength', v: state.role_strength, min: -1, max: 6, unit: '' },
        { n: 'Style Strength', v: state.style_strength, min: 0, max: 4, unit: '' },
        { n: 'Creativity', v: state.creativity, min: 0.5, max: 1.5, unit: '' },
      ],
    };

    var aiTrack = findByName('HypnoJam AI');
    if (!aiTrack) {
      aiTrack = makeDemoTrack('hypnojam_ai', 'HypnoJam AI', 'ai', 'bus', '#8578de', {
        devices: [hypnoDevice],
      });
      tracks.push(aiTrack);
      steps.push('Created "HypnoJam AI" bus with HypnoJam (Sidechain, Dry=0%, Wet=100%)');
    } else {
      var hasPlug = false;
      aiTrack.devices = Array.isArray(aiTrack.devices) ? aiTrack.devices : [];
      for (var d = 0; d < aiTrack.devices.length; d++) {
        if (aiTrack.devices[d] && String(aiTrack.devices[d].name || '').toLowerCase().indexOf('hypnojam') >= 0) {
          aiTrack.devices[d] = hypnoDevice;
          hasPlug = true;
          break;
        }
      }
      if (!hasPlug) aiTrack.devices.unshift(hypnoDevice);
      steps.push('Updated existing "HypnoJam AI" bus (Sidechain, Dry=0%, Wet=100%)');
    }

    var sourceIds = [];
    for (var s = 0; s < sourceTracks.length; s++) {
      var src = sourceTracks[s];
      sourceIds.push(String(src.id));
      src.sends = Array.isArray(src.sends) ? src.sends : [];
      var alreadySent = false;
      for (var k = 0; k < src.sends.length; k++) {
        if (src.sends[k] && (src.sends[k].targetId === aiTrack.id || src.sends[k].name === 'HypnoJam AI')) {
          alreadySent = true;
          break;
        }
      }
      if (!alreadySent) {
        src.sends.push({
          index: src.sends.length,
          name: 'HypnoJam AI',
          targetId: aiTrack.id,
          db: 0.0,
          postFader: !isSilent,
          enabled: true,
        });
      }
      if (isSilent) {
        src.mute = true;
      }
    }
    if (isSilent && sourceTracks.length) {
      steps.push('Muted Silent Guide track(s) at Master and routed pre-fader 0 dB -> "HypnoJam AI"');
    }

    var recTrack = null;
    if (recordJam) {
      recTrack = findByName('HypnoJam Rec');
      if (!recTrack) {
        recTrack = makeDemoTrack('hypnojam_rec', 'HypnoJam Rec', 'ai_rec', 'audio', '#cf72b2', {
          arm: true,
          monitor: 'disk',
          inputSource: 'HypnoJam AI',
        });
        tracks.push(recTrack);
        steps.push('Created & armed "HypnoJam Rec" recording from "HypnoJam AI" (Monitor: Disk)');
      } else {
        recTrack.arm = true;
        recTrack.monitor = 'disk';
        recTrack.inputSource = 'HypnoJam AI';
        steps.push('Armed existing "HypnoJam Rec" track');
      }
    }

    if (HX.select) HX.select(aiTrack.id, null);
    if (HX.renderArrangeHeaders) HX.renderArrangeHeaders();
    if (HX.mountMixer) HX.mountMixer();
    if (HX.mountSession) HX.mountSession();
    if (HX.arrange) HX.arrange.dirty = true;
    if (HX.emit) {
      HX.emit('session-light');
      HX.emit('select');
    }

    return {
      ok: true,
      demo: true,
      connected: false,
      silent_guide: isSilent,
      ai_bus_id: aiTrack.id,
      rec_track_id: recTrack ? recTrack.id : null,
      aiTrack: aiTrack,
      recTrack: recTrack,
      source_ids: sourceIds,
      armed: !!recTrack,
      steps: steps,
    };
  }

  function addJamTrack(opts) {
    var o = opts && typeof opts === 'object' ? opts : {};
    var sourceTrack = o.sourceTrack || o.source_track || state.sourceTrack || 'all_music';
    var silentGuide = hasKey(o, 'silentGuide')
      ? !!o.silentGuide
      : (hasKey(o, 'silent_guide') ? !!o.silent_guide : (!!state.silentGuide || sourceTrack === 'guide'));
    var recordJam = hasKey(o, 'recordJam')
      ? !!o.recordJam
      : (hasKey(o, 'arm_record') ? !!o.arm_record : !!state.recordJam);
    var promptVal = typeof o.prompt === 'string' && o.prompt.trim() ? o.prompt.trim() : state.prompt;
    var roleVal = typeof o.role === 'number' && isFinite(o.role) ? Math.round(o.role) : state.role;

    state.sourceTrack = sourceTrack;
    state.silentGuide = silentGuide;
    state.recordJam = recordJam;
    state.prompt = promptVal;
    if (roleVal >= 0 && roleVal <= 7) state.role = roleVal;
    state.busy = true;
    syncUI();

    var payload = {
      source_track: sourceTrack,
      silent_guide: silentGuide,
      arm_record: recordJam,
      prompt: state.prompt,
      role: state.role,
      audio_follow: state.audio_follow,
      role_strength: state.role_strength,
      style_strength: state.style_strength,
      creativity: state.creativity,
      temperature: state.temperature,
      auto_start: true,
    };

    var useLiveBackend = typeof fetch === 'function';
    var req = useLiveBackend ? apiPost('/api/daw/hypnojam/setup', payload) : Promise.resolve(null);

    return req.then(function (res) {
      state.busy = false;
      var data = res && res.data ? res.data : null;
      if (data && data.daemon) {
        applyStatusPayload(data.daemon);
      }

      if (res && res.ok && data && data.ok && data.connected && !data.demo) {
        state.lastSetup = data;
        syncUI();
        if (HX.sync && typeof HX.sync === 'function') {
          try { HX.sync(); } catch (_) {}
        }
        if (HX.toast) HX.toast('HypnoJam AI track & recording wired');
        return data;
      }

      if (inRealSong()) {
        var why = (data && data.error) || 'HypnoJam could not be added.';
        state.lastSetup = { ok: false, error: why };
        syncUI();
        if (HX.toast) HX.toast(why, 7000);
        return state.lastSetup;
      }

      // Demo / offline mode: create HypnoJam AI + HypnoJam Rec directly in HX.S.session
      var demoRes = applyDemoJamTracks(sourceTrack, recordJam, silentGuide);
      if (data && data.daemon) demoRes.daemon = data.daemon;
      state.lastSetup = demoRes;
      syncUI();
      if (HX.toast) HX.toast('HypnoJam AI track added (Demo mode)');
      return demoRes;
    });
  }

  function open(triggerEl) {
    buildDrawer();
    ensureKeyListener();
    if (triggerEl && typeof triggerEl.focus === 'function') {
      returnFocusEl = triggerEl;
    } else if (typeof document !== 'undefined' && document.activeElement) {
      returnFocusEl = document.activeElement;
    }
    state.open = true;
    if (drawerEl) {
      drawerEl.hidden = false;
      drawerEl.classList.add('open');
    }
    setTriggerExpanded(true);
    syncUI();
    if (refs.closeBtn && typeof refs.closeBtn.focus === 'function') {
      try { refs.closeBtn.focus(); } catch (_) {}
    }
    startPolling();
    refresh();
    return getState();
  }

  function close() {
    state.open = false;
    stopPolling();
    if (drawerEl) {
      drawerEl.hidden = true;
      drawerEl.classList.remove('open');
    }
    setTriggerExpanded(false);
    if (returnFocusEl && typeof returnFocusEl.focus === 'function') {
      try { returnFocusEl.focus(); } catch (_) {}
    }
    returnFocusEl = null;
    return getState();
  }

  function toggle(triggerEl) {
    return state.open ? close() : open(triggerEl);
  }

  function wireTriggers() {
    if (triggersWired || typeof document === 'undefined') return;
    triggersWired = true;

    function handleTriggerClick(ev, btn) {
      if (ev && typeof ev.preventDefault === 'function') ev.preventDefault();
      toggle(btn);
    }

    function bindById(id) {
      if (typeof document.getElementById !== 'function') return;
      var el = document.getElementById(id);
      if (!el || el._hjBound) return;
      el._hjBound = true;
      el.addEventListener('click', function (ev) { handleTriggerClick(ev, el); });
    }

    bindById('btnCreateHypnoJam');
    bindById('btnTopHypnoJam');

    if (typeof document.addEventListener === 'function') {
      document.addEventListener('click', function (ev) {
        var target = ev && ev.target;
        if (!target || typeof target.closest !== 'function') return;
        var btn = target.closest('#btnCreateHypnoJam, #btnTopHypnoJam');
        if (!btn || btn._hjBound) return;
        handleTriggerClick(ev, btn);
      });
    }

    if (typeof HX.on === 'function') {
      HX.on('session-light', function () {
        if (state.open) renderSourceOptions();
      });
      HX.on('session', function () {
        if (state.open) renderSourceOptions();
      });
    }
  }

  HX.hypnoJam = {
    open: open,
    close: close,
    toggle: toggle,
    addJamTrack: addJamTrack,
    getState: getState,
    setConfig: setConfig,
    refresh: refresh,
    canPlay: canPlay,
  };
  HX.syncHypnoJamHumanFeel = syncHumanFeel;

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading' && typeof document.addEventListener === 'function') {
      document.addEventListener('DOMContentLoaded', wireTriggers);
    } else {
      wireTriggers();
    }
  }
})();
