/* HypnoDAW · Auto-Mix & Master Genres
   A side panel with twenty genre starting points for the balance and the master, and one featured slider, "Preserve
   Human Dynamics", that shows at once how gently a preset will treat the performance. Every number comes from the
   app: GET /api/master/chain/genres (the list) and POST /api/master/chain/genre (one preset, with what this song's
   Human Feel profile has learned). Nothing in the project changes until "Add to Master" is pressed, and that is one
   undo step. The panel is built the first time it opens.
     HX.automixGenres.open() / close() / toggle() / getState() */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {});

  const LIST_URL = '/api/master/chain/genres';
  const GENRE_URL = '/api/master/chain/genre';
  const STORE_KEY = 'hx_automix_genres_v1';
  const WAIT_MS = 90;                 // while the slider moves: ask once it rests for a moment
  const SVG_NS = 'http://www.w3.org/2000/svg';
  /* twelve hits of an example phrase, soft to loud, in dB below full scale */
  const PHRASE = [-17, -8, -14, -4, -16, -6, -12, -2, -18, -7, -11, -1];
  const PIC = { w: 300, h: 96, floor: -24, bar: 15, step: 25, left: 5 };

  let drawer = null, ui = null, opener = null;
  let timer = null, seq = 0, listing = null;
  const st = { genres: [], hints: {}, id: '', keep: 80, preset: null, q: '', family: '', listErr: '', err: '', busy: false, adding: false };

  /* ---------- small helpers ---------- */
  const pct = (v) => Math.max(0, Math.min(100, Math.round(Number(v) || 0)));
  const num = (v, digits) => {
    const n = Number(v);
    if (!Number.isFinite(n)) return '–';
    const s = Math.abs(n).toFixed(digits == null ? 1 : digits);
    return (n < 0 && Number(s) !== 0 ? '−' : '') + s;
  };
  const signed = (v) => (Number(v) > 0 ? '+' : '') + num(v);
  const plain = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  const current = () => st.genres.find((g) => g.id === st.id) || null;
  const mainTrack = () => (HX.S && HX.S.session && HX.S.session.master) || null;
  const canAdd = () => !!(HX.fxChains && typeof HX.fxChains.load === 'function' && HX.mcp && HX.mcp.connected && mainTrack() && mainTrack().real !== false);

  function recall() {
    try {
      const s = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
      if (!s || typeof s !== 'object') return;
      if (typeof s.id === 'string') st.id = s.id;
      if (Number.isFinite(s.keep)) st.keep = pct(s.keep);
    } catch (_e) { /* private window or damaged entry: the defaults do */ }
  }
  function remember() {
    try { localStorage.setItem(STORE_KEY, JSON.stringify({ id: st.id, keep: st.keep })); } catch (_e) { /* not kept */ }
  }

  function svgEl(name, attrs) {
    const el = document.createElementNS(SVG_NS, name);
    Object.keys(attrs).forEach((k) => el.setAttribute(k, String(attrs[k])));
    return el;
  }

  /* ---------- what a preset does to the example phrase ---------- */
  function shape(level, s) {
    const ratio = Math.max(1, Number(s.compression_ratio) || 1);
    const over = Math.max(0, level - Number(s.threshold_db));
    const squeezed = level - Math.min(Number(s.max_squeeze_db) || 0, over * (1 - 1 / ratio));
    return Math.min(Number(s.limiter_ceiling_db), squeezed + (Number(s.limiter_drive_db) || 0));
  }
  function rangeKept(s) {
    const out = PHRASE.map((v) => shape(v, s));
    return { was: Math.max(...PHRASE) - Math.min(...PHRASE), now: Math.max(...out) - Math.min(...out) };
  }

  function gentleness(s) {
    const q = Number(s.max_squeeze_db) || 0;
    if (q < 1) return 'Barely there';
    if (q < 1.8) return 'Gentle';
    if (q < 2.6) return 'Moderate';
    return 'Firm';
  }
  function openness(lufs) {
    if (lufs <= -16.5) return 'Very open';
    if (lufs <= -13.5) return 'Open';
    if (lufs <= -11.5) return 'Balanced';
    return 'Loud';
  }

  /* ---------- the app ---------- */
  function loadList() {
    if (st.genres.length) return Promise.resolve();
    if (listing) return listing;
    st.listErr = '';
    listing = HX.api.get(LIST_URL).then((r) => {
      const list = (r && Array.isArray(r.genres) ? r.genres : []).filter((g) => g && g.id && g.label);
      if (!list.length) throw new Error('empty');
      st.genres = list;
      if (!current()) st.id = list[0].id;
      loadHints();
    }).catch(() => {
      st.listErr = 'The genre list did not load.';
    }).then(() => {
      listing = null;
      render();
      if (st.genres.length) ask(0);
    });
    render();
    return listing;
  }

  /* The word and loudness on each card, at the usual 80 %. A card without them still works. */
  function loadHints() {
    st.genres.forEach((g) => {
      const hasLufs = g.target_lufs !== null && g.target_lufs !== undefined && g.target_lufs !== '';
      const lufs = hasLufs ? Number(g.target_lufs) : NaN;
      if (Number.isFinite(lufs)) {
        st.hints[g.id] = openness(lufs) + ' · about ' + num(lufs, 0) + ' LUFS';
        const el = ui && ui.cards && ui.cards.querySelector('[data-hint="' + g.id + '"]');
        if (el) el.textContent = st.hints[g.id];
        return;
      }
      HX.api.get(GENRE_URL + '?genre_id=' + encodeURIComponent(g.id)).then((p) => {
        const fetched = p && p.settings && p.settings.target_lufs != null ? Number(p.settings.target_lufs) : NaN;
        if (!Number.isFinite(fetched)) return;
        st.hints[g.id] = openness(fetched) + ' · about ' + num(fetched, 0) + ' LUFS';
        const el = ui && ui.cards && ui.cards.querySelector('[data-hint="' + g.id + '"]');
        if (el) el.textContent = st.hints[g.id];
      }).catch(() => {});
    });
  }

  function ask(wait) {
    clearTimeout(timer);
    if (!st.id || !drawer || drawer.hidden) return;
    st.busy = true;
    const mine = ++seq;                 // only the newest answer is shown
    timer = setTimeout(() => {
      const who = HX.humanFeel && HX.humanFeel.getContextIds ? HX.humanFeel.getContextIds() : {};
      HX.api.post(GENRE_URL, Object.assign({}, who, { genre_id: st.id, human_dynamics: st.keep / 100, use_profile: 1 }), { timeoutMs: 15000 }).then((p) => {
        if (mine !== seq) return;
        if (!p || !p.settings) throw new Error('empty');
        st.preset = p; st.err = ''; st.busy = false;
        renderPreset();
      }).catch(() => {
        if (mine !== seq) return;
        st.preset = null; st.err = 'This preset did not load.'; st.busy = false;
        renderPreset();
      });
    }, wait == null ? WAIT_MS : wait);
  }

  /* The preset as devices of the Chain Library: tone, then compression. Pulling the threshold up where needed keeps
     the promise on screen: even a full-scale peak is turned down by no more than max_squeeze_db. */
  function mainChain(p) {
    const s = p.settings, ratio = Math.max(1.01, Number(s.compression_ratio) || 1.01);
    const threshold = Math.max(Number(s.threshold_db), -Number(s.max_squeeze_db) / (1 - 1 / ratio));
    return {
      id: 'automix-' + p.id, name: p.label + ' (' + pct(p.human_dynamics * 100) + '% human dynamics)', category: 'master',
      devices: [
        { name: 'ACE EQ', unique_id: 'urn:ardour:a-eq', format: 'lv2', bypassed: false, params: {
          'High Pass': 1, 'High Pass Frequency': s.low_cut_hz, 'Frequency 1': 90, 'Gain 1': s.low_shelf_db, 'Frequency 2': 300, 'Gain 2': s.low_mid_db,
          'Frequency 3': 3000, 'Gain 3': s.presence_db, 'Frequency H': 10000, 'Gain H': s.high_shelf_db } },
        { name: 'ACE Compressor (stereo)', unique_id: 'urn:ardour:a-comp#stereo', format: 'lv2', bypassed: false, params: {
          Attack: s.attack_ms, Release: 200, Ratio: ratio, Threshold: Math.round(threshold * 100) / 100, Makeup: 0, Mix: 100 } },
      ],
    };
  }

  function addToMain() {
    if (!st.preset || st.busy || st.adding || !canAdd()) return;
    st.adding = true; renderAdd();
    Promise.resolve(HX.fxChains.load(mainChain(st.preset), mainTrack())).catch(() => {
      if (HX.toast) HX.toast('The preset could not be added to the Master.', 4000);
    }).then(() => { st.adding = false; renderAdd(); });
  }

  /* ---------- the panel ---------- */
  function build() {
    if (drawer) return drawer;
    const h = HX.h;
    recall();
    ui = {};
    const x = svgEl('svg', { width: 14, height: 14, viewBox: '0 0 14 14', 'aria-hidden': 'true' });
    x.append(svgEl('path', { d: 'M3 3l8 8M11 3l-8 8', stroke: 'currentColor', 'stroke-width': 1.8, 'stroke-linecap': 'round', fill: 'none' }));

    ui.search = h('input.hx-amx-input#hxAmxSearch', { type: 'search', placeholder: 'Search genres', 'aria-label': 'Search genres', autocomplete: 'off', spellcheck: 'false',
      oninput: (e) => { st.q = e.target.value; renderCards(); } });
    ui.family = h('select.hx-amx-input#hxAmxFamily', { 'aria-label': 'Kind of music', onchange: (e) => { st.family = e.target.value; renderCards(); } });
    ui.cards = h('div.hx-amx-cards#hxAmxCards', { role: 'group', 'aria-label': 'Genres' });
    ui.count = h('span.hx-amx-sr#hxAmxCount', { role: 'status', 'aria-live': 'polite' });

    ui.name = h('h3.hx-amx-name#hxAmxName');
    ui.about = h('p.hx-amx-about');
    ui.keepVal = h('output.hx-amx-keep-val#hxAmxKeepVal', { for: 'hxAmxKeep' });
    ui.keep = h('input.hx-amx-range#hxAmxKeep', { type: 'range', min: '0', max: '100', step: '1', 'aria-describedby': 'hxAmxKeepHelp',
      oninput: (e) => { st.keep = pct(e.target.value); remember(); renderKeep(); ask(); } });
    ui.pic = h('div.hx-amx-pic#hxAmxPic');
    ui.kept = h('p.hx-amx-kept#hxAmxKept');
    ui.reads = h('dl.hx-amx-reads#hxAmxReads');
    ui.learned = h('p.hx-amx-learned#hxAmxLearned', { hidden: true });
    ui.more = h('div.hx-amx-more-body');
    ui.moreBox = h('details.hx-amx-more', null, h('summary', null, 'Balance and tone'), ui.more);
    ui.err = h('div.hx-amx-err#hxAmxErr', { role: 'alert', hidden: true });
    ui.add = h('button.hx-amx-primary#hxAmxAdd', { type: 'button', 'aria-describedby': 'hxAmxAddNote', onclick: addToMain });
    ui.addNote = h('p.hx-amx-note#hxAmxAddNote');
    ui.feedback = h('div.hx-amx-feedback#hxAmxFeedback');
    ui.live = h('div.hx-amx-live', null, ui.pic, ui.kept, ui.reads, ui.learned, ui.moreBox);

    ui.detail = h('div.hx-amx-detail', null,
      h('div', null, ui.name, ui.about),
      h('div.hx-amx-keep', null,
        h('div.hx-amx-keep-head', null, h('label', { for: 'hxAmxKeep' }, 'Preserve Human Dynamics'), ui.keepVal),
        ui.keep,
        h('div.hx-amx-ends', { 'aria-hidden': 'true' }, h('span', null, 'Firm and even'), h('span', null, 'Leave my playing alone')),
        h('p.hx-amx-sr#hxAmxKeepHelp', null, 'Higher keeps more of the difference between your soft and loud notes.')),
      ui.err, ui.live, ui.feedback, ui.addNote, h('div.hx-amx-act', null, ui.add));

    ui.body = h('div.hx-amx-body', null,
      ui.detail,
      h('div.hx-amx-browse', null, h('div.hx-amx-filter', null, ui.search, ui.family), ui.cards, ui.count));

    drawer = h('section.hx-amx-drawer#automixGenresDrawer', { role: 'dialog', 'aria-labelledby': 'hxAmxTitle', hidden: true },
      h('div.hx-amx-head', null,
        h('h2.hx-amx-title#hxAmxTitle', null, 'Auto-Mix & Master Genres'),
        h('button.hx-amx-close#hxAmxClose', { type: 'button', 'aria-label': 'Close Auto-Mix & Master Genres', onclick: close }, x)),
      ui.body);
    ui.keep.value = String(st.keep);
    document.body.append(drawer);
    if (HX.on) {
      HX.on('human-feel-changed', () => ask());          // feedback given anywhere changes what a preset does
      ['mode', 'session'].forEach((ev) => HX.on(ev, () => { if (!drawer.hidden) renderAdd(); }));
    }
    return drawer;
  }

  function render() {
    if (!drawer) return;
    renderFamilies(); renderCards(); renderKeep(); renderPreset(); renderFeedback();
  }

  function renderFamilies() {
    const names = Array.from(new Set(st.genres.map((g) => g.family).filter(Boolean)));
    if (ui.family.options.length === names.length + 1) return;
    ui.family.replaceChildren(HX.h('option', { value: '' }, 'All styles'), ...names.map((n) => HX.h('option', { value: n }, n)));
    ui.family.value = st.family;
  }

  function shown() {
    const words = plain(st.q).split(/\s+/).filter(Boolean);
    return st.genres.filter((g) => {
      if (st.family && g.family !== st.family) return false;
      const hay = plain([g.label, g.family, g.description, g.id].join(' '));
      return words.every((w) => hay.includes(w));
    });
  }

  function renderCards() {
    const h = HX.h;
    if (st.listErr) {
      ui.cards.replaceChildren(h('div.hx-amx-empty', null, h('p', null, st.listErr), h('button.hx-amx-btn', { type: 'button', onclick: loadList }, 'Try again')));
      ui.count.textContent = '';
      return;
    }
    if (!st.genres.length) { ui.cards.replaceChildren(h('p.hx-amx-empty', null, 'Loading genres…')); return; }
    const list = shown();
    ui.count.textContent = list.length + (list.length === 1 ? ' genre' : ' genres');
    if (!list.length) {
      ui.cards.replaceChildren(h('div.hx-amx-empty', null, h('p', null, 'No genre matches that search.'),
        h('button.hx-amx-btn', { type: 'button', onclick: () => { st.q = ''; st.family = ''; ui.search.value = ''; ui.family.value = ''; renderCards(); ui.search.focus(); } }, 'Show all genres')));
      return;
    }
    ui.cards.replaceChildren(...list.map((g) => h('button.hx-amx-card' + (g.id === st.id ? '.is-on' : ''), {
      type: 'button', 'data-genre': g.id, 'aria-pressed': String(g.id === st.id), onclick: () => pick(g.id) },
    h('span.hx-amx-card-name', null, g.label),
    h('span.hx-amx-card-about', null, g.description),
    h('span.hx-amx-card-hint', { 'data-hint': g.id }, st.hints[g.id] || ''))));
  }

  function pick(id) {
    if (id !== st.id) {
      st.id = id; st.preset = null; st.err = '';
      remember();
      ui.cards.querySelectorAll('[data-genre]').forEach((b) => {      // in place: the card keeps the keyboard focus
        const on = b.dataset.genre === id;
        b.classList.toggle('is-on', on);
        b.setAttribute('aria-pressed', String(on));
      });
      renderPreset(); renderFeedback();
      ask(0);
    }
    /* one column: the preset is above the cards, so bring it into view */
    if (ui.detail.offsetWidth > ui.body.clientWidth * 0.75) ui.body.scrollTop = 0;
  }

  function renderKeep() {
    ui.keepVal.textContent = st.keep + '%';
    ui.keep.setAttribute('aria-valuetext', st.keep + '% of your dynamics preserved');
  }

  function renderPreset() {
    const h = HX.h, g = current(), p = st.preset;
    ui.name.textContent = g ? g.label : 'Pick a genre';
    ui.about.textContent = g ? g.description : '';
    ui.err.hidden = !st.err;
    if (st.err) ui.err.replaceChildren(h('span', null, st.err), h('button.hx-amx-btn', { type: 'button', onclick: () => ask(0) }, 'Try again'));
    ui.live.hidden = !p;
    renderAdd();
    if (!p) return;
    const s = p.settings, kept = rangeKept(s);
    drawPicture(s);
    ui.kept.textContent = 'Example phrase: keeps ' + num(kept.now) + ' of ' + num(kept.was, 0) + ' dB between the softest and loudest hit.';
    const read = (name, value, note, id) => h('div.hx-amx-read', { 'data-read': id }, h('dt', null, name), h('dd', null, h('strong', null, value), h('span', null, note)));
    ui.reads.replaceChildren(
      read('Compression', gentleness(s), num(s.compression_ratio) + ':1, at most ' + num(s.max_squeeze_db) + ' dB', 'squeeze'),
      read('Headroom ceiling', num(s.limiter_ceiling_db) + ' dB', 'Set your final limiter here', 'ceiling'),
      read('Hits kept', Math.round((Number(s.transient_preservation) || 0) * 100) + '%', num(s.attack_ms, 0) + ' ms before it reacts', 'hits'),
      read('Loudness target', num(s.target_lufs) + ' LUFS', openness(Number(s.target_lufs)), 'loudness'));
    const learned = (Array.isArray(p.learned) ? p.learned : []).filter(Boolean).map(String);
    ui.learned.hidden = !learned.length;
    ui.learned.textContent = learned.length ? 'From your feedback: ' + learned.join(' · ') : '';
    const m = p.mix || {};
    ui.more.replaceChildren(
      h('p', null, h('b', null, 'Balance to try: '), 'vocals ' + signed(m.vocals_db) + ' dB, drums ' + signed(m.drums_db) + ', bass ' + signed(m.bass_db)
        + ', everything else ' + signed(m.music_db) + ', space ' + num(m.space_pct, 0) + '%.'),
      h('p', null, h('b', null, 'Tone: '), 'low cut at ' + num(s.low_cut_hz, 0) + ' Hz, lows ' + signed(s.low_shelf_db) + ' dB, low mids ' + signed(s.low_mid_db)
        + ', presence ' + signed(s.presence_db) + ', highs ' + signed(s.high_shelf_db) + '.'),
      h('p', null, h('b', null, 'Warmth and width: '), num(s.warmth_drive_db) + ' dB of drive, ' + num(s.warmth_wet_pct, 0) + '% blended in; width ' + num(s.width_pct, 0)
        + '%, bass in mono below ' + num(s.bass_mono_hz, 0) + ' Hz.'));
  }

  function drawPicture(s) {
    const y = (db) => Math.round((1 - (Math.max(PIC.floor, Math.min(0, db)) - PIC.floor) / -PIC.floor) * (PIC.h - 4) * 10) / 10 + 2;
    const svg = svgEl('svg', { width: PIC.w, height: PIC.h, viewBox: '0 0 ' + PIC.w + ' ' + PIC.h, role: 'img',
      'aria-label': 'Twelve hits of an example phrase, as played and after this preset' });
    PHRASE.forEach((db, i) => {
      const x = PIC.left + i * PIC.step, out = y(shape(db, s)), was = y(db);
      svg.append(svgEl('rect', { class: 'hx-amx-out', x, y: out, width: PIC.bar, height: Math.max(1, PIC.h - out), rx: 2 }));
      svg.append(svgEl('path', { class: 'hx-amx-was', d: 'M' + (x - 3) + ' ' + was + 'h' + (PIC.bar + 6) }));
    });
    const top = y(Number(s.limiter_ceiling_db));
    svg.append(svgEl('path', { class: 'hx-amx-ceil', d: 'M0 ' + top + 'H' + PIC.w, 'stroke-dasharray': '4 3' }));
    const key = (cls, words) => HX.h('span', null, HX.h('i.' + cls, { 'aria-hidden': 'true' }), words);
    ui.pic.replaceChildren(svg, HX.h('div.hx-amx-legend', null, key('is-was', 'As played'), key('is-out', 'With this preset'), key('is-ceil', 'Ceiling')));
  }

  function renderAdd() {
    const ok = canAdd();
    ui.add.textContent = st.adding ? 'Adding…' : 'Add to Master';
    ui.add.disabled = !ok || !st.preset || st.adding;
    ui.addNote.textContent = ok
      ? 'Puts this tone and compression on the Master track, following Add or Replace in the Chain Library. ⌘Z undoes it. Balance, warmth, width and the final limiter stay up to you.'
      : 'Open a project with the audio engine running to put this on the Master track.';
    ui.add.title = ui.addNote.textContent;
  }

  function renderFeedback() {
    const hf = HX.humanFeel, g = current();
    ui.feedback.replaceChildren();
    if (!g || !hf || typeof hf.renderFeedbackBar !== 'function') { ui.feedback.hidden = true; return; }
    const bar = hf.renderFeedbackBar('automix', g.id, {
      context: { genre: g.id, human_dynamics: st.keep / 100 },
      onFeedback: (res) => { if (res && res.ok) ask(0); },
    });
    ui.feedback.hidden = !bar;
    if (bar) ui.feedback.append(bar);
  }

  /* ---------- open and close ---------- */
  function onKey(e) {
    if (HX.modalOpen && HX.modalOpen()) return;   // a dialog over the panel closes first
    if (e.key === 'Escape' && !e.defaultPrevented && drawer && !drawer.hidden) { e.stopPropagation(); close(); }
  }

  function open() {
    build();
    if (HX.closeOtherStudioDrawers) HX.closeOtherStudioDrawers('automixGenres');
    if (drawer.hidden) {
      opener = document.activeElement;
      drawer.hidden = false;
      document.addEventListener('keydown', onKey);         // listens only while the panel is open
    }
    render();
    if (st.genres.length) ask(0); else loadList();
    ui.search.focus({ preventScroll: true });
    return drawer;
  }

  function close() {
    if (!drawer || drawer.hidden) return;
    const hadFocus = drawer.contains(document.activeElement);
    drawer.hidden = true;
    clearTimeout(timer);
    seq += 1;                                              // an answer still on its way is ignored
    st.busy = false;
    document.removeEventListener('keydown', onKey);
    if (hadFocus && opener && opener.isConnected && typeof opener.focus === 'function') opener.focus();
  }

  function toggle() {
    if (drawer && !drawer.hidden) close(); else open();
  }

  HX.automixGenres = {
    open, close, toggle,
    getState: () => ({ open: !!drawer && !drawer.hidden, genreId: st.id, humanDynamics: st.keep / 100, preset: st.preset }),
  };
})();
