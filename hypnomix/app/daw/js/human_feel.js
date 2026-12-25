/* HypnoDAW · Human-First Feel & Preference UI (js/human_feel.js)
 * Exposes window.HX.humanFeel:
 *   - Compact Human-First topbar/dock pill + non-blocking Human Feel drawer
 *   - Human Feel Preserve slider (0–100%, default 85%)
 *   - AI Support Level toggle (Whisper / Bandmate / Co-Producer)
 *   - Vocal nuance quick controls (Keep Vibrato / Keep Breath / Human Timing Anchor), saved in the song's profile
 *   - Live "Learned Preferences" summary chips
 *   - Reusable inline feedback widget: HX.humanFeel.renderFeedbackBar(tool, actionId, opts)
 *   - HX.humanFeel.getContextIds(): the { artist_id, project_id } every AI request sends
 *   - HX.humanFeel.getNuance() / getNuanceNote(): the vocal nuance switches, and the sentence Ask AI sends for them
 * Emits 'human-feel-nuance' whenever a nuance switch changes, by hand or from the saved profile.
 */
(function () {
  'use strict';

  var HX = (window.HX = window.HX || {});
  var STORAGE_KEY = 'hx_human_feel_profile_v1';   // one entry per artist + project: see cacheKey()
  var SAVE_FAILED = 'Could not save feedback \u2014 retry';

  var SUPPORT_LEVELS = [
    {
      id: 'whisper',
      label: 'Whisper',
      desc: 'Minimal, sparse support that leaves maximum room for your performance.',
    },
    {
      id: 'bandmate',
      label: 'Bandmate',
      desc: 'Responsive studio bandmate that follows your pocket and dynamics.',
    },
    {
      id: 'co-producer',
      label: 'Co-Producer',
      desc: 'Richer harmonic ideas and layers — always non-destructive.',
    },
  ];

  var TWEAK_TAGS = [
    { id: 'keep_my_timing', label: 'Keep My Timing' },
    { id: 'warmer_tone', label: 'Warmer Tone' },
    { id: 'more_space', label: 'More Space' },
  ];

  /* `field` is the switch's name in the song's saved profile */
  var NUANCE = [
    {
      id: 'vibrato',
      field: 'keep_vibrato',
      label: 'Keep Vibrato',
      icon: 'M1 9c1.7-5 3.3-5 5 0s3.3 5 5 0 3.3-5 5 0 3.3 5 5 0',
      on: 'Keep Vibrato is on: Ask AI is told to leave the singer\u2019s vibrato alone.',
      off: 'Keep Vibrato is off: Ask AI gets no note about vibrato.',
    },
    {
      id: 'breath',
      field: 'keep_breath',
      label: 'Keep Breath',
      icon: 'M1 6h11.5a2.6 2.6 0 1 0-2.5-3.4M1 9.5h17a2.4 2.4 0 1 1-2.3 3.2M1 13h8.5a2 2 0 1 1-1.9 2.6',
      on: 'Keep Breath is on: Ask AI is told to leave the breaths in.',
      off: 'Keep Breath is off: Ask AI gets no note about breaths.',
    },
    {
      id: 'timing',
      field: 'human_timing_anchor',
      label: 'Human Timing Anchor',
      icon: 'M11 6v11M7.5 8.5h7M4 11.5c.4 3.4 3.4 5.5 7 5.5s6.6-2.1 7-5.5M11 6a2.2 2.2 0 1 0 0-4.4A2.2 2.2 0 0 0 11 6',
      on: 'Human Timing Anchor is on: new AI parts start from your groove.',
      off: 'Human Timing Anchor is off: new AI parts start on the grid.',
    },
  ];

  /* How far each of the 16 marks in the feel picture leans off its grid line at 100%, in pixels */
  var DRIFT = [0, 2.6, -1.8, 4.4, -0.8, 3.4, -3, 1.8, 0.6, -2.4, 3.8, -1.2, 1, 4.8, -2.6, 2.2];
  var SVG_NS = 'http://www.w3.org/2000/svg';

  function defaults() {
    return {
      vocal_nuance: { vibrato: true, breath: true, timing: true },
      nuance_unsaved: {},      // switches the app has not confirmed yet: { vibrato: true }
      nuanceConfirmed: false,  // the app has told us this song's saved switches
      nuanceError: '',
      human_feel_preserve: 0.85,
      ai_support_level: 'bandmate',
      learned_summary: ['Human Feel at 85% \u2014 following your natural pocket'],
      feedback_count: 0,
      guidance: null,
    };
  }

  var state = Object.assign({ open: false, contextKey: '', saveError: '', nuanceNote: '' }, defaults());

  var pillEl = null;
  var drawerEl = null;
  var opener = null;        // what had the focus before the drawer opened
  var refs = {};
  var sessionBound = false;
  var nuanceSave = null;   // the save on its way: { key, promise }. One at a time, so two quick presses arrive in order
  var nuanceRev = 0;       // goes up with every answered save; an answer asked for before that is out of date
  var marksRaf = 0;        // pending animation frame handle for SVG drift-mark transform coalescing
  var pendingMarksPct = null;

  function applyKeepMarks(pct) {
    if (!refs.keepMarks) return;
    refs.keepMarks.forEach(function (mark, n) {
      mark.style.transform = 'translateX(' + (DRIFT[n] * pct / 100).toFixed(2) + 'px)';
    });
  }

  function scheduleKeepMarks(pct) {
    pendingMarksPct = pct;
    if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
      pendingMarksPct = null;
      applyKeepMarks(pct);
      return;
    }
    if (marksRaf) return;
    marksRaf = window.requestAnimationFrame(function () {
      marksRaf = 0;
      var nextPct = pendingMarksPct;
      pendingMarksPct = null;
      if (nextPct !== null) applyKeepMarks(nextPct);
    });
  }

  function clamp(n, lo, hi) {
    var v = Number(n);
    if (!isFinite(v)) return lo;
    return Math.max(lo, Math.min(hi, v));
  }

  /* Whose profile this is. The ids go out exactly as the session has them: the server turns them
     into safe file names, so titles in any script and near-identical names stay separate. */
  function getContextIds() {
    var sess = (HX.S && HX.S.session) || {};
    var pref = HX.prefs && typeof HX.prefs.get === 'function' ? HX.prefs.get('artistId', '') : '';
    return {
      artist_id: String(sess.artist_id || pref || 'default'),
      project_id: String(sess.path || sess.id || sess.name || 'default'),
    };
  }

  function cacheKey(ids) {
    return STORAGE_KEY + ':' + JSON.stringify([ids.artist_id, ids.project_id]);
  }

  /* Another song is open: drop the previous song's settings before anything reads or saves them */
  function syncContext() {
    var ids = getContextIds();
    var key = cacheKey(ids);
    if (key !== state.contextKey) {
      Object.assign(state, defaults(), { contextKey: key, saveError: '', nuanceNote: '' });
      loadLocalCache();
      emitNuance();
    }
    return ids;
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
    if (typeof fetch !== 'function') return Promise.resolve(null);
    return fetch(url, { method: 'GET', cache: 'no-store', headers: authHeaders(false) })
      .then(function (res) {
        return res.json().catch(function () { return null; }).then(function (data) {
          return { ok: res.ok, status: res.status, data: data && typeof data === 'object' ? data : {} };
        });
      })
      .catch(function () { return null; });
  }

  function apiPost(url, payload) {
    if (typeof fetch !== 'function') return Promise.resolve(null);
    return fetch(url, {
      method: 'POST',
      cache: 'no-store',
      headers: authHeaders(true),
      body: JSON.stringify(payload || {}),
    })
      .then(function (res) {
        return res.json().catch(function () { return null; }).then(function (data) {
          return { ok: res.ok, status: res.status, data: data && typeof data === 'object' ? data : {} };
        });
      })
      .catch(function () { return null; });
  }

  function saveLocalCache() {
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(state.contextKey, JSON.stringify({
          human_feel_preserve: state.human_feel_preserve,
          ai_support_level: state.ai_support_level,
          learned_summary: state.learned_summary,
          feedback_count: state.feedback_count,
          vocal_nuance: state.vocal_nuance,
          nuance_unsaved: state.nuance_unsaved,
        }));
      }
    } catch (_) {}
  }

  function loadLocalCache() {
    try {
      if (typeof localStorage === 'undefined') return;
      var raw = localStorage.getItem(state.contextKey);
      if (!raw) return;
      var parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object') return;
      if (typeof parsed.human_feel_preserve === 'number') {
        state.human_feel_preserve = clamp(parsed.human_feel_preserve, 0, 1);
      }
      if (typeof parsed.ai_support_level === 'string' && parsed.ai_support_level) {
        state.ai_support_level = parsed.ai_support_level;
      }
      if (Array.isArray(parsed.learned_summary) && parsed.learned_summary.length) {
        state.learned_summary = parsed.learned_summary.slice(0, 6);
      }
      if (typeof parsed.feedback_count === 'number') {
        state.feedback_count = Math.max(0, parsed.feedback_count);
      }
      if (parsed.vocal_nuance && typeof parsed.vocal_nuance === 'object') {
        /* Older versions kept these switches only here: one that was turned off still has to reach the profile */
        var unsaved = parsed.nuance_unsaved && typeof parsed.nuance_unsaved === 'object' ? parsed.nuance_unsaved : null;
        NUANCE.forEach(function (n) {
          var on = parsed.vocal_nuance[n.id];
          if (typeof on !== 'boolean') return;
          state.vocal_nuance[n.id] = on;
          if (unsaved ? unsaved[n.id] === true : !on) state.nuance_unsaved[n.id] = true;
        });
      }
    } catch (_) {}
  }

  function makeEl(tag, attrs, kids) {
    var el = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (v == null || v === false) return;
        if (k === 'className') el.className = String(v);
        else if (k === 'text') el.textContent = String(v);
        else if (k.indexOf('on') === 0 && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else if (k === 'value') { el.value = String(v); el.setAttribute('value', String(v)); }
        else el.setAttribute(k, v === true ? '' : String(v));
      });
    }
    if (kids) {
      var arr = Array.isArray(kids) ? kids : [kids];
      arr.forEach(function (c) {
        if (c == null || c === false) return;
        el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
      });
    }
    return el;
  }

  function svgEl(tag, attrs, kids) {
    var el = typeof document.createElementNS === 'function'
      ? document.createElementNS(SVG_NS, tag)
      : document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { el.setAttribute(k, String(attrs[k])); });
    (kids || []).forEach(function (c) { el.appendChild(c); });
    return el;
  }

  /* A line icon; every size is an attribute, so it never collapses before the stylesheet arrives */
  function icon(cls, w, hgt, viewBox, kids) {
    return svgEl('svg', {
      'class': cls, width: w, height: hgt, viewBox: viewBox, fill: 'none', stroke: 'currentColor',
      'stroke-width': '1.6', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', focusable: 'false',
    }, kids);
  }

  function songTempo() {
    var bpm = Number(HX.S && HX.S.session && HX.S.session.tempo);
    return isFinite(bpm) && bpm >= 20 && bpm <= 400 ? bpm : 0;
  }

  function getNuance() {
    syncContext();
    return Object.assign({}, state.vocal_nuance);
  }

  /* The sentence Ask AI adds to a request about a vocal; empty when there is nothing to ask for */
  function getNuanceNote() {
    var n = getNuance();
    if (n.vibrato && n.breath) return 'Leave the singer\u2019s natural vibrato and breaths in.';
    if (n.vibrato) return 'Leave the singer\u2019s natural vibrato in.';
    if (n.breath) return 'Leave the singer\u2019s breaths in.';
    return '';
  }

  function emitNuance() {
    if (typeof HX.emit === 'function') HX.emit('human-feel-nuance', Object.assign({}, state.vocal_nuance));
  }

  function unsavedNuance() {
    return NUANCE.filter(function (n) { return state.nuance_unsaved[n.id]; });
  }

  /* Sends every unconfirmed switch. A failed one stays marked, and is sent again when the drawer or the song is next opened. */
  function saveNuance() {
    var key = state.contextKey;
    if (nuanceSave && nuanceSave.key === key) return nuanceSave.promise;
    var list = unsavedNuance();
    if (!list.length) return Promise.resolve(Object.assign(getState(), { ok: true }));

    var sent = {};
    var payload = getContextIds();
    list.forEach(function (n) { payload[n.field] = sent[n.id] = state.vocal_nuance[n.id]; });
    state.nuanceError = '';
    var job = { key: key, promise: null };
    nuanceSave = job;
    job.promise = apiPost('/api/daw/human-feel/profile', payload).then(function (res) {
      if (nuanceSave === job) nuanceSave = null;
      var profile = (saved(res) && res.data.profile) || {};
      var ok = list.every(function (n) { return profile[n.field] === sent[n.id]; });   // the app must answer with what it kept
      var error = ok ? '' : (saved(res) ? 'the app did not keep the change' : failureReason(res));
      if (key === state.contextKey) {
        nuanceRev++;
        if (ok) {
          list.forEach(function (n) {
            if (state.vocal_nuance[n.id] === sent[n.id]) delete state.nuance_unsaved[n.id];
          });
          applyServerPayload(res.data, nuanceRev);
          if (unsavedNuance().length) return saveNuance();   // pressed again while this was on its way
        }
        state.nuanceError = error;
        syncUI();
      }
      return Object.assign(getState(), ok ? { ok: true } : { ok: false, error: error });
    });
    syncUI();
    return job.promise;
  }

  /* The switch works at once. Resolves to the state plus ok: true only when the app confirmed the save. */
  function setNuance(id, on) {
    syncContext();
    if (typeof state.vocal_nuance[id] !== 'boolean') {
      return Promise.resolve(Object.assign(getState(), { ok: false, error: 'unknown setting' }));
    }
    state.nuanceNote = id;
    if (state.vocal_nuance[id] !== !!on) {
      state.vocal_nuance[id] = !!on;
      state.nuance_unsaved[id] = true;
      saveLocalCache();
      emitNuance();
    }
    syncUI();
    return saveNuance();
  }

  /* Says "saved" only for what the app has confirmed */
  function nuanceStatusText() {
    var said = NUANCE.filter(function (n) { return n.id === state.nuanceNote; })[0];
    var about = said ? (state.vocal_nuance[said.id] ? said.on : said.off) + ' ' : '';
    var waiting = unsavedNuance();
    if (nuanceSave && nuanceSave.key === state.contextKey) return about + 'Saving\u2026';
    if (waiting.length) {
      return 'Not saved: ' + waiting.map(function (n) { return n.label; }).join(', ')
        + (state.nuanceError ? ' (' + state.nuanceError + ')' : '')
        + '. Used on this computer for now. Close and reopen this panel to try again.';
    }
    if (!state.nuanceConfirmed) return 'Your recordings are never changed.';
    return about ? about + 'Saved with this song.' : 'Saved with this song. Your recordings are never changed.';
  }

  function clearEl(el) {
    if (!el) return;
    while (el.firstChild) el.removeChild(el.firstChild);
  }

  function supportLabel(id) {
    for (var i = 0; i < SUPPORT_LEVELS.length; i++) {
      if (SUPPORT_LEVELS[i].id === id) return SUPPORT_LEVELS[i].label;
    }
    return 'Bandmate';
  }

  /* rev: what nuanceRev was when this answer was asked for */
  function applyServerPayload(data, rev) {
    if (!data || typeof data !== 'object') return;
    var p = data.profile && typeof data.profile === 'object' ? data.profile : data;
    if (typeof p.human_feel_preserve === 'number') {
      state.human_feel_preserve = clamp(p.human_feel_preserve, 0, 1);
    }
    if (typeof p.ai_support_level === 'string' && p.ai_support_level) {
      state.ai_support_level = p.ai_support_level;
    }
    var nuanceMoved = false;
    if (rev === nuanceRev) {
      NUANCE.forEach(function (n) {
        if (typeof p[n.field] !== 'boolean') return;
        state.nuanceConfirmed = true;
        if (state.nuance_unsaved[n.id] || state.vocal_nuance[n.id] === p[n.field]) return;   // a newer press wins
        state.vocal_nuance[n.id] = p[n.field];
        nuanceMoved = true;
      });
    }
    if (Array.isArray(p.feedback_log)) {
      state.feedback_count = p.feedback_log.length;
    }
    if (data.guidance && typeof data.guidance === 'object') {
      state.guidance = data.guidance;
      if (typeof data.guidance.feedback_count === 'number') {
        state.feedback_count = data.guidance.feedback_count;
      }
    }
    var summary = data.learned_summary || (data.guidance && data.guidance.learned_summary);
    if (Array.isArray(summary) && summary.length) {
      state.learned_summary = summary.slice(0, 6);
    }
    saveLocalCache();
    if (nuanceMoved) emitNuance();
  }

  function syncUI() {
    var pct = Math.round(clamp(state.human_feel_preserve, 0, 1) * 100);
    var supLbl = supportLabel(state.ai_support_level);

    if (pillEl) {
      pillEl.setAttribute('aria-expanded', state.open ? 'true' : 'false');
      pillEl.classList.toggle('is-open', !!state.open);
      if (refs.pillLabel) {
        refs.pillLabel.textContent = 'Human ' + pct + '% · ' + supLbl;
      }
    }

    if (drawerEl) {
      drawerEl.hidden = !state.open;
      drawerEl.classList.toggle('open', !!state.open);
    }

    if (refs.feelVal) refs.feelVal.textContent = pct + '%';
    if (refs.feelSlider && document.activeElement !== refs.feelSlider) {
      refs.feelSlider.value = String(pct);
    }
    if (refs.feelCaption) {
      if (pct >= 80) refs.feelCaption.textContent = 'Follows your natural pocket, drift & micro-timing.';
      else if (pct >= 45) refs.feelCaption.textContent = 'Balances your groove with gentle timing stability.';
      else refs.feelCaption.textContent = 'Tighter grid lock while keeping natural velocity feel.';
    }

    if (refs.keepBar) {
      refs.keepBar.setAttribute('aria-label', 'Human imperfection preserved: set to ' + pct + '%');
      refs.keepFill.style.width = pct + '%';
      refs.keepVal.textContent = pct + '% \u00b7 your setting';
      scheduleKeepMarks(pct);
    }

    if (refs.pulse) {
      var bpm = songTempo();
      refs.pulseWave.style.animationDuration = (bpm ? 240 / bpm : 2.4).toFixed(3) + 's';   // two waves a bar
      refs.pulse.setAttribute('title', bpm ? 'Moves at your song\u2019s tempo (' + Math.round(bpm * 10) / 10 + ' BPM)' : 'Your groove leads');
    }

    if (refs.nuanceBtns) {
      refs.nuanceBtns.forEach(function (btn) {
        var on = !!state.vocal_nuance[btn._nuanceId];
        btn.classList.toggle('is-on', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
        btn._stateEl.textContent = on ? 'On' : 'Off';
      });
      var unsaved = unsavedNuance().length > 0 && !(nuanceSave && nuanceSave.key === state.contextKey);
      refs.nuanceStatus.classList.toggle('hx-hf-save-status', unsaved);
      refs.nuanceStatus.classList.toggle('is-error', unsaved);
      refs.nuanceStatus.textContent = nuanceStatusText();
    }

    if (refs.supportBtns) {
      refs.supportBtns.forEach(function (btn) {
        var on = btn._levelId === state.ai_support_level;
        btn.classList.toggle('is-active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }

    if (refs.supportDesc) {
      for (var i = 0; i < SUPPORT_LEVELS.length; i++) {
        if (SUPPORT_LEVELS[i].id === state.ai_support_level) {
          refs.supportDesc.textContent = SUPPORT_LEVELS[i].desc;
          break;
        }
      }
    }

    if (refs.learnedList) {
      clearEl(refs.learnedList);
      var items = Array.isArray(state.learned_summary) && state.learned_summary.length
        ? state.learned_summary
        : ['No feedback yet — rate any AI take to teach HypnoDAW your taste.'];
      items.forEach(function (txt) {
        refs.learnedList.appendChild(makeEl('li', { className: 'hx-hf-learned-item', text: String(txt) }));
      });
    }

    if (refs.saveStatus) refs.saveStatus.textContent = state.saveError;

    if (refs.fbCountBadge) {
      refs.fbCountBadge.textContent = state.feedback_count > 0
        ? (state.feedback_count + ' feedback saved')
        : 'Ready to learn';
    }
  }

  function buildDrawer() {
    if (drawerEl || typeof document === 'undefined' || !document.body) return drawerEl;

    var closeBtn = makeEl('button', {
      type: 'button',
      id: 'btnCloseHumanFeel',
      className: 'hx-hf-close',
      'aria-label': 'Close Human Feel preferences',
      text: '\u00d7',
      onclick: function () { close(); },
    });

    /* Human Pulse: a slightly uneven groove line that drifts by at the song's tempo. Decoration only. */
    var pulseWave = svgEl('path', {
      'class': 'hx-hf-pulse-wave',
      d: 'M-56 8h6l2.5-4 4 9 3.5-7 2 2h10h6l2.5-5 4 10 3.5-8 2 3h10h6l2.5-4 4 9 3.5-7 2 2h10',
    });
    var pulse = makeEl('span', { className: 'hx-hf-pulse' }, [
      icon('hx-hf-pulse-svg', 28, 16, '0 0 28 16', [pulseWave]),
      makeEl('span', { text: 'Human Pulse' }),
    ]);

    var head = makeEl('div', { className: 'hx-hf-head' }, [
      makeEl('div', { className: 'hx-hf-title-wrap' }, [
        makeEl('span', { className: 'hx-hf-heart', 'aria-hidden': 'true', text: '\u2665' }),
        makeEl('h2', { id: 'hxHumanFeelTitle', className: 'hx-hf-title', tabindex: '-1', text: 'Human-First Feel' }),
      ]),
      pulse,
      closeBtn,
    ]);

    var promise = makeEl('div', {
      className: 'hx-hf-promise',
      text: 'Non-destructive · AI adapts around your groove and never overwrites your takes',
    });

    // Slider card
    var feelVal = makeEl('span', { id: 'hxHfPreserveVal', className: 'hx-hf-val', text: '85%' });
    var feelSlider = makeEl('input', {
      id: 'hxHfPreserveSlider',
      type: 'range',
      className: 'hx-hf-slider',
      min: '0',
      max: '100',
      step: '5',
      value: String(Math.round(state.human_feel_preserve * 100)),
      'aria-label': 'Human Feel Preserve percentage',
      oninput: function () {
        var pct = clamp(feelSlider.value, 0, 100);
        state.human_feel_preserve = Math.round(pct) / 100;
        syncUI();
      },
      onchange: function () {
        setPreferences({ human_feel_preserve: state.human_feel_preserve });
      },
    });
    var feelCaption = makeEl('div', { className: 'hx-hf-caption' });

    /* 16 marks over 16 grid lines: the higher the setting, the further the marks may sit from the lines */
    var keepMarks = [];
    var keepKids = [];
    DRIFT.forEach(function (_, n) {
      var x = 10 + n * 18.4;
      keepKids.push(svgEl('rect', { 'class': 'hx-hf-keep-grid', x: x.toFixed(1), y: 1, width: 1, height: 20 }));
      var tall = n % 4 === 0;
      var mark = svgEl('rect', {
        'class': 'hx-hf-keep-mark', x: (x - 1).toFixed(1), y: tall ? 4 : 7, width: 3, height: tall ? 14 : 8, rx: 1.5,
      });
      keepMarks.push(mark);
      keepKids.push(mark);
    });
    var keepFill = makeEl('span', { className: 'hx-hf-keep-fill' });
    var keepVal = makeEl('span', { className: 'hx-hf-keep-val' });
    var keepBar = makeEl('div', { className: 'hx-hf-keep', role: 'img' }, [
      svgEl('svg', { 'class': 'hx-hf-keep-svg', width: 298, height: 22, viewBox: '0 0 298 22', 'aria-hidden': 'true', focusable: 'false' }, keepKids),
      makeEl('span', { className: 'hx-hf-keep-track' }, [keepFill]),
    ]);
    var sliderCard = makeEl('div', { className: 'hx-hf-card' }, [
      makeEl('div', { className: 'hx-hf-row' }, [
        makeEl('label', { className: 'hx-hf-label', 'for': 'hxHfPreserveSlider', text: 'Human Feel Preserve' }),
        feelVal,
      ]),
      feelSlider,
      makeEl('div', { className: 'hx-hf-scale-ends' }, [
        makeEl('span', { text: 'Grid Tight' }),
        makeEl('span', { text: 'Pure Human Pocket' }),
      ]),
      feelCaption,
      makeEl('div', { className: 'hx-hf-row hx-hf-keep-head' }, [
        makeEl('span', { className: 'hx-hf-label', text: 'Human Imperfection Preserved' }),
        keepVal,
      ]),
      keepBar,
    ]);

    // Support Level card
    var supportGroup = makeEl('div', {
      className: 'hx-hf-seg',
      role: 'group',
      'aria-label': 'AI Support Level',
    });
    var supportBtns = [];
    SUPPORT_LEVELS.forEach(function (lvl, idx) {
      var btn = makeEl('button', {
        type: 'button',
        className: 'hx-hf-seg-btn',
        'data-support-level': lvl.id,
        'aria-pressed': lvl.id === state.ai_support_level ? 'true' : 'false',
        onclick: function () {
          setPreferences({ ai_support_level: lvl.id });
        },
      }, [
        /* one, two or three bars: how much the AI plays */
        svgEl('svg', { 'class': 'hx-hf-seg-ico', width: 12, height: 12, viewBox: '0 0 12 12', 'aria-hidden': 'true', focusable: 'false' },
          [0, 1, 2].map(function (n) {
            return svgEl('rect', { x: n * 4.5, y: 8 - n * 4, width: 3, height: 4 + n * 4, rx: 1, fill: 'currentColor', opacity: n <= idx ? 1 : 0.28 });
          })),
        makeEl('span', { text: lvl.label }),
      ]);
      btn._levelId = lvl.id;
      supportBtns.push(btn);
      supportGroup.appendChild(btn);
    });
    var supportDesc = makeEl('div', { className: 'hx-hf-caption' });
    var supportCard = makeEl('div', { className: 'hx-hf-card' }, [
      makeEl('div', { className: 'hx-hf-row' }, [
        makeEl('span', { className: 'hx-hf-label', text: 'AI Support Level' }),
      ]),
      supportGroup,
      supportDesc,
    ]);

    // Vocal nuance quick controls
    var nuanceBtns = NUANCE.map(function (n) {
      var stateEl = makeEl('span', { className: 'hx-hf-nuance-state', 'aria-hidden': 'true' });
      var btn = makeEl('button', {
        type: 'button',
        className: 'hx-hf-nuance-btn is-' + n.id,
        'data-nuance': n.id,
        onclick: function () { setNuance(n.id, !state.vocal_nuance[n.id]); },
      }, [
        icon('hx-hf-nuance-ico', 22, 18, '0 0 22 18', [svgEl('path', { d: n.icon })]),
        makeEl('span', { className: 'hx-hf-nuance-lbl', text: n.label }),
        stateEl,
      ]);
      btn._nuanceId = n.id;
      btn._stateEl = stateEl;
      return btn;
    });
    var nuanceStatus = makeEl('div', { className: 'hx-hf-caption hx-hf-nuance-status', role: 'status', 'aria-live': 'polite' });
    var nuanceCard = makeEl('div', { className: 'hx-hf-card' }, [
      makeEl('span', { className: 'hx-hf-label', text: 'Vocal Nuance' }),
      makeEl('div', { className: 'hx-hf-nuance', role: 'group', 'aria-label': 'Vocal nuance' }, nuanceBtns),
      nuanceStatus,
    ]);

    // Learned preferences card
    var fbCountBadge = makeEl('span', { className: 'hx-hf-badge', text: 'Ready to learn' });
    var learnedList = makeEl('ul', { id: 'hxHfLearnedList', className: 'hx-hf-learned-list' });
    var learnedCard = makeEl('div', { className: 'hx-hf-card' }, [
      makeEl('div', { className: 'hx-hf-row' }, [
        makeEl('span', { className: 'hx-hf-label', text: 'Learned From Your Feedback' }),
        fbCountBadge,
      ]),
      learnedList,
    ]);

    var saveStatus = makeEl('div', { className: 'hx-hf-save-status is-error', role: 'status', 'aria-live': 'polite' });

    drawerEl = makeEl('aside', {
      id: 'hxHumanFeelDrawer',
      className: 'hx-hf-drawer',
      role: 'dialog',
      'aria-modal': 'false',
      'aria-labelledby': 'hxHumanFeelTitle',
      hidden: true,
    }, [head, promise, makeEl('div', { className: 'hx-hf-body' }, [saveStatus, sliderCard, supportCard, nuanceCard, learnedCard])]);

    refs.feelVal = feelVal;
    refs.feelSlider = feelSlider;
    refs.feelCaption = feelCaption;
    refs.supportBtns = supportBtns;
    refs.supportDesc = supportDesc;
    refs.learnedList = learnedList;
    refs.fbCountBadge = fbCountBadge;
    refs.saveStatus = saveStatus;
    refs.pulse = pulse;
    refs.pulseWave = pulseWave;
    refs.keepBar = keepBar;
    refs.keepFill = keepFill;
    refs.keepVal = keepVal;
    refs.keepMarks = keepMarks;
    refs.nuanceBtns = nuanceBtns;
    refs.nuanceStatus = nuanceStatus;

    document.body.appendChild(drawerEl);
    syncUI();
    return drawerEl;
  }

  function buildPill() {
    if (pillEl || typeof document === 'undefined') return pillEl;
    var lbl = makeEl('span', { className: 'hx-hf-pill-text', text: 'Human 85% · Bandmate' });
    pillEl = makeEl('button', {
      type: 'button',
      id: 'hxHumanFeelPill',
      className: 'hx-hf-pill',
      title: 'Human-First AI Feel & Learned Preferences',
      'aria-expanded': 'false',
      'aria-controls': 'hxHumanFeelDrawer',
      onclick: function () { toggle(); },
    }, [
      makeEl('span', { className: 'hx-hf-pill-dot', 'aria-hidden': 'true', text: '\u2665' }),
      lbl,
    ]);
    refs.pillLabel = lbl;
    syncUI();
    return pillEl;
  }

  function mountPill(container) {
    if (typeof document === 'undefined') return null;
    var target = typeof container === 'string' ? document.querySelector(container) : container;
    if (!target) return null;
    var pill = buildPill();
    if (pill && pill.parentNode !== target) {
      target.appendChild(pill);
    }
    return pill;
  }

  function saved(res) {
    return !!(res && res.ok && res.data && res.data.ok);
  }

  function failureReason(res) {
    if (!res) return 'The HypnoMix app did not answer';
    return String((res.data && res.data.error) || ('HTTP ' + res.status));
  }

  function refresh() {
    var ids = syncContext();
    var key = state.contextKey;
    var rev = nuanceRev;
    syncUI();
    var qs = '?artist_id=' + encodeURIComponent(ids.artist_id)
      + '&project_id=' + encodeURIComponent(ids.project_id);
    return apiGet('/api/daw/human-feel/profile' + qs).then(function (res) {
      if (saved(res) && key === state.contextKey) {   // not an answer about a song that was closed meanwhile
        applyServerPayload(res.data, rev);
        syncUI();
        if (unsavedNuance().length) return saveNuance().then(getState);
      }
      return getState();
    });
  }

  /* Resolves to the state plus ok: true only when the app confirmed the save. */
  function setPreferences(patch) {
    if (!patch || typeof patch !== 'object') {
      return Promise.resolve(Object.assign(getState(), { ok: false, error: 'preferences must be an object' }));
    }
    var payload = syncContext();
    var key = state.contextKey;
    var rev = nuanceRev;
    if (typeof patch.human_feel_preserve === 'number') {
      payload.human_feel_preserve = state.human_feel_preserve = clamp(patch.human_feel_preserve, 0, 1);
    }
    if (typeof patch.ai_support_level === 'string' && patch.ai_support_level) {
      payload.ai_support_level = state.ai_support_level = patch.ai_support_level;
    }
    syncUI();

    return apiPost('/api/daw/human-feel/profile', payload).then(function (res) {
      var ok = saved(res);
      if (key === state.contextKey) {
        state.saveError = ok ? '' : 'Could not save these settings \u2014 retry';
        if (ok) applyServerPayload(res.data, rev);
        syncUI();
      }
      if (!ok) return Object.assign(getState(), { ok: false, error: failureReason(res) });
      if (HX.emit) HX.emit('human-feel-changed', getState());
      return Object.assign(getState(), { ok: true });
    });
  }

  /* Resolves to { ok: true, ... } only when the app confirmed the save, else { ok: false, error }.
     The saved counter comes from the server's answer, so a failed save never moves it. */
  function recordFeedback(tool, actionId, rating, tags, context, note) {
    var payload = Object.assign(syncContext(), {
      tool: String(tool || 'generate'),
      action_id: String(actionId || ('act_' + Date.now())),
      rating: rating != null ? rating : 0,
      tags: Array.isArray(tags) ? tags : (tags ? [String(tags)] : []),
      context: context && typeof context === 'object' ? context : {},
      note: note ? String(note) : '',
    });
    var key = state.contextKey;
    var rev = nuanceRev;

    return apiPost('/api/daw/human-feel/feedback', payload).then(function (res) {
      if (!saved(res)) return { ok: false, error: failureReason(res) };
      if (key === state.contextKey) {
        applyServerPayload(res.data, rev);
        syncUI();
      }
      if (HX.emit) HX.emit('human-feel-changed', getState());
      return {
        ok: true,
        entry: res.data.entry,
        guidance: res.data.guidance,
        learned_summary: res.data.learned_summary || state.learned_summary,
      };
    });
  }

  function renderFeedbackBar(tool, actionId, opts) {
    var o = opts && typeof opts === 'object' ? opts : {};
    var context = o.context && typeof o.context === 'object' ? o.context : {};
    var statusEl = makeEl('span', { className: 'hx-hf-fb-status', role: 'status', 'aria-live': 'polite' });
    var tweakRow = makeEl('div', { className: 'hx-hf-fb-tweaks', hidden: true });
    var btns = [];

    function submit(rating, tags, labelText, activeBtn) {
      btns.forEach(function (b) { b.disabled = true; });   // one save at a time
      statusEl.classList.remove('is-error');
      statusEl.textContent = 'Saving\u2026';
      return recordFeedback(tool, actionId, rating, tags, context).then(function (res) {
        btns.forEach(function (b) {
          b.disabled = false;
          b.classList.toggle('is-chosen', res.ok && b === activeBtn);
        });
        statusEl.classList.toggle('is-error', !res.ok);
        statusEl.textContent = res.ok
          ? 'Saved (' + labelText + ') to this song\u2019s Human Feel'
          : SAVE_FAILED;
        if (typeof o.onFeedback === 'function') {
          try { o.onFeedback(res); } catch (_) {}
        }
      });
    }

    var loveBtn = makeEl('button', {
      type: 'button',
      className: 'hx-hf-fb-btn is-love',
      'data-fb': 'love',
      text: '\u2665 Love',
      onclick: function () {
        tweakRow.hidden = true;
        submit(1, ['loved_groove'], 'Loved', loveBtn);
      },
    });

    var tweakBtn = makeEl('button', {
      type: 'button',
      className: 'hx-hf-fb-btn',
      'data-fb': 'tweak',
      text: '\u270e Tweak',
      onclick: function () {
        tweakRow.hidden = !tweakRow.hidden;
      },
    });

    var roboticBtn = makeEl('button', {
      type: 'button',
      className: 'hx-hf-fb-btn',
      'data-fb': 'too_robotic',
      text: 'Too Robotic',
      onclick: function () {
        tweakRow.hidden = true;
        submit(-1, ['too_robotic', 'keep_my_timing'], 'Looser pocket', roboticBtn);
      },
    });

    var busyBtn = makeEl('button', {
      type: 'button',
      className: 'hx-hf-fb-btn',
      'data-fb': 'too_busy',
      text: 'Too Busy',
      onclick: function () {
        tweakRow.hidden = true;
        submit(-1, ['too_busy', 'more_space'], 'Simpler phrasing', busyBtn);
      },
    });

    btns.push(loveBtn, tweakBtn, roboticBtn, busyBtn);

    TWEAK_TAGS.forEach(function (tg) {
      tweakRow.appendChild(makeEl('button', {
        type: 'button',
        className: 'hx-hf-fb-tag',
        'data-fb-tag': tg.id,
        text: tg.label,
        onclick: function () {
          tweakRow.hidden = true;
          submit(0, [tg.id], tg.label, tweakBtn);
        },
      }));
    });

    return makeEl('div', {
      className: 'hx-hf-fb-bar',
      'data-fb-tool': String(tool || 'generate'),
      'data-fb-action': String(actionId || ''),
    }, [
      makeEl('div', { className: 'hx-hf-fb-row' }, [
        makeEl('span', { className: 'hx-hf-fb-lbl', text: 'Feel feedback:' }),
        loveBtn,
        tweakBtn,
        roboticBtn,
        busyBtn,
      ]),
      tweakRow,
      statusEl,
    ]);
  }

  function onEscape(e) {
    if (HX.modalOpen && HX.modalOpen()) return;   // a dialog over the drawer closes first
    if (state.open && e && e.key === 'Escape' && !e.defaultPrevented) {
      e.preventDefault();
      close();
    }
  }

  function open() {
    buildDrawer();
    if (HX.closeOtherStudioDrawers) HX.closeOtherStudioDrawers('humanFeel');
    if (!state.open) {
      opener = document.activeElement;
      document.addEventListener('keydown', onEscape);   // listens only while the drawer is open
    }
    state.open = true;
    syncUI();
    /* the title, not a control: a screen reader says where you are, Tab goes on from there, Space still plays */
    var title = drawerEl && drawerEl.querySelector ? drawerEl.querySelector('#hxHumanFeelTitle') : null;
    if (title && title.focus) title.focus({ preventScroll: true });
    refresh();
    return getState();
  }

  function close() {
    if (state.open && typeof document.removeEventListener === 'function') document.removeEventListener('keydown', onEscape);
    var hadFocus = !!(state.open && drawerEl && drawerEl.contains && drawerEl.contains(document.activeElement));
    state.open = false;
    state.nuanceNote = '';
    syncUI();
    if (hadFocus && opener && opener.isConnected && typeof opener.focus === 'function') opener.focus();
    return getState();
  }

  function toggle() {
    return state.open ? close() : open();
  }

  function getState() {
    var ids = getContextIds();
    return {
      open: !!state.open,
      artist_id: ids.artist_id,
      project_id: ids.project_id,
      human_feel_preserve: state.human_feel_preserve,
      ai_support_level: state.ai_support_level,
      learned_summary: state.learned_summary.slice(),
      feedback_count: state.feedback_count,
      guidance: state.guidance,
      vocal_nuance: Object.assign({}, state.vocal_nuance),
      nuance_unsaved: unsavedNuance().map(function (n) { return n.id; }),
    };
  }

  function init(opts) {
    syncContext();
    if (!sessionBound && typeof HX.on === 'function') {
      sessionBound = true;
      HX.on('session', function () {
        if (cacheKey(getContextIds()) !== state.contextKey) refresh();
      });
    }
    var o = opts && typeof opts === 'object' ? opts : {};
    if (o.pillContainer) {
      mountPill(o.pillContainer);
    } else if (typeof document !== 'undefined') {
      var mountNode = document.getElementById('hxHumanFeelMount');
      if (mountNode) mountPill(mountNode);
    }
    syncUI();
    return refresh();
  }

  HX.humanFeel = {
    init: init,
    open: open,
    close: close,
    toggle: toggle,
    mountPill: mountPill,
    refresh: refresh,
    getState: getState,
    getContextIds: getContextIds,
    getNuance: getNuance,
    getNuanceNote: getNuanceNote,
    setNuance: setNuance,
    setPreferences: setPreferences,
    recordFeedback: recordFeedback,
    renderFeedbackBar: renderFeedbackBar,
  };

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', function () { init(); });
    } else {
      init();
    }
  }
})();
