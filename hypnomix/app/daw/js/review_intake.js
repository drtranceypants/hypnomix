/* HypnoMix Studio · Review intake: a few plain-words questions before the scan, and "Train on my taste".
   Shown by review.js where it asks which scan to run (HX.reviewIntake.panel). Answers are pre-filled from the song
   (an automatic genre guess), from this song's last answers and from what the person usually picks (the server keeps
   the most common of the last five), and are saved when the scan starts (POST /api/dawreview/scan with `intake`).
   Simple mode: two questions (genre, polish) and one button. Advanced mode: the full intake, reference tracks,
   per-tool amounts, "work with me", then the existing scan-type picker.
   Taste: GET /api/dawreview/taste, POST /api/dawreview/taste/train | keep | forget (the training is one job in GET /api/job). */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;

  const POLISH = [['raw', 'Keep it raw'], ['light', 'Light touch'], ['polished', 'Polished'], ['radio', 'Radio polish']];
  const PITCH = [['barely', 'Barely'], ['gentle', 'Gentle'], ['firm', 'Firm']];
  const TIMING = [['leave', 'Leave it'], ['gentle', 'Tighten gently']];
  const LOUD = [['streaming', 'Streaming'], ['loud', 'Loud'], ['dynamic', 'Dynamic']];
  const VOCAL = [['tucked', 'Tucked in'], ['balanced', 'Balanced'], ['upfront', 'Upfront']];
  const BRIGHT = [['warm', 'Warmer'], ['neutral', 'Natural'], ['bright', 'Brighter']];
  const PITCH_AMT = { barely: 35, gentle: 70, firm: 100 };
  const LUFS = { streaming: -14, loud: -9, dynamic: -16 };
  const OTHER = '__other__';

  const I = { loaded: false, loading: false, a: null, guess: '', why: '', genres: [], taste: null, other: false,
    touched: {}, tasteOpen: false, tasteDismissed: false, files: [], tasteBusy: false, tasteMsg: '', err: '', session: '' };

  const CRITIC_ROUND_LABELS = {
    1: '1 pass · Quick (fastest)',
    2: '2 passes · Balanced',
    3: '3 passes · Release-Ready (recommended)',
    4: '4 passes · Deep Studio Polish',
  };

  const isSimple = () => (HX.layoutMode && HX.layoutMode.isSimple ? HX.layoutMode.isSimple()
    : (document.documentElement.dataset.layoutMode !== 'advanced'));
  const api = () => HX.api;
  const base = (p) => String(p || '').split(/[\\/]/).pop();
  const why = (e, fallback) => (e && e.message) || fallback || 'Something went wrong: try again';   /* a failure with no words still says something */

  /* A new genre pre-fills loudness and brightness with what usually suits it, but only for the two the person has not
     chosen themselves this time (a suggestion, never an override). */
  function suggestFor(redraw) {
    const g = I.a.genre || '';
    if (!g) return;
    Promise.resolve(api().get('/api/dawreview/intake?genre=' + encodeURIComponent(g))).then((r) => {
      const s = (r && r.suggest) || {};
      if (I.a.genre !== g) return;
      ['loudness', 'brightness'].forEach((k) => { if (s[k] && !I.touched[k]) { I.a[k] = s[k]; if (k === 'loudness') I.a.lufs = null; } });
      redraw();
    }).catch(() => {});
  }

  function load(redraw) {
    if (I.loaded || I.loading) return;
    I.loading = true;
    Promise.resolve(api().get('/api/dawreview/intake')).then((r) => {
      r = r || {};                                               // an empty reply: start from blank answers
      I.a = Object.assign({}, r.answers || {});
      I.guess = r.genre_guess || ''; I.why = r.genre_why || ''; I.genres = r.genres || []; I.taste = r.taste || null;
      I.session = r.session || '';
      if (!I.a.genre && I.guess) I.a.genre = I.guess;          // an automatic guess pre-fills; the person can change it
      I.other = !!(I.a.genre && I.a.genre !== I.guess && I.genres.indexOf(I.a.genre) < 0);
      I.loaded = true; I.loading = false; I.err = '';
      if (redraw) redraw();
    }).catch((e) => { I.loading = false; I.err = (e && e.message) || 'Could not read your earlier answers'; I.a = I.a || {}; I.loaded = true; if (redraw) redraw(); });
  }

  /* ── small parts ── */
  function seg(label, opts, key, redraw, tip) {
    const cur = I.a[key];
    const choose = (id) => { I.a[key] = id; I.touched[key] = true; if (key === 'pitch') I.a.pitch_amount = null; if (key === 'timing') I.a.timing_amount = null; if (key === 'loudness') I.a.lufs = null; redraw(); };
    /* a radio group answers the arrow keys, and keeps them: left to travel on they also moved the playhead or the track
       selection behind the questions. The new choice gets the focus back after the redraw */
    const onArrow = (e) => {
      const dir = (e.key === 'ArrowRight' || e.key === 'ArrowDown') ? 1 : (e.key === 'ArrowLeft' || e.key === 'ArrowUp') ? -1 : 0;
      if (!dir || e.metaKey || e.ctrlKey || e.altKey) return;
      e.preventDefault(); e.stopPropagation();
      const at = opts.findIndex((o) => o[0] === I.a[key]);
      const to = at < 0 ? (dir > 0 ? 0 : opts.length - 1) : (at + dir + opts.length) % opts.length;
      choose(opts[to][0]);
      if (typeof document !== 'undefined' && document.querySelectorAll) {
        const hit = Array.from(document.querySelectorAll('.rvi-seg')).find((g) => g.getAttribute('aria-label') === label);
        const btn = hit && hit.querySelector('.rvi-opt.on');
        if (btn && btn.focus) btn.focus();
      }
    };
    return h('div.rvi-row', null,
      h('div.rvi-q', null, label),
      h('div.rvi-seg', { role: 'radiogroup', 'aria-label': label, 'data-info': tip || label, onkeydown: onArrow },
        opts.map(([id, text]) => h('button.rvi-opt' + (cur === id ? '.on' : ''), {
          type: 'button', role: 'radio', 'aria-checked': String(cur === id), 'data-v': id,
          onclick: () => choose(id),
        }, text))));
  }

  function genreRow(redraw) {
    const list = I.genres.slice();
    if (I.guess && list.indexOf(I.guess) < 0) list.unshift(I.guess);
    const cur = I.other ? OTHER : (I.a.genre || '');
    const sel = h('select.rvi-select#rviGenre', {
      'aria-label': 'Genre', 'data-info': I.why ? 'Guessed from the song: ' + I.why : 'The kind of music this is',
      onchange: (e) => {
        const v = e.target.value;
        if (v === OTHER) { I.other = true; I.a.genre = ''; } else { I.other = false; I.a.genre = v; }
        redraw();
        suggestFor(redraw);
      },
    }, h('option', { value: '' }, 'Auto-detect (Listening Agent)'),
      list.map((g) => h('option', Object.assign({ value: g }, g === cur ? { selected: '' } : {}), g + (g === I.guess ? ' (my guess)' : ''))),
      h('option', Object.assign({ value: OTHER }, cur === OTHER ? { selected: '' } : {}), 'Other…'));
    if (cur) sel.value = cur;
    const other = I.other ? h('input.rvi-text#rviGenreOther', {
      type: 'text', maxlength: '60', placeholder: 'Type a genre', value: I.a.genre || '', 'aria-label': 'Other genre',
      oninput: (e) => { I.a.genre = e.target.value; },
      onchange: () => suggestFor(redraw),
    }) : null;
    return h('div.rvi-row', null, h('div.rvi-q', null, 'What kind of music is it?'), h('div.rvi-fields', null, sel, other));
  }

  async function pick(kind) {
    const r = await api().post('/api/pick', { kind });
    return r && r.path ? r.path : '';
  }

  function refsRow(redraw) {
    const refs = I.a.references || (I.a.references = []);
    return h('div.rvi-row', null,
      h('div.rvi-q', null, 'Songs you want it to sit next to ', h('span.rvi-opt-tag', null, 'optional')),
      h('div.rvi-refs', null,
        refs.map((p, i) => h('span.rvi-chip', { title: p }, h('span.rvi-chip-t', null, base(p)),
          h('button.rvi-x', { type: 'button', 'aria-label': 'Remove ' + base(p), onclick: () => { refs.splice(i, 1); redraw(); } }, '×'))),
        refs.length < 5 ? h('button.btn.rvi-add', {
          type: 'button', 'data-info': 'Pick a finished song you like; the scan compares tone, dynamics and width with it (the first one is used)',
          onclick: async () => { try { const p = await pick('audio'); if (p && refs.indexOf(p) < 0 && refs.length < 5) refs.push(p); } catch (e) { I.err = why(e, 'Could not open the file picker'); } redraw(); },
        }, 'Add a reference song…') : null));
  }

  function amountRow(label, key, shown, redraw, tip) {
    const own = I.a[key] != null;
    const v = own ? I.a[key] : shown;
    const out = h('span.rvi-val', null, v + '%');
    return h('div.rvi-row', null, h('div.rvi-q', null, label),
      h('div.rvi-fields', null,
        h('input.rvi-range', { type: 'range', min: '0', max: '100', step: '5', value: String(v), 'aria-label': label, 'data-info': tip,
          oninput: (e) => { I.a[key] = +e.target.value; out.textContent = e.target.value + '%'; } }),
        out,
        own ? h('button.btn.ghost.rvi-reset', { type: 'button', onclick: () => { I.a[key] = null; redraw(); } }, 'Use my choice above') : null));
  }

  function lufsRow(redraw) {
    const shown = LUFS[I.a.loudness] != null ? LUFS[I.a.loudness] : -14;
    return h('div.rvi-row', null, h('div.rvi-q', null, 'Loudness target'),
      h('div.rvi-fields', null,
        h('input.rvi-num', { type: 'number', min: '-40', max: '-1', step: '0.5', value: String(I.a.lufs != null ? I.a.lufs : shown), 'aria-label': 'Loudness target in LUFS',
          'data-info': 'Integrated loudness the mix check aims for (LUFS)', onchange: (e) => { const n = parseFloat(e.target.value); I.a.lufs = isFinite(n) ? Math.max(-40, Math.min(-1, n)) : null; e.target.value = String(I.a.lufs != null ? I.a.lufs : shown); } }),   /* no redraw here: this runs as the focus leaves the box, and a redraw would swallow the click that took it */
        h('span.rvi-val', null, 'LUFS'),
        I.a.lufs != null ? h('button.btn.ghost.rvi-reset', { type: 'button', onclick: () => { I.a.lufs = null; redraw(); } }, 'Use my choice above') : null));
  }

  /* ── Train on my taste ── */
  function followTaste(redraw) {
    let since = 0, log = [];                     // ask only for new log lines each tick, not the whole log again
    const tick = () => {
      Promise.resolve(api().get('/api/job?since=' + since)).then((j) => {
        if (!j || j.kind !== 'taste') { I.tasteBusy = false; I.tasteMsg = ''; return redraw(); }
        if (Array.isArray(j.log)) { log = log.concat(j.log).slice(-50); }
        if (typeof j.total === 'number') since = j.total;
        I.tasteMsg = j.status === 'running' ? (j.step || 'Working…') : '';
        if (j.status === 'running') { redraw(); return setTimeout(tick, 700); }
        I.tasteBusy = false;
        if (j.status !== 'done') I.err = 'Training did not finish: ' + (log.slice(-2).join(' · ') || 'see the log');
        return Promise.resolve(api().get('/api/dawreview/taste')).then((t) => { I.taste = t; I.files = []; redraw(); });
      }).catch((e) => { I.tasteBusy = false; I.tasteMsg = ''; I.err = why(e, 'Could not follow the training'); redraw(); });
    };
    tick();
  }

  function tastePanel(redraw) {
    const T = I.taste || { trained: false, traits: [] };
    const traits = Array.isArray(T.traits) ? T.traits : [];   /* a reply without the list (an older taste file) still opens */
    const box = h('div.rvi-taste#rviTaste');
    const head = h('button.rvi-link', { type: 'button', 'aria-expanded': String(I.tasteOpen),
      'data-info': 'Teach HypnoMix your sound from projects and finished songs you like, so fixes move toward your own habits',
      onclick: () => { I.tasteOpen = !I.tasteOpen; redraw(); } }, (I.tasteOpen ? '▾ ' : '▸ ') + 'Train on my taste' + (T.trained ? ' · ' + traits.filter((t) => t.kept).length + ' kept' : ''));
    box.append(head);
    if (!I.tasteOpen) return box;
    const body = h('div.rvi-taste-body');
    body.append(h('p.rvi-help', null, 'Choose several projects (Live sets give the most) and finished songs you like. Nothing is changed in them. You will see what I notice, and keep or drop each habit.'));
    const chips = h('div.rvi-refs', null, I.files.map((p, i) => h('span.rvi-chip', { title: p }, h('span.rvi-chip-t', null, base(p)),
      h('button.rvi-x', { type: 'button', 'aria-label': 'Remove ' + base(p), onclick: () => { I.files.splice(i, 1); redraw(); } }, '×'))));
    body.append(chips);
    const acts = h('div.rvi-acts');
    acts.append(h('button.btn', { type: 'button', disabled: I.tasteBusy, onclick: async () => {
      try { const p = await pick('song'); if (p && I.files.indexOf(p) < 0) I.files.push(p); } catch (e) { I.err = why(e, 'Could not open the file picker'); } redraw(); } }, 'Add a project or song…'));
    acts.append(h('button.btn.primary', { type: 'button', disabled: I.tasteBusy || !I.files.length, onclick: () => {
      if (I.tasteBusy || !I.files.length) return;              /* a second click before the redraw: one training */
      I.tasteBusy = true; I.err = ''; I.tasteMsg = 'Starting…'; redraw();
      Promise.resolve(api().post('/api/dawreview/taste/train', { files: I.files.slice() })).then(() => followTaste(redraw))
        .catch((e) => { I.tasteBusy = false; I.tasteMsg = ''; I.err = why(e, 'The training could not start'); redraw(); });
    } }, I.tasteBusy ? 'Learning…' : 'Learn my taste'));
    body.append(acts);
    if (I.tasteBusy) body.append(h('div.scanbar', null, h('i', { style: { width: '100%', opacity: '0.35' } })), h('div.rvi-help', null, I.tasteMsg));
    if (T.trained) {
      const groups = {};
      traits.forEach((t) => (groups[t.group] = groups[t.group] || []).push(t));
      const list = h('div.rvi-traits', { 'aria-label': 'What I noticed about your taste' });
      Object.keys(groups).forEach((g) => {
        list.append(h('div.rvi-trait-group', null, g));
        groups[g].forEach((t) => {
          const cb = h('input', Object.assign({ type: 'checkbox', id: 'rviT_' + String(t.id).replace(/[^\w-]/g, '_') }, t.kept ? { checked: '' } : {}));
          cb.checked = !!t.kept;
          cb.addEventListener('change', () => {
            t.kept = cb.checked;
            const k = {}; k[t.id] = cb.checked;
            Promise.resolve(api().post('/api/dawreview/taste/keep', { kept: k })).catch((e) => { t.kept = !t.kept; I.err = why(e, 'Could not save that switch'); redraw(); });   /* not saved: the switch goes back to what the app has */
          });
          list.append(h('label.rvi-trait', { 'for': cb.id }, cb, h('span', null, t.text), h('span.rvi-keep', null, 'keep')));
        });
      });
      body.append(h('p.rvi-help', null, 'Read from ' + (T.sources || []).length + ' file' + ((T.sources || []).length === 1 ? '' : 's') + '. Kept habits nudge targets part-way toward yours; they never replace the defaults.'), list);
      if ((T.skipped || []).length) body.append(h('p.rvi-help', null, 'Not read: ' + T.skipped.join('; ')));
      body.append(h('button.btn.ghost', { type: 'button', onclick: () => {
        Promise.resolve(api().post('/api/dawreview/taste/forget', {})).then((t) => { I.taste = t; redraw(); }).catch((e) => { I.err = why(e, 'Could not forget it'); redraw(); }); } }, 'Forget what I learned'));
    }
    box.append(body);
    return box;
  }

  function criticRoundsRow(redraw) {
    const val = Math.max(1, Math.min(4, Math.round(Number((I.a && I.a.critic_rounds) || 3))));
    if (I.a && I.a.critic_rounds == null) I.a.critic_rounds = val;
    const label = CRITIC_ROUND_LABELS[val] || (val + ' passes');
    const slider = h('input#rviCriticRounds', {
      type: 'range', min: '1', max: '4', step: '1', value: String(val),
      'aria-label': 'Listening critic passes',
      'data-info': 'How many listen-and-refine rounds Apply All runs to verify your mix stays true to your vibe',
      oninput: (e) => { I.a.critic_rounds = Math.max(1, Math.min(4, Number(e.target.value) || 3)); redraw(); },
    });
    slider.value = String(val);
    return h('div.rvi-row', null,
      h('div.rvi-q', null, 'Listening critic passes'),
      h('div.rvi-fields', { style: { display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' } },
        slider,
        h('span.rvi-help#rviCriticRoundsVal', { style: { margin: 0, fontWeight: 500 } }, label)));
  }

  function guidedTasteCallout(redraw) {
    const T = I.taste || { trained: false, traits: [] };
    if (T.trained || I.tasteDismissed || I.tasteOpen) return null;
    const refs = (I.a && Array.isArray(I.a.references)) ? I.a.references : [];
    const artistInput = h('input.rvi-text#rviFavArtists', {
      type: 'text', maxlength: '180',
      placeholder: 'Favorite artists or mix references (e.g. Bon Iver, Radiohead, Frank Ocean)…',
      value: (I.a && I.a.favorite_artists) || '',
      'aria-label': 'Favorite artists or mix references',
      style: { width: '100%', marginBottom: '8px', boxSizing: 'border-box' },
      oninput: (e) => { if (I.a) I.a.favorite_artists = e.target.value; },
    });
    const refChips = refs.length ? h('div.rvi-chips', { style: { display: 'flex', flexWrap: 'wrap', gap: '6px', marginBottom: '8px' } },
      refs.map((p, i) => h('span.rvi-chip', { title: p }, base(p),
        h('button.rvi-x', { type: 'button', 'aria-label': 'Remove ' + base(p), onclick: () => { refs.splice(i, 1); redraw(); } }, '×')))) : null;
    return h('div.rvi-taste-intro#rviTasteIntro', {
      style: {
        border: '1px solid var(--accent, #58a6ff)',
        borderRadius: '8px',
        padding: '10px 12px',
        marginBottom: '12px',
        background: 'rgba(88, 166, 255, 0.08)',
      },
    },
      h('div', { style: { fontWeight: 600, marginBottom: '4px' } }, 'Personalize your AI first (recommended)'),
      h('p.rvi-help', { style: { margin: '0 0 8px 0' } },
        'Train on 2–5 of your Ableton sets or mixes, type your favorite artists, or upload reference songs so Review matches your ear — or skip and let our listening agent auto-detect your vibe.'),
      artistInput,
      refChips,
      h('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
        h('button.btn.primary#rviStartTaste', {
          type: 'button',
          onclick: () => { I.tasteOpen = true; redraw(); },
        }, 'Train on my taste'),
        refs.length < 5 ? h('button.btn#rviIntroAddRef', {
          type: 'button',
          'data-info': 'Upload a finished reference song you love so the scan compares tone, dynamics, and width against it',
          onclick: async () => {
            try {
              const p = await pick('audio');
              if (p && I.a) {
                I.a.references = I.a.references || [];
                if (I.a.references.indexOf(p) < 0) I.a.references.push(p);
                redraw();
              }
            } catch (e) { I.err = why(e, 'Could not pick a reference song'); redraw(); }
          },
        }, '+ Upload Reference Song') : null,
        h('button.btn.ghost#rviSkipTaste', {
          type: 'button',
          onclick: () => { I.tasteDismissed = true; redraw(); },
        }, 'Skip for now')));
  }

  /* ── the panel ──
     opts: { redraw, start, cancel, picker (the scan-type picker), label (the run button's words), busy } */
  function panel(opts) {
    const redraw = opts.redraw || function () {};
    load(redraw);
    const simple = isSimple();
    const root = h('div.rvi' + (simple ? '.rvi-simple' : '.rvi-adv'), { 'data-mode': simple ? 'simple' : 'advanced', style: { paddingBottom: '72px' } });
    if (!I.loaded) { root.append(h('p.rvi-help', null, 'Looking at your song…')); return { el: root, simple }; }
    const a = I.a;
    if (I.err) root.append(h('div.rvi-err', { role: 'alert' }, I.err, h('button.btn.ghost', { type: 'button', onclick: () => { I.err = ''; redraw(); } }, 'Dismiss')));
    if (simple) {
      root.append(h('h3.rvi-title', null, 'Ready when you are'),
        h('p.rvi-sub', null, 'Pick your preferences or leave Genre on Auto-detect so the first listening agent figures out your song\u2019s style.'),
        guidedTasteCallout(redraw),
        genreRow(redraw),
        seg('How polished?', POLISH, 'polish', redraw, 'Keep it raw changes the least; Radio polish is the most finished. Fixes stay gentle either way'),
        criticRoundsRow(redraw),
        h('div.rvi-acts.rvi-go', null,
          h('button.btn.primary.rvi-big#rviGo', { type: 'button', disabled: !!opts.busy, onclick: opts.start }, 'Make it release-ready'),
          h('button.btn.ghost', { type: 'button', onclick: opts.cancel }, 'Cancel')),
        h('p.rvi-help.rvi-center', null, 'Nothing is changed until you approve it, and every fix can be undone.'),
        tastePanel(redraw));
      return { el: root, simple };
    }
    root.append(
      h('h3.rvi-title', null, 'About this song'),
      guidedTasteCallout(redraw),
      genreRow(redraw), refsRow(redraw),
      h('h3.rvi-title', null, 'How should it sound?'),
      seg('How polished?', POLISH, 'polish', redraw, 'Where every fix starts: from barely touched to fully finished'),
      criticRoundsRow(redraw),
      seg('Pitch correction', PITCH, 'pitch', redraw, 'How much of each proposed tuning move is applied'),
      seg('Timing', TIMING, 'timing', redraw, 'Leave it: no timing changes proposed. Tighten gently: small nudges only'),
      seg('Loudness', LOUD, 'loudness', redraw, 'Streaming about -14 LUFS, Loud about -9, Dynamic about -16'),
      seg('Vocal level', VOCAL, 'vocal', redraw, 'Where the vocal should sit against the band'),
      seg('Brightness', BRIGHT, 'brightness', redraw, 'Softer or more open top end'),
      h('details.rvi-det', null, h('summary', null, 'Per-tool settings'),
        amountRow('Pitch fix amount', 'pitch_amount', PITCH_AMT[a.pitch] != null ? PITCH_AMT[a.pitch] : 70, redraw, 'Where the Amount slider of every tuning fix starts'),
        amountRow('Timing fix amount', 'timing_amount', 75, redraw, 'Where the Amount slider of every timing fix starts'),
        lufsRow(redraw)),
      h('label.rvi-work', { 'data-info': 'Switches auto-apply off and keeps every kind of fix for you to approve' },
        (function () { const c = h('input#rviWork', Object.assign({ type: 'checkbox' }, a.work_with_me ? { checked: '' } : {})); c.checked = !!a.work_with_me; c.addEventListener('change', () => { a.work_with_me = c.checked; }); return c; })(),
        h('span', null, 'Work with me: ask before each kind of fix')),
      tastePanel(redraw),
      h('h3.rvi-title', null, 'Which scan?'),
      opts.picker ? opts.picker() : null);
    return { el: root, simple };
  }

  /* what review.js sends with the scan: { intake: {answers, simple}, mode, askFirst } (null while the answers have not loaded) */
  function payload(currentMode) {
    if (!I.loaded || !I.a) return null;
    const simple = isSimple();
    const a = I.a;
    const rounds = Math.max(1, Math.min(4, Math.round(Number(a.critic_rounds) || 3)));
    const fav = String(a.favorite_artists || '').trim();
    const refs = Array.isArray(a.references) ? a.references.slice() : [];
    I.loaded = false;                                  // the next intake is read again (this song's answers are saved by the scan)
    if (simple) {
      const sa = { genre: a.genre || '', polish: a.polish || 'light', critic_rounds: rounds };
      if (fav) sa.favorite_artists = fav;
      if (refs.length) sa.references = refs;
      return { intake: { simple: true, answers: sa }, mode: 'mastering', askFirst: false };
    }
    const answers = { genre: a.genre || '', polish: a.polish, pitch: a.pitch, timing: a.timing, loudness: a.loudness, vocal: a.vocal,
      brightness: a.brightness, work_with_me: !!a.work_with_me, references: refs, scan_type: currentMode ? currentMode() : a.scan_type,
      critic_rounds: rounds };
    if (fav) answers.favorite_artists = fav;
    ['pitch_amount', 'timing_amount', 'lufs'].forEach((k) => { if (a[k] != null) answers[k] = a[k]; });
    return { intake: { simple: false, answers }, mode: null, askFirst: !!a.work_with_me };
  }

  const strengthOf = (polish) => ({ raw: 50, light: 70, polished: 85, radio: 100 }[polish] || 100);
  const criticRounds = () => Math.max(1, Math.min(4, Math.round(Number((I.a && I.a.critic_rounds) || 3))));

  HX.reviewIntake = { panel, payload, simple: isSimple, strengthOf, criticRounds, tastePanel, state: I, reset: () => { I.loaded = false; } };
})();
