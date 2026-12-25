/* Taste Memory: the rating row under a remix or one of the Assistant's fixes, and the parts of the Memory & Tastes tab
   that show what the app learned (assistant.js draws the tab and calls these). Every text comes in as text, never HTML. */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};
  const h = (...a) => HX.h(...a);
  const URL_ = '/api/chat/memory';
  const inApp = () => !!(HX.api && HX.api.inApp);

  /* ---------- stars ---------- */
  const rated = new Map();                                    /* what is on screen survives a redraw of its card */
  HX.tasteRating = function (o) {
    if (!inApp() || !o || !o.id) return null;
    const key = o.what + ':' + o.id;
    const st = rated.get(key) || { stars: 0, words: '', note: '' };
    rated.set(key, st);
    const box = h('div.taste-rate', { role: 'group', 'aria-label': 'Rate ' + o.about });
    async function send(stars, words) {
      const old = { stars: st.stars, words: st.words };
      st.stars = stars; st.words = words; st.note = ''; st.draw();
      try {
        const res = await HX.api.post(URL_, { action: 'rate', what: o.what, id: String(o.id), about: o.about, stars, words });
        st.note = res && res.ok ? (words ? 'Kept, with your words' : 'Kept') : (res && res.off ? 'Not kept: remembering is off' : 'Could not keep it');
      } catch (e) {
        Object.assign(st, old); st.note = 'Could not keep it: ' + ((e && e.message) || e);
      }
      st.draw();                                               /* the card may have been drawn again while this was on its way */
    }
    function draw() {
      const had = box.contains(document.activeElement) ? document.activeElement.getAttribute('aria-label') : null;
      const words = h('input', { type: 'text', maxlength: '500', 'aria-label': 'What was it? (optional)', placeholder: 'What was it? (optional)', value: st.words });
      const keep = () => { const w = words.value.trim(); if (w !== st.words) send(st.stars, w); };
      words.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); keep(); } e.stopPropagation(); });
      box.replaceChildren(
        h('span.taste-stars', null, ...[1, 2, 3, 4, 5].map((n) => h('button', {
          type: 'button', 'aria-label': n + (n === 1 ? ' star' : ' stars'), 'aria-pressed': n === st.stars ? 'true' : 'false',
          onclick: () => send(n, st.words),
        }, n <= st.stars ? '★' : '☆'))),
        ...(st.stars ? [words, h('button.btn.sm', { type: 'button', onclick: keep }, 'Keep')] : []),
        h('span.taste-note', { role: 'status' }, st.note));
      if (had) { const again = [...box.querySelectorAll('[aria-label]')].find((x) => x.getAttribute('aria-label') === had); if (again) again.focus(); }
    }
    st.draw = draw;
    draw();
    return box;
  };

  /* ---------- a lesson was used: one line, and its undo right there ---------- */
  const undone = new WeakSet();
  HX.tasteUsed = function (n, after) {
    if (!n || !n.text) return null;
    const line = h('p.taste-used', { role: 'status' });
    function draw() {
      if (undone.has(n)) { line.replaceChildren('Undone. The app no longer starts from this.'); return; }
      const btn = h('button.btn.sm', { type: 'button', onclick: async () => {
        btn.disabled = true;
        try {
          await HX.api.post(URL_, { action: 'decide_lesson', key: n.key, yes: false });
          undone.add(n); draw();
          if (HX.toast) HX.toast('Undone: the app no longer starts from this', 2600);
          if (after) after();
        } catch (e) { btn.disabled = false; if (HX.toast) HX.toast('Could not undo it: ' + ((e && e.message) || e), 3600); }
      } }, 'Undo this lesson');
      line.replaceChildren(h('span', null, n.text), ...(inApp() && n.key ? [btn] : []));
    }
    draw();
    return line;
  };

  /* ---------- the tab ---------- */
  const open = new Set();
  const day = (t) => String(t || '').slice(0, 10);
  const DID = { note: 'said', rating: 'rated', choice: 'picked', accept: 'approved', reject: 'said no to', undo: 'undid', own_change: 'changed by hand' };
  const WHO = { person: 'You', assistant: 'The Assistant', agent: 'Another program' };
  function eventText(e) {
    const what = e.kind === 'rating' && Number(e.value) > 0 ? '★' + e.value + ' ' + e.subject
      : [e.subject, e.value === 'less' || e.value === 'more' ? '(' + e.value + ')' : ''].filter(Boolean).join(' ');
    return day(e.t) + ' · ' + (WHO[e.source] || 'You') + ' ' + (DID[e.kind] || e.kind) + (what ? ' ' + what : '')
      + (e.words ? ': ' + e.words : e.about ? ' · ' + e.about : '') + (e.project ? ' · ' + e.project : '');
  }
  const row = (cls, ...kids) => h('div.taste-row' + (cls || ''), null, ...kids);
  const x = (label, onclick) => h('button.btn.sm.ghost', { type: 'button', title: 'Forget', 'aria-label': 'Forget: ' + label, onclick }, '×');
  function fold(key, title, kids) {
    const d = h('details.taste-fold', null, h('summary', null, title), ...kids);
    d.open = open.has(key);
    d.addEventListener('toggle', () => { if (d.open) open.add(key); else open.delete(key); });
    return d;
  }
  const eventRow = (e, act) => row('', h('span', null, eventText(e)),
    x(eventText(e), (ev) => act(ev.currentTarget, { action: 'forget_event', id: e.id }, 'Could not forget it')));

  /* what the app learned: one line each, the evidence folded away */
  HX.tasteLessons = function (data, act) {
    const waiting = new Set((data.proposals || []).map((p) => p.lesson).filter(Boolean));
    const list = Array.isArray(data.lessons) ? data.lessons : [];
    const state = (l) => l.used ? 'in use' : waiting.has(l.key) ? 'waits for your OK' : l.state === 'lesson' ? (l.undone ? 'undone, not used' : 'not used')
      : l.state === 'mixed' ? 'you said both' : 'only a guess';
    return [h('div.taste-head', null, 'What I Learned'),
      ...(list.length ? list.map((l) => h('div.taste-lesson', null,
        row('', h('span', null, l.text, h('small', null, ' ' + state(l) + ' · ' + l.count + '×' + (l.project ? ' · only ' + l.project : ''))),
          l.used ? h('button.btn.sm', { type: 'button', 'aria-label': 'Undo: ' + l.text, onclick: (ev) => act(ev.currentTarget, { action: 'decide_lesson', key: l.key, yes: false }, 'Could not change it') }, 'Undo')
            : l.state === 'lesson' && !waiting.has(l.key) ? h('button.btn.sm', { type: 'button', 'aria-label': 'Use: ' + l.text, onclick: (ev) => act(ev.currentTarget, { action: 'decide_lesson', key: l.key, yes: true }, 'Could not change it') }, 'Use it') : null,
          x(l.text, (ev) => act(ev.currentTarget, { action: 'forget_lesson', key: l.key }, 'Could not forget it'))),
        l.evidence && l.evidence.length ? fold('l:' + l.key, 'Why', l.evidence.slice().reverse().map((e) => eventRow(e, act))) : null))
        : [h('p.taste-empty', null, 'Nothing yet. Rate a remix or say what you like: two times the same makes a lesson. The app then starts there, and you can undo it here.')])];
  };

  /* what you said and did, what the app starts with, the switches, the one file */
  const SWITCHES = [
    ['remember', 'Remember what I do', 'Ratings, undos, choices and what you say about the sound. All on this computer.'],
    ['cloud', 'Use my notes with cloud AI', 'Off: only an AI on this computer gets them.'],
    ['auto', 'Use what you learn without asking me', 'A lesson only moves where the app starts. Off: every lesson waits for your OK.'],
    ['guide', 'Guide me', 'Ask one short question at a time on your first few remixes, mixes, masters or new parts.'],
  ];
  HX.tasteRecord = function (data, act) {
    const evs = Array.isArray(data.events) ? data.events : [], n = data.event_count || evs.length, set = data.settings || {};
    const first = Array.isArray(data.first) ? data.first : [];
    return [
      evs.length ? fold('events', 'What you said and did (' + n + ')', [...evs.map((e) => eventRow(e, act)),
        n > evs.length ? h('p.taste-empty', null, 'The last ' + evs.length + '. Export shows them all.') : null]) : null,
      ...(first.length ? [
        h('div.taste-head', null, 'What the app starts with'),
        h('p.taste-empty', null, 'Human-first defaults before the app knows you. Your own choices and lessons always win; switch any line off here.'),
        ...first.map((f) => h('label.taste-switch', { 'data-first-id': f.id },
          h('input', { type: 'checkbox', 'aria-label': f.say, checked: f.on ? 'checked' : null,
            onchange: (ev) => { const on = ev.target.checked; act(ev.target, { action: 'first', id: f.id, on }, 'Could not change it').then((ok) => { if (ok === false) ev.target.checked = !on; }); } }),
          h('span', null, f.say, h('small', null, f.why)))),
      ] : []),
      h('div.taste-head', null, 'Your Choice'),
      ...SWITCHES.map(([name, label, help]) => h('label.taste-switch', null,
        h('input', { type: 'checkbox', 'aria-label': label, checked: set[name] ? 'checked' : null,
          onchange: (ev) => { const on = ev.target.checked; act(ev.target, { action: 'setting', name, on }, 'Could not change it').then((ok) => { if (ok === false) ev.target.checked = !on; }); } }),
        h('span', null, label, h('small', null, help)))),
      h('div', null, h('button.btn.sm.taste-export', { type: 'button', onclick: exportAll }, 'Export as one file')),
    ];
  };
  async function exportAll() {
    try {
      const res = await HX.api.post(URL_, { action: 'export' });
      const url = window.URL.createObjectURL(new Blob([res.text], { type: 'text/markdown;charset=utf-8' }));
      const a = h('a', { href: url, download: res.name });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => window.URL.revokeObjectURL(url), 2000);
    } catch (e) { if (HX.toast) HX.toast('Could not export: ' + ((e && e.message) || e), 3600); }
  }

  /* one note: its text, Edit, forget */
  let editing = null;                                         /* {id, text}: what is being typed survives a redraw */
  HX.tasteNote = function (m, text, act, redraw, project) {
    if (editing && editing.id === m.id) {
      const inp = h('input', { type: 'text', maxlength: '500', 'aria-label': 'Edit this note', value: editing.text, oninput: (e) => { editing.text = e.target.value; } });
      const save = async (ev) => { const t = inp.value.trim(); if (!t) return; if (await act(ev && ev.currentTarget && ev.currentTarget.tagName === 'BUTTON' ? ev.currentTarget : null, { action: 'edit', id: m.id, text: t }, 'Could not change it') !== false) { editing = null; redraw(); } };
      inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } else if (e.key === 'Escape') { e.stopPropagation(); editing = null; redraw(); } });
      setTimeout(() => { if (inp.isConnected && document.activeElement === document.body) inp.focus(); }, 0);
      return row('', inp, h('button.btn.sm.pri', { type: 'button', onclick: save }, 'Save note'),
        h('button.btn.sm.ghost', { type: 'button', onclick: () => { editing = null; redraw(); } }, 'Cancel'));
    }
    return row('', h('span', null, text),
      h('button.btn.sm.ghost', { type: 'button', 'aria-label': 'Edit: ' + (m.text || ''), onclick: () => { editing = { id: m.id, text: m.text || '' }; redraw(); } }, 'Edit'),
      x(m.text || '', (ev) => act(ev.currentTarget, Object.assign({ action: 'forget', id: m.id }, project ? { project } : {}), 'Could not forget it')));
  };
})();
