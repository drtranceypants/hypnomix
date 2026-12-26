// The workspace's chat (served at /workchat.js). It draws the one conversation the server keeps (HX.chat in chat_core.js reads
// and streams it) as a full-height transcript: only the rows that changed are drawn again, so a long talk stays fast. Questions
// and settings, and what their buttons do, are chat.js; the cards are chat_cards.js; the guided setup is onboarding.js.
(() => {
  if (typeof WS === 'undefined' || !WS || !window.HX || !HX.chat) return;
  const DRAFT = 'hx.ws.draft', CTX_LINE = /\n*^\[Listening: ([^\n]*)\]\s*$/m;
  const store = HX.chat.getState();
  const R = {rows: new Map(), open: new Map(), dirty: new Set(), all: true, queued: false, follow: true, unseen: false, shown: false,
    busyAt: 0, stopping: false, editing: '', editText: '', full: false, first: true, heard: '', lastTop: 0, lastH: 0, note: undefined, noteAi: '', noteOld: '', sending: false};
  let el = {}, pollT = 0, tickT = 0;

  const secs = ms => { const s = Math.max(0, ms) / 1000; return s < 60 ? s.toFixed(1) + ' s' : Math.floor(s / 60) + ' min ' + Math.floor(s % 60) + ' s'; };
  const clock = t => { const n = Math.max(0, Math.floor(Number(t) || 0)), h = Math.floor(n / 3600), m = Math.floor(n % 3600 / 60), s = String(n % 60).padStart(2, '0'); return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`; };
  const at = t => { const d = new Date((Number(t) || 0) * 1000); return t ? String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0') : ''; };
  const adv = () => WS.mode() === 'advanced';
  const say = t => { const s = document.getElementById('sr'); if (s) { s.textContent = ''; setTimeout(() => { s.textContent = t; }, 30); } };
  const fail = err => showMsg((err && err.message) || String(err), errKind(err));

  // ---------------------------------------------------------------- the AI in use
  function ai() {
    const st = store.settings, p = st && (st.providers || []).find(x => x.id === st.provider);
    if (!p) return {known: false, ready: false, name: '', model: ''};
    const cli = p.id === 'cli' ? (st.clis || []).find(c => c.id === p.model) : null;
    const ready = !!((p.no_key || p.key_hint) && p.model && (p.id !== 'cli' || (cli && cli.available)));
    return {known: true, ready, id: p.id, name: cli ? cli.name : String(p.label).replace(/ \(.*\)$/, ''), model: cli ? '' : p.model};
  }

  // ---------------------------------------------------------------- text: a small, safe markdown
  function inline(s) {
    const kept = [], keep = h => '\u0001' + (kept.push(h) - 1) + '\u0001';
    const link = (u, t) => keep(`<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`);
    let h = esc(String(s).replace(/\u0001/g, ''));
    h = h.replace(/(`+)(.+?)\1/g, (m, q, c) => keep('<code>' + c.trim() + '</code>'));
    h = h.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (m, t, u) => link(u, t));
    h = h.replace(/https?:\/\/(?:(?!&(?:quot|lt|gt);)[^\s<\u0001])+/g, u => { const end = (u.match(/[.,;:!?)\]'*]+$/) || [''])[0]; return link(u.slice(0, u.length - end.length), u.slice(0, u.length - end.length)) + end; });
    h = h.replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>').replace(/(^|[\s(])\*([^*\s](?:[^*\n]*[^*\s])?)\*(?=[\s).,;:!?]|$)/g, '$1<i>$2</i>');
    for (let i = 0; i < 3 && h.includes('\u0001'); i++) h = h.replace(/\u0001(\d+)\u0001/g, (m, n) => kept[+n]);
    return h;
  }
  const FENCE = /^\s*(`{3,}|~{3,})\s*([\w+#.-]*)/, HEAD = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/, RULE = /^\s*([-*_])(?:\s*\1){2,}\s*$/, LI = /^(\s*)([-*+•]|\d{1,3}[.)])\s+(.*)$/, ROW = /^\s*\|.*\|\s*$/;
  // The text as a list of finished blocks: while a reply is written only its last block changes, so only that one is drawn again.
  function blocks(text) {
    const L = String(text || '').replace(/\r/g, '').split('\n'), out = [];
    let i = 0;
    while (i < L.length) {
      const l = L[i]; let m;
      if (!l.trim()) { i++; continue; }
      if ((m = FENCE.exec(l))) {
        const end = m[1][0], body = []; i++;
        while (i < L.length && !(L[i].trim().startsWith(end.repeat(3)) && !L[i].trim().replace(new RegExp('\\' + end, 'g'), ''))) body.push(L[i++]);
        i++;
        out.push(`<div class="ws-code"><div class="ws-code-h"><span>${esc(m[2] || 'text')}</span><button type="button" class="ws-b quiet" data-ws-copycode>Copy</button></div><pre tabindex="0">${esc(body.join('\n'))}</pre></div>`);
      } else if ((m = HEAD.exec(l))) { out.push(`<p class="ws-h ws-h${Math.min(3, m[1].length)}">${inline(m[2])}</p>`); i++; }
      else if (RULE.test(l)) { out.push('<hr>'); i++; }
      else if (ROW.test(l) && /^\s*\|[\s:|-]+\|\s*$/.test(L[i + 1] || '')) {
        const cells = r => r.trim().replace(/^\||\|$/g, '').split('|').map(c => inline(c.trim())), rows = [];
        const side = L[i + 1].trim().replace(/^\||\|$/g, '').split('|').map(c => (/^\s*:-+:\s*$/.test(c) ? ' class="mid"' : /-:\s*$/.test(c) ? ' class="num"' : ''));
        const head = cells(l); i += 2;
        while (i < L.length && ROW.test(L[i])) rows.push(cells(L[i++]));
        out.push(`<div class="ws-tbl" tabindex="0"><table><thead><tr>${head.map((c, n) => `<th${side[n] || ''}>${c}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map((c, n) => `<td${side[n] || ''}>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);
      } else if (LI.test(l)) {
        const items = [];
        while (i < L.length) {
          if ((m = LI.exec(L[i]))) { items.push({d: m[1].replace(/\t/g, '  ').length, n: /\d/.test(m[2]), v: parseInt(m[2], 10), t: m[3]}); i++; }
          else if (L[i].trim() && /^\s+/.test(L[i]) && items.length) items[items.length - 1].t += '\n' + L[i++].trim();
          else if (!L[i].trim() && LI.test(L[i + 1] || '')) i++;
          else break;
        }
        let h = ''; const st = [];
        items.forEach(x => {
          while (st.length && x.d < st[st.length - 1].d - 1) h += `</li></${st.pop().tag}>`;
          const top = st[st.length - 1];
          if (!top || x.d > top.d + 1) { const tag = x.n ? 'ol' : 'ul'; st.push({d: x.d, tag}); h += x.n && x.v > 1 ? `<ol start="${x.v}">` : `<${tag}>`; } else h += '</li>';
          h += '<li>' + inline(x.t).replace(/\n/g, '<br>');
        });
        while (st.length) h += `</li></${st.pop().tag}>`;
        out.push(h);
      } else if (/^\s*>/.test(l)) {
        const q = []; while (i < L.length && /^\s*>/.test(L[i])) q.push(L[i++].replace(/^\s*>\s?/, ''));
        out.push(`<blockquote>${q.map(inline).join('<br>')}</blockquote>`);
      } else {
        const p = [l]; i++;
        while (i < L.length && L[i].trim() && !FENCE.test(L[i]) && !HEAD.test(L[i]) && !LI.test(L[i]) && !ROW.test(L[i]) && !/^\s*>/.test(L[i])) p.push(L[i++]);
        out.push(`<p>${p.map(inline).join('<br>')}</p>`);
      }
    }
    return out;
  }
  function fillText(body, text) {
    const next = blocks(text), had = body._b || [];
    for (let i = 0; i < next.length; i++) {
      if (had[i] === next[i] && body.children[i]) continue;
      const d = document.createElement('div'); d.innerHTML = next[i];
      if (body.children[i]) body.children[i].replaceWith(d); else body.append(d);
    }
    while (body.children.length > next.length) body.lastElementChild.remove();
    body._b = next;
  }

  // ---------------------------------------------------------------- one row
  // "Measuring loudness" while it runs, "Measured loudness" when it is over.
  const PAST = {Reading: 'Read', Running: 'Ran', Making: 'Made', Getting: 'Got', Letting: 'Let', Putting: 'Put', Setting: 'Set', Splitting: 'Split', Cutting: 'Cut',
    Writing: 'Wrote', Undoing: 'Undid', Redoing: 'Redid', Taking: 'Took', Sending: 'Sent', Building: 'Built', Freezing: 'Froze', Choosing: 'Chose', Giving: 'Gave',
    Hiding: 'Hid', Holding: 'Held', Drawing: 'Drew', Finding: 'Found', Showing: 'Showed', Saying: 'Said', Going: 'Went', Keeping: 'Kept', Leaving: 'Left', Bringing: 'Brought',
    Telling: 'Told', Beginning: 'Began', Losing: 'Lost', Winding: 'Wound', Stopping: 'Stopped', Swapping: 'Swapped', Trimming: 'Trimmed', Mapping: 'Mapped', Planning: 'Planned',
    Scanning: 'Scanned', Dropping: 'Dropped', Clipping: 'Clipped', Snapping: 'Snapped', Dipping: 'Dipped', Panning: 'Panned', Rendering: 'Rendered', Opening: 'Opened',
    Listening: 'Listened', Checking: 'Checked', Looking: 'Looked', Waiting: 'Waited', Playing: 'Played', Showering: 'Showered', Doing: 'Did', Thinking: 'Thought', Feeding: 'Fed'};
  const E_VERB = /(?:sav|mov|chang|remov|delet|creat|us|compar|balanc|measur|paus|resum|renam|duplicat|merg|slic|arrang|tun|tim|updat|prepar|analys|analyz|separat|generat|automat|clos|muts?|mut|solo?|not|rais|reduc|replac|restor|quantis|quantiz|normalis|normaliz|invit|activat|consolidat|bounc|sampl|rout|fad|rat|not|captur|observ|nam|unfreez|ti|trac|plac|typ|disabl|enabl|declin|approv|scal|transpos|pric|shap|glu|driv)ing$/i;
  function past(label) {
    const s = String(label || ''), w = (s.match(/^[A-Za-z]+/) || [''])[0];
    if (!/ing$/.test(w)) return s;
    const p = PAST[w] || (E_VERB.test(w) ? w.slice(0, -3) + 'ed' : /[^aeiou]ying$/.test(w) ? w.slice(0, -4) + 'ied' : w.slice(0, -3) + 'ed');
    return p + s.slice(w.length);
  }
  const ICON = {
    ok: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M3 8.5l3.2 3.2L13 5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    fail: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
    stopped: '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><rect x="4" y="4" width="8" height="8" rx="1.5" fill="currentColor"/></svg>',
    run: '<span class="ws-spin" aria-hidden="true"></span>',
  };
  const WORD = {ok: 'done', fail: 'did not work', stopped: 'stopped', run: 'running'};
  const words = t => String(t || '').replace(CTX_LINE, '').trim();
  const heardWith = t => { const m = CTX_LINE.exec(String(t || '')); return m ? m[1] : ''; };

  function wantOpen(it) { return R.open.has(it.id) ? R.open.get(it.id) : adv() && (it.kind === 'thinking' || it.kind === 'tool' && it.state === 'fail'); }
  function fold(cls, it) {      // a row that opens: a real <details>, its state kept while the row is drawn again
    const d = document.createElement('details'); d.className = cls;
    d.innerHTML = '<summary></summary><div class="ws-fold"></div>'; d.open = wantOpen(it);
    d.querySelector('summary').addEventListener('click', () => { R.open.set(it.id, !d.open); });
    return d;
  }
  const thought = ms => 'Thought for ' + (ms >= 1000 ? secs(ms) : 'a moment');
  const peek = t => (t.slice(-400).split(/\n+|[.!?]\s+/).filter(x => x.trim()).pop() || '').replace(/[*`#]/g, '').trim();      // the thought it is at, for the folded row
  function drawThinking(row, it) {
    const text = String(it.text || '').trim(), long = !it.done || text;
    if (!long) { row.innerHTML = `<div class="ws-think done"><span class="ws-line">${esc(thought(it.ms))}</span></div>`; return; }
    let d = row.querySelector('details');
    if (!d) { row.innerHTML = ''; d = fold('ws-think', it); d.lastElementChild.innerHTML = '<div class="ws-ttext"></div>'; row.append(d); }
    if (!R.open.has(it.id) && d.open !== wantOpen(it)) d.open = wantOpen(it);
    d.classList.toggle('done', !!it.done);
    d.firstElementChild.innerHTML = it.done ? `<span class="ws-line">${esc(thought(it.ms))}</span>`
      : `<i class="ws-pulse" aria-hidden="true"></i><span class="ws-line">Thinking… <span data-since="${esc(Number(it.t) || 0)}">${esc(secs(Date.now() - (Number(it.t) || 0) * 1000))}</span></span><span class="ws-peek" aria-hidden="true">${esc(peek(text))}</span>`;
    const b = d.querySelector('.ws-ttext'), low = b.scrollHeight - b.scrollTop - b.clientHeight < 30;
    b.textContent = text || 'No words yet.';
    if (low && !it.done) b.scrollTop = b.scrollHeight;
  }
  function drawTool(row, it) {
    const st = ICON[it.state] ? it.state : 'ok', run = st === 'run';
    if (run && it.ask) { row.innerHTML = ''; return; }      // the question itself is on screen
    let d = row.querySelector('details');
    if (!d) { row.innerHTML = ''; d = fold('ws-tool', it); row.append(d); }
    if (!R.open.has(it.id) && d.open !== wantOpen(it)) d.open = wantOpen(it);
    d.className = 'ws-tool st-' + st;
    const label = String(it.label || it.text || it.name || 'Working'), prog = run && it.progress ? ` <span class="ws-dim">${esc(it.progress)}</span>` : '';
    const time = run ? `<span class="ws-ms" data-since="${esc(Number(it.t) || 0)}">${esc(secs(Date.now() - (Number(it.t) || 0) * 1000))}</span>`
      : it.ms != null && (adv() || it.ms >= 1000) ? `<span class="ws-ms">${esc(HX.chat.fmtMs(it.ms))}</span>` : '';
    d.firstElementChild.innerHTML = `<span class="ws-ic" title="${WORD[st]}">${ICON[st]}</span><span class="ws-line">${esc(run ? label : past(label))}${prog}<span class="sr"> (${WORD[st]})</span></span>${st === 'fail' ? '<span class="ws-tag bad">did not work</span>' : ''}${time}`;
    const parts = [];
    if (it.detail) parts.push(`<p>${esc(it.detail)}</p>`);
    if (adv()) {
      parts.push(`<p class="ws-dim"><code>${esc(it.name || '')}</code>${it.t ? ' · ' + esc(at(it.t)) : ''}${!run && it.ms != null ? ' · ' + esc(HX.chat.fmtMs(it.ms)) : ''}</p>`);
      if (it.input && it.input !== '{}') parts.push(`<div class="ws-io"><b>Asked with</b><pre tabindex="0">${esc(pretty(it.input))}</pre></div>`);
      if (it.output) parts.push(`<div class="ws-io"><b>Answer</b><pre tabindex="0">${esc(pretty(it.output))}</pre></div>`);
    } else if (!it.detail) parts.push(`<p class="ws-dim">${run ? 'Still working on it.' : st === 'ok' ? 'It worked. There is nothing more to show.' : st === 'fail' ? 'It did not work this time. The reply below says what comes next.' : 'It was stopped.'}</p>`);
    const html = parts.join('');
    if (d._h !== html) { d._h = html; d.lastElementChild.innerHTML = html; }
  }
  const pretty = s => { try { return JSON.stringify(JSON.parse(s), null, 2); } catch (_) { return s; } };

  function drawUser(row, it, last) {
    if (R.editing === it.id && !store.busy) {
      if (!row.querySelector('textarea')) {
        row.innerHTML = `<div class="ws-edit"><label class="sr" for="ws-again">Your last message</label><textarea id="ws-again" rows="2"></textarea><div class="ws-acts on"><button type="button" class="ws-b primary" data-ws-act="resend">Send again</button><button type="button" class="ws-b" data-ws-act="noedit">Cancel</button></div></div>`;
        const t = row.querySelector('textarea'); t.value = R.editText || words(it.text); grow(t); t.focus();
      }
      return;
    }
    const heard = heardWith(it.text);
    row.innerHTML = `<div class="ws-me">${heard ? `<span class="ws-heard" title="Sent along with this message">♪ ${esc(heard)}</span>` : ''}<div class="ws-mytext"></div></div>
      <div class="ws-acts">${adv() && it.t ? `<span class="ws-dim">${esc(at(it.t))}</span>` : ''}<button type="button" class="ws-b quiet" data-ws-act="copy">Copy</button>${last && !store.busy ? '<button type="button" class="ws-b quiet" data-ws-act="edit">Edit and send again</button>' : ''}</div>`;
    row.querySelector('.ws-mytext').textContent = words(it.text);
  }
  function drawReply(row, it) {
    let b = row.querySelector('.ws-text');
    if (!b) { row.innerHTML = '<div class="ws-text"></div><div class="ws-acts"></div>'; b = row.firstElementChild; }
    fillText(b, it.text);
    b.classList.toggle('live', !!it.live);
    row.lastElementChild.innerHTML = it.live ? '' : (it.stopped ? '<span class="ws-tag">Stopped here</span>' : '')
      + (adv() && it.t ? `<span class="ws-dim">${esc(at(it.t))}</span>` : '') + (String(it.text || '').trim() ? '<button type="button" class="ws-b quiet" data-ws-act="copy">Copy</button>' : '');
  }
  function drawRow(row, it, last) {
    row.className = 'ws-r k-' + String(it.kind || 'note').replace(/\W/g, '') + (it.replaced ? ' replaced' : '');
    row.hidden = !!it.gone;
    if (it.gone) return;
    if (it.kind === 'user') drawUser(row, it, last);
    else if (it.kind === 'assistant') drawReply(row, it);
    else if (it.kind === 'thinking') drawThinking(row, it);
    else if (it.kind === 'tool') drawTool(row, it);
    else if (it.kind === 'card' && HX.chatCards) {
      const ctx = {songs: true, act: async (action, value) => {
        const r = await HX.chat.cardAct(it.id, action, value, (store.items[store.byId[it.id]] || it).rev), L = WS.listening();
        if ((action === 'songs' || value === 'songs') && L) L.refresh();
        return r;
      }};
      const c = row.firstElementChild;
      if (c && row._card) HX.chatCards.update(c, it, ctx); else { row.innerHTML = ''; row.append(HX.chatCards.render(it, ctx)); row._card = true; }
    }
    else if (it.kind === 'error') row.innerHTML = `<div class="msg err"><p>${esc(it.text)}</p><div class="ws-acts on"><button type="button" class="ws-b primary" data-ws-act="again">Try again</button><button type="button" class="ws-b" data-ws-act="ai">Check your AI</button><button type="button" class="ws-b quiet" data-report="chat">Report this</button></div></div>`;
    else row.innerHTML = chatItem(it, '');
  }

  // ---------------------------------------------------------------- drawing what changed, at most once a frame
  function later(ids) {
    if (ids) ids.forEach(i => R.dirty.add(i)); else R.all = true;
    if (R.queued) return;
    R.queued = true;
    const run = () => { R.queued = false; draw(); };
    if (document.hidden) setTimeout(run, 200); else requestAnimationFrame(run);
  }
  let lastUser = '', lastPending = '';
  function draw() {
    if (!el.rows) return;
    // chat.js's questions, settings and their buttons read the conversation here
    Object.assign(C, {items: store.items, busy: store.busy, pending: store.pending, settings: store.settings, usage: store.usage,
      queue: store.queue.items, queueHeld: store.queue.held, jobs: store.jobs, last_turn: store.lastTurn});
    let u = '';
    for (let i = store.items.length - 1; i >= 0 && !u; i--) { const it = store.items[i]; if (it.kind === 'user' && !it.replaced && !it.gone) u = it.id; }
    const pend = store.pending ? store.pending.id : '', todo = R.all ? store.items.map(x => x.id) : [...R.dirty];
    if (!R.all) {
      if (u !== lastUser || R.wasBusy !== store.busy) todo.push(lastUser, u);
      if (pend !== lastPending) todo.push(lastPending, pend);
    }
    if (R.wasBusy !== store.busy) R.busyAt = store.busy ? Date.now() : 0;
    R.wasBusy = store.busy; lastUser = u; lastPending = pend;
    if (!store.busy) R.stopping = false;
    R.dirty.clear(); R.all = false;
    if (R.reset) { R.reset = false; R.rows.forEach(r => r.remove()); R.rows.clear(); R.open.clear(); R.editing = ''; R.follow = true; }
    const frag = document.createDocumentFragment();
    new Set(todo).forEach(id => {
      const it = id && store.items[store.byId[id]]; if (!it) return;
      let row = R.rows.get(id);
      if (!row) { row = document.createElement('div'); row.dataset.id = id; R.rows.set(id, row); frag.append(row); }
      try { drawRow(row, it, id === u); } catch (e) { row.textContent = String(it.text || it.title || ''); }
    });
    if (frag.childNodes.length) el.rows.append(frag);
    placeGuide(); drawBusy(); drawTray(); drawTop(); drawReady(); syncBox(); drawPanel();
    pin(); ticking();
  }
  const guiding = () => !!(WS.guide && WS.guide.active());
  function placeGuide() {
    const g = el.guide, after = WS.guide && WS.guide.after ? R.rows.get(WS.guide.after()) : null;
    if (after ? after.nextElementSibling !== g : el.rows.firstElementChild !== g) { if (after) after.after(g); else el.rows.prepend(g); }
    const none = !store.items.some(x => !x.gone) && !guiding();
    el.empty.hidden = !none || !R.loaded;
    if (none) {
      const a = ai(), L = WS.listening(), act = (id, t, cls) => `<button type="button" class="ws-chip${cls || ''}" data-ws-act="${id}">${t}</button>`;
      put(el.empty, `<h2>What are we working on?</h2><p>${a.ready || !a.known ? 'Ask about your song, drop a file here, or pick one of these.' : 'Answers in this chat need an AI, and there is a free way. Listening, scans, mixing and mastering work without one.'}</p>
        <div class="ws-chips">${a.ready || !a.known ? starters().map(chip).join('') + act('guide', 'Run guided setup')
          : act('ai', 'Connect an AI', ' primary') + (L && L.addSong ? act('song', 'Add a song') : '') + (window.openWhatItCanDo ? act('can', 'What HypnoMix can do') : '') + act('guide', 'Run guided setup')}</div>`);
    }
  }
  const chip = t => `<button type="button" class="ws-chip" data-ws-say="${esc(t)}">${esc(t)}</button>`;
  function starters() {
    const songs = S.state && Array.isArray(S.state.songs) && S.state.songs.length;
    return songs ? ['What does the review of my last song say?', 'Which song needs me the most?', 'What can you do for me?'] : ['Do a first pass on my song', 'Make my mix louder, but keep it clean', 'What can you do for me?'];
  }
  function drawBusy() {
    const live = store.items.slice(-6).some(x => (x.kind === 'thinking' && !x.done) || (x.kind === 'assistant' && x.live) || (x.kind === 'tool' && x.state === 'run' && !x.ask));
    const on = store.busy && !store.pending && !live;
    el.busy.hidden = !on;
    if (on && !el.busy.firstChild) el.busy.innerHTML = '<span class="ws-spin" aria-hidden="true"></span><span>Working…</span>';
  }
  function put(host, html) { if (host._h !== html) { host._h = html; host.innerHTML = html; return true; } return false; }
  function drawTray() {
    const a = [], lt = store.lastTurn && store.lastTurn.count > 0 && !store.lastTurn.undone ? store.lastTurn : null;
    store.jobs.forEach(j => a.push(`<div class="ws-tr"><span class="ws-spin${j.state === 'paused' ? ' off' : ''}" aria-hidden="true"></span><span class="ws-trt"><b>${esc(j.label)}</b>${j.pct != null ? ' ' + Math.round(j.pct) + '%' : ''}${j.state === 'paused' ? ' (paused)' : ''}</span>
      ${j.pausable ? `<button type="button" class="ws-b" data-cjob="${esc(j.id)}" data-cjact="${j.state === 'paused' ? 'resume' : 'pause'}">${j.state === 'paused' ? 'Go on' : 'Pause'}</button>` : ''}<button type="button" class="ws-b" data-cjob="${esc(j.id)}" data-cjact="cancel">Cancel</button></div>`));
    if (R.wants && (ai().ready || !el.ta.value.trim())) R.wants = false;
    if (R.wants) a.push('<div class="ws-tr ws-wants"><span class="ws-trt">Connect an AI first. Your message is kept in the box.</span></div>');
    const L = WS.listening();      // orders for an agent, the same as in the Listening Zone
    (L && L.orders ? L.orders() : []).slice(0, 3).forEach(o => a.push(`<div class="ws-tr" data-order="${esc(o.id)}">${o.status === 'claimed' ? '<span class="ws-spin" aria-hidden="true"></span>' : ''}<span class="ws-trt" title="${esc(o.how)}"><b>${esc(o.song)}</b>, ${esc(o.what)}: ${esc(o.how)}</span>
      ${o.made ? `<button type="button" class="ws-b primary" data-ws-order="play">Play new ${esc(o.made)}</button>` : ''}${o.open ? '' : '<button type="button" class="ws-b" data-ws-order="hide" aria-label="Hide this order">×</button>'}</div>`));
    if (store.queue.held && store.queue.items.length) a.push('<div class="ws-tr"><span class="ws-trt">Your next messages wait, because you pressed Stop.</span><button type="button" class="ws-b" id="cqclear">Clear them</button></div>');
    store.queue.items.forEach(q => a.push(C.editQueueId === q.id
      ? `<div class="ws-tr"><input type="text" id="cqeditIn" aria-label="Your waiting message" value="${esc(q.text)}"><button type="button" class="ws-b primary" data-cqsave="${esc(q.id)}">Save</button><button type="button" class="ws-b" id="cqeditNo">Cancel</button></div>`
      : `<div class="ws-tr"><span class="ws-trt"><b>Next:</b> ${esc(words(q.text))}</span><button type="button" class="ws-b" data-cqnow="${esc(q.id)}">Send now</button><button type="button" class="ws-b" data-cqedit="${esc(q.id)}">Edit</button><button type="button" class="ws-b" data-cqun="${esc(q.id)}" aria-label="Take this message out">×</button></div>`));
    if (lt && !store.busy) a.push(`<div class="ws-tr"><span class="ws-trt">${lt.count} change${lt.count === 1 ? '' : 's'} in the last answer</span><button type="button" class="ws-b" id="cundoturn" ${lt.user_edited_since ? 'disabled title="You changed the session yourself since then: use its own Undo"' : ''}>Undo</button></div>`);
    if (!adv() && !store.busy && !store.pending && !store.queue.items.length && ai().ready && !guiding() && store.items.length && !el.ta.value.trim()) {
      const n = WS.now();
      a.push(`<div class="ws-chips">${(n ? ['What would you change in this version?'] : []).concat(starters()).slice(0, 3).map(chip).join('')}</div>`);
    }
    const was = document.activeElement, key = e => JSON.stringify([e.id, e.dataset, (e.closest('[data-order]') || e).dataset]), k = el.tray.contains(was) ? key(was) : '';
    if (put(el.tray, a.join(''))) {
      const i = $('#cqeditIn'); if (i && document.activeElement === document.body) i.focus();
      else if (k) { const b = [...el.tray.querySelectorAll('button')].find(x => key(x) === k); if (b) b.focus(); }      // a step further does not take the keyboard away
    }
  }
  function drawTop() {
    const a = ai(), b = $('#ws-ai'); if (!b) return;
    b.dataset.state = a.known ? (a.ready ? 'ok' : 'no') : '';
    $('#ws-ai-t').textContent = !a.known ? 'Your AI' : !a.ready ? 'Connect an AI' : a.name + (adv() && a.model ? ' · ' + a.model : '');
  }
  // "Ready · Loaded …", from what the app really has. Once, under the first message a newly connected AI answered: it stays with that
  // message (kept over a reload), and comes again only when another AI is connected.
  const READY = 'hx.ws.ready';
  async function readReady(note) {
    let text = 'Ready';
    try {
      const [k, m] = await Promise.all([get('/api/chat/skills', 15000), get('/api/chat/memory', 15000).catch(() => ({}))]);
      const n = (k.skills || []).length, got = [];
      if ((k.guides || []).length) got.push('HypnoMix Guide');
      if (n) got.push(n + ' skill' + (n === 1 ? '' : 's'));
      if (m.settings && m.settings.remember) got.push('Taste Memory');
      if (got.length) text += ' · Loaded ' + (got.length > 1 ? got.slice(0, -1).join(', ') + ' & ' + got[got.length - 1] : got[0]);
    } catch (_) {}
    LS.set(READY, R.note = Object.assign(note, {text})); drawReady();
  }
  function lastAnswer() {
    for (let i = store.items.length - 1; i >= 0; i--) { const x = store.items[i]; if (x.kind === 'assistant' && !x.replaced && !x.gone && String(x.text || '').trim()) return x.id; }
    return '';
  }
  function drawReady() {
    const a = ai(), key = a.ready ? a.id + ' ' + a.name : '';
    if (R.loaded && key) {
      if (R.note === undefined) R.note = LS.get(READY, null);
      if (!R.note || R.note.ai !== key) {
        const id = lastAnswer(), last = id && store.id + ' ' + id;
        if (R.noteAi !== key) { R.noteAi = key; R.noteOld = last; if (!R.note && last) LS.set(READY, R.note = {ai: key}); }      // answers that were there before
        else if (last && last !== R.noteOld && lastUser) { R.note = {ai: key, conv: store.id, after: lastUser}; readReady(R.note); }
      }
    }
    const n = R.note, row = n && n.text && n.conv === store.id ? R.rows.get(n.after) : null;
    el.ready.hidden = !row;
    if (!row) return;
    if (el.ready.textContent !== n.text) el.ready.textContent = n.text;
    if (row.nextElementSibling !== el.ready) row.after(el.ready);
  }

  // ---------------------------------------------------------------- following the stream
  const bottom = () => el.log.scrollHeight - el.log.scrollTop - el.log.clientHeight;
  function pin() {
    if (R.follow) { el.log.scrollTop = el.log.scrollHeight; R.lastTop = el.log.scrollTop; R.lastH = el.log.scrollHeight; }
    drawJump();
  }
  function drawJump() { el.jump.hidden = R.follow || bottom() < 40; el.jump.classList.toggle('new', R.unseen); el.jump.firstElementChild.textContent = R.unseen ? 'New words below' : 'Jump to latest'; }
  function onScroll() {
    const top = el.log.scrollTop, h = el.log.scrollHeight;
    if (bottom() < 40) { R.follow = true; R.unseen = false; }
    else if (top < R.lastTop - 2 && h >= R.lastH) R.follow = false;      // moved up by the reader, not because a row became shorter
    R.lastTop = top; R.lastH = h; drawJump();
  }
  // Somebody reads this from its beginning: the end of the talk if all of it fits, else its first line at the top.
  function reveal(x) {
    if (x.offsetHeight + 24 <= el.log.clientHeight) { toLatest(); return; }
    R.follow = false; el.log.scrollTop += x.getBoundingClientRect().top - el.log.getBoundingClientRect().top - 10;
    R.lastTop = el.log.scrollTop; R.lastH = el.log.scrollHeight; drawJump();
  }
  function toLatest() { R.follow = true; R.unseen = false; pin(); requestAnimationFrame(pin); }

  // ---------------------------------------------------------------- the clocks and the asking
  function ticking() {
    const need = R.shown && !!el.rows.querySelector('[data-since]');
    if (need && !tickT) tickT = setInterval(() => {
      const xs = el.rows.querySelectorAll('[data-since]'); if (!xs.length) { clearInterval(tickT); tickT = 0; return; }
      xs.forEach(x => { x.textContent = secs(Date.now() - Number(x.dataset.since) * 1000); });
    }, 200);
    if (!need && tickT) { clearInterval(tickT); tickT = 0; }
  }
  async function sync(full) {
    const d = await HX.chat.sync(!!full);
    if (d && d.asks) {      // how a question ended comes with the state
      const ch = store.items.filter(x => { const a = d.asks[x.id]; if (!a || Object.keys(a).every(k => JSON.stringify(a[k]) === JSON.stringify(x[k]))) return false; Object.assign(x, a); return true; });
      if (ch.length) later(ch.map(x => x.id));
    }
    if (d && !R.loaded) { R.loaded = true; later([]); if (WS.guide) WS.guide.boot(); }
    return d;
  }
  function poll() {
    clearTimeout(pollT);
    const active = store.busy || store.pending || store.jobs.length;
    pollT = setTimeout(() => {
      if (document.hidden && !active || !R.shown && !active && R.loaded) { poll(); return; }
      sync(false).catch(() => {}).then(poll);
    }, active ? (store.es ? 1200 : 450) : 2500);
  }
  function onStore(st, info) {
    if (info.reset) { R.reset = true; R.all = true; }
    if (!R.follow && (info.addedIds.length || info.changedIds.length)) R.unseen = true;
    const fresh = info.addedIds.concat(info.changedIds);
    if (!R.first && !info.reset) {
      const done = store.items.filter(x => x.kind === 'assistant' && !x.live && !x.replaced && fresh.includes(x.id)).pop();
      if (done && done.id !== R.heard && String(done.text || '').trim()) {
        R.heard = done.id;
        if (R.shown) say('The answer: ' + done.text.replace(/[*`#|]/g, '').slice(0, 400));
        if (window.HXVoice && HXVoice.isSpeakEnabled && HXVoice.isSpeakEnabled()) HXVoice.speak(done.text);
      }
      if (fresh.some(i => { const x = store.items[store.byId[i]]; return x && x.kind === 'ask' && store.pending && store.pending.id === i; })) say('The assistant asks you something.');
    } else R.heard = (store.items.filter(x => x.kind === 'assistant' && !x.live).pop() || {}).id || '';
    R.first = false;
    if (info.reset) later(); else later(fresh);
  }

  // ---------------------------------------------------------------- the message box
  function grow(t) { t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight + 2, Math.max(90, window.innerHeight * .32)) + 'px'; }
  function setDraft(v, quiet) {
    C.draft = v; LS.set(DRAFT, v);
    if (el.ta.value !== v) el.ta.value = v;
    grow(el.ta); if (!quiet) { syncBox(); drawTray(); }
  }
  function syncBox() {
    if (el.ta.value !== C.draft) { el.ta.value = C.draft || ''; LS.set(DRAFT, C.draft || ''); grow(el.ta); }
    const has = !!el.ta.value.trim();
    el.send.textContent = store.busy ? 'Queue' : 'Send'; el.send.disabled = !has || R.sending;
    el.send.title = store.busy ? 'It is sent as soon as this answer is finished' : 'Enter sends. Shift and Enter starts a new line.';
    el.stop.hidden = !store.busy; el.stop.disabled = R.stopping; el.stop.textContent = R.stopping ? 'Stopping…' : 'Stop';
    const ph = C.listening ? 'Listening to you… speak now' : store.busy ? 'Write your next message…' : window.innerWidth <= 700 ? 'Ask, or say what to do' : 'Ask about your song, or tell HypnoMix what to do';
    if (el.ta.placeholder !== ph) el.ta.placeholder = ph;
    const V = window.HXVoice, on = !!(V && V.isSpeakEnabled && V.isSpeakEnabled());
    el.voice.classList.toggle('on', !!C.listening); el.voice.setAttribute('aria-pressed', String(!!C.listening));
    el.speak.classList.toggle('on', on); el.speak.setAttribute('aria-pressed', String(on));
  }
  function nowLine() {
    const n = WS.now(); if (!n) return null;
    const v = n.version != null && n.version !== '' ? 'v' + String(n.version).replace(/^v/i, '') : '', stars = Math.max(0, Math.min(5, Math.round(Number(n.rating) || 0)));
    const name = String(n.song || n.slug || 'your song').replace(/[\[\]\n]/g, ' ').trim(), mix = String(n.remix || n.letter || '').replace(/[\[\]\n]/g, ' ').trim();
    return {t: n.t, stars, name: [name, mix && mix !== name ? mix : ''].filter(Boolean).join(' · '), at: (v ? ' · ' + v : '') + ' @ ' + clock(n.t),
      text: `"${name}"${mix && mix !== name ? ', ' + mix : ''}${v ? ', ' + v : ''} at ${clock(n.t)}${stars ? `, rated ${stars} of 5` : ''}`};
  }
  function drawNow() {
    if (!el.ctx) return;
    const n = nowLine(), on = WS.prefs.ctx;
    el.ctx.hidden = !n; if (!n) return;
    const t = `Listening: ${n.name}${n.at}`;
    if (el.ctxT.textContent !== t) { el.ctxT.firstChild.textContent = `Listening: ${n.name}`; el.ctxT.lastChild.textContent = n.at; }      // a long name gives way, the time stays
    el.ctxS.textContent = n.stars ? '★'.repeat(n.stars) + '☆'.repeat(5 - n.stars) : ''; el.ctxS.setAttribute('aria-label', n.stars ? `rated ${n.stars} of 5` : ''); el.ctxS.hidden = !n.stars;
    el.ctxB.setAttribute('aria-pressed', String(on)); el.ctxB.title = on ? 'Goes along with your message. Click to leave it out.' : 'Not sent. Click to send it along with your message.';
    el.ctxX.textContent = on ? '✓' : 'left out'; el.ctxB.setAttribute('aria-label', `${t}. ${on ? 'Goes along with your message' : 'Left out of your message'}`);
  }
  async function send(raw, o) {
    const text = String(raw || '').trim(); if (!text || R.sending) return false;
    if (text[0] === '/' && !/\s/.test(text)) { const c = slashFor(text.slice(1))[0]; if (c && c.id === text.slice(1).toLowerCase()) { if (!(o && o.chip)) setDraft(''); closeSlash(); runSlash(c); return true; } }
    const a = ai();
    if (a.known && !a.ready) {
      if (o && o.chip) setDraft(text);
      R.wants = true; drawTray(); say('Connect an AI first. Your message is kept in the box.');
      if (WS.guide) WS.guide.start('ai');
      return false;
    }
    const n = WS.prefs.ctx && !(o && o.plain) ? nowLine() : null, whole = n ? `${text}\n\n[Listening: ${n.text}]` : text, box = !(o && o.chip);
    R.sending = true; if (box) setDraft(''); closeSlash(); toLatest();
    try { await HX.chat.sendText(whole); }
    catch (e) { if (box && !el.ta.value) setDraft(text); fail(e); return false; }
    finally { R.sending = false; syncBox(); }
    R.unseen = false; toLatest();
    return true;
  }
  async function stop() {
    if (!store.busy || R.stopping) return;
    R.stopping = true; syncBox();
    try { await HX.chat.stop(); } catch (e) { R.stopping = false; syncBox(); fail(e); }
  }
  async function newChat() {
    try { await HX.chat.newChat(); C.open = false; R.editing = ''; later(); el.ta.focus(); say('A new conversation.'); } catch (e) { fail(e); }
  }
  async function drop(payload) {
    if (!((payload.files || []).length || (payload.paths || []).length)) return;
    el.log.classList.add('busy'); showMsg('Adding what you dropped…', 'ok');
    try {
      const note = el.ta.value.trim(), r = await HX.chatDrop.dropFilesAndPaths(payload, {note});
      showMsg('');
      if (r.ok && note && !r.errors.length && r.attachments.length) setDraft('');
      if (r.errors.length) showMsg(r.errors[0] + (r.errors.length > 1 ? ` (and ${r.errors.length - 1} more)` : ''), 'hint');
      const sets = (r.sets || []).map(x => x.path || (x.set && x.set.path)).filter(Boolean);
      if (sets.length) setDraft((el.ta.value + ' ' + sets.map(p => `"${p}"`).join(' ')).trim());
      toLatest();
    } catch (e) { fail(e); } finally { el.log.classList.remove('busy'); }
  }

  // ---------------------------------------------------------------- "/" commands
  const SLASH = [
    {id: 'new', what: 'Start a new conversation', run: newChat},
    {id: 'stop', what: 'Stop the answer', run: stop, when: () => store.busy},
    {id: 'thinking', what: 'Open or fold every thinking part', run: () => { const xs = store.items.filter(x => x.kind === 'thinking'), on = !xs.some(x => wantOpen(x)); xs.forEach(x => R.open.set(x.id, on)); el.rows.querySelectorAll('details.ws-think').forEach(d => { d.open = on; }); }},
    {id: 'undo', what: 'Undo what the last answer changed', run: async () => { const r = await post('/api/chat/undo-turn', {}); if (r && !r.ok && r.error) showMsg(r.error, 'hint'); await sync(true); }},
    {id: 'clear-queue', what: 'Take out the messages that wait', run: () => HX.chat.queueOp('clear'), when: () => store.queue.items.length},
    {id: 'setup', what: 'Run the guided setup', run: () => WS.guide && WS.guide.start()},
    {id: 'settings', what: 'Your AI: provider, model, budget', run: () => openPanel(true, true)},
  ];
  const slashFor = q => SLASH.filter(c => c.id.startsWith(q.toLowerCase()) && (!c.when || c.when()));
  let pick = 0;
  const slashList = () => { const v = el.ta.value; return /^\/[\w-]*$/.test(v) ? slashFor(v.slice(1)) : []; };
  function drawSlash() {
    const xs = el.noSlash ? [] : slashList();
    pick = Math.max(0, Math.min(pick, xs.length - 1)); el.slash.hidden = !xs.length;
    el.ta.setAttribute('aria-expanded', String(!!xs.length));
    if (xs.length) el.ta.setAttribute('aria-activedescendant', 'ws-sl-' + pick); else el.ta.removeAttribute('aria-activedescendant');
    el.slash.innerHTML = xs.map((c, i) => `<div role="option" id="ws-sl-${i}" data-ws-slash="${esc(c.id)}" aria-selected="${i === pick}"><b>/${esc(c.id)}</b> <span>${esc(c.what)}</span></div>`).join('');
  }
  function closeSlash() { el.slash.hidden = true; pick = 0; el.ta.setAttribute('aria-expanded', 'false'); el.ta.removeAttribute('aria-activedescendant'); }
  function runSlash(c) { Promise.resolve().then(c.run).catch(fail); }

  function onKey(e) {
    if (e.isComposing) return;
    const xs = el.slash.hidden ? [] : slashList();
    if (xs.length) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); pick = (pick + (e.key === 'ArrowDown' ? 1 : xs.length - 1)) % xs.length; drawSlash(); return; }
      if (e.key === 'Tab' && !e.shiftKey || e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); const c = xs[pick]; setDraft(''); closeSlash(); runSlash(c); return; }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); el.noSlash = true; closeSlash(); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey && !e.altKey) { e.preventDefault(); send(el.ta.value); }
    else if (e.key === 'Escape' && store.busy) { e.preventDefault(); e.stopPropagation(); stop(); }
    else if (e.key === 'ArrowUp' && !el.ta.value) {      // the waiting message again, else what was said last
      const q = store.queue.items[store.queue.items.length - 1];
      if (q) { e.preventDefault(); HX.chat.queueOp('remove', q.id).then(r => { if (!el.ta.value) setDraft(words((r && r.text) || q.text)); }).catch(fail); }
      else { const it = store.items[store.byId[lastUser]]; if (it) { e.preventDefault(); setDraft(words(it.text)); el.ta.setSelectionRange(el.ta.value.length, el.ta.value.length); } }
    }
  }

  // ---------------------------------------------------------------- the panel behind the AI button
  const KEEP = ['ckey', 'cmodel', 'cbase', 'cbudget', 'clkey', 'clmodel'];
  function openPanel(on, full) {
    const had = C.open; C.open = !!on; R.full = !!full || adv();
    $('#ws-ai').setAttribute('aria-expanded', String(!!on));
    if (!on) { C.draftProv = null; C.notice = ''; }
    drawPanel(true);
    if (on && !had) { const f = el.panel.querySelector('button, select, input'); if (f) f.focus(); }
    if (!on && had) $('#ws-ai').focus();
  }
  function drawPanel(force) {
    el.panel.hidden = !C.open; if (!C.open) { if (el.panel._h) { el.panel._h = ''; el.panel.innerHTML = ''; $('#ws-ai').setAttribute('aria-expanded', 'false'); } return; }
    const a = ai(), full = R.full || adv();
    const html = `<div class="ws-ph"><h2>Your AI</h2><button type="button" class="ws-b quiet" data-ws-act="closepanel" aria-label="Close">×</button></div>
      <p>${a.ready ? `You are talking to <b>${esc(a.name)}</b>${a.model ? ' · ' + esc(a.model) : ''}.` : 'No AI is connected yet.'}</p>
      <div class="ws-row"><button type="button" class="ws-b primary" data-ws-act="ai">${a.ready ? 'Change it, step by step' : 'Connect an AI'}</button><button type="button" class="ws-b" data-ws-act="guide">Run guided setup</button>${full ? '' : '<button type="button" class="ws-b" data-ws-act="fullpanel">Every AI setting</button>'}</div>
      ${full ? chatSettings() + chatListen() + chatCost() : ''}`;
    if (!force && el.panel._h === html) return;
    const typed = {}, f = document.activeElement && el.panel.contains(document.activeElement) ? document.activeElement.id : '';
    KEEP.forEach(id => { const x = $('#' + id); if (x && el.panel._p === C.draftProv) typed[id] = x.value; });
    el.panel._h = html; el.panel._p = C.draftProv; el.panel.innerHTML = html;
    if (!force) KEEP.forEach(id => { const x = $('#' + id); if (x && typed[id] != null) x.value = typed[id]; });
    if (f && $('#' + f)) $('#' + f).focus();
  }

  // ---------------------------------------------------------------- putting it on the page
  function mount(host) {
    host.innerHTML = `
      <div id="ws-panel" role="dialog" aria-label="Your AI" hidden></div>
      <div id="ws-log" tabindex="0" role="region" aria-label="Conversation"><div id="ws-rows"><section id="ws-guide" aria-label="Guided setup" hidden></section></div>
        <div id="ws-empty" hidden></div><div id="ws-busy" hidden></div></div>
      <div id="ws-foot">
        <button type="button" id="ws-jump" hidden><span>Jump to latest</span> <span aria-hidden="true">↓</span></button>
        <div id="ws-tray"></div>
        <div id="ws-comp">
          <div id="ws-ctx" hidden><button type="button" id="ws-ctxb" class="ws-ctxb"><span aria-hidden="true">♪ </span><span id="ws-ctxt"><span></span><span></span></span> <span id="ws-ctxs" role="img"></span> <small id="ws-ctxx"></small></button>
            <button type="button" class="ws-b" data-ws-act="moment">Ask about this moment</button><button type="button" class="ws-b" data-ws-act="fix">Send to fix</button></div>
          <div id="ws-slash" role="listbox" aria-label="Commands" hidden></div>
          <div class="ws-box"><label class="sr" for="ctext">Your message</label>
            <textarea id="ctext" rows="1" role="combobox" aria-autocomplete="list" aria-controls="ws-slash" aria-expanded="false" spellcheck="true"></textarea>
            <div class="ws-boxbar"><div class="ws-att"><button type="button" class="ws-b" id="ws-attach" aria-expanded="false" aria-controls="ws-attmenu">Attach</button>
                <div id="ws-attmenu" class="ws-pop" hidden><button type="button" data-ws-att="files">Audio files or a set…</button><button type="button" data-ws-att="set">The path of a set…</button><button type="button" data-ws-att="folder">The path of a folder…</button></div></div>
              <button type="button" class="ws-b" id="cvoice" aria-pressed="false" title="Talk instead of typing">Voice</button><button type="button" class="ws-b ws-opt" id="cspeak" aria-pressed="false" title="Read the answers aloud">Read aloud</button>
              <span class="ws-gap"></span><button type="button" class="ws-b" id="cstop" hidden>Stop</button><button type="button" class="ws-b primary" id="csend" disabled>Send</button></div></div>
          <input type="file" id="ws-file" multiple hidden tabindex="-1" aria-hidden="true">
        </div>
      </div>
      <div id="ws-drop" hidden>Drop audio, a folder or a set here</div>`;
    const q = s => host.querySelector(s);
    el = {host, panel: q('#ws-panel'), log: q('#ws-log'), rows: q('#ws-rows'), guide: q('#ws-guide'), empty: q('#ws-empty'), busy: q('#ws-busy'), jump: q('#ws-jump'), tray: q('#ws-tray'),
      ctx: q('#ws-ctx'), ctxB: q('#ws-ctxb'), ctxT: q('#ws-ctxt'), ctxS: q('#ws-ctxs'), ctxX: q('#ws-ctxx'), slash: q('#ws-slash'), ta: q('#ctext'), send: q('#csend'), stop: q('#cstop'),
      voice: q('#cvoice'), speak: q('#cspeak'), file: q('#ws-file'), drop: q('#ws-drop'), att: q('#ws-attmenu'), attB: q('#ws-attach')};
    el.ready = document.createElement('p'); el.ready.id = 'ws-ready'; el.ready.hidden = true; el.rows.append(el.ready);
    const d = C.draft || LS.get(DRAFT, ''); C.draft = typeof d === 'string' ? d : ''; el.ta.value = C.draft;

    el.log.addEventListener('scroll', onScroll, {passive: true});
    if (window.ResizeObserver) { const ro = new ResizeObserver(() => { if (R.follow) pin(); }); ro.observe(el.rows); ro.observe(el.log); }
    window.addEventListener('resize', () => syncBox());
    el.jump.addEventListener('click', () => { toLatest(); el.ta.focus(); });
    el.ta.addEventListener('input', () => { el.noSlash = false; C.draft = el.ta.value; LS.set(DRAFT, C.draft); grow(el.ta); drawSlash(); syncBox(); drawTray(); });
    el.ta.addEventListener('keydown', onKey);
    el.ta.addEventListener('blur', () => setTimeout(closeSlash, 150));
    el.send.addEventListener('click', () => { send(el.ta.value); el.ta.focus(); });
    el.stop.addEventListener('click', () => { stop(); el.ta.focus(); });
    el.slash.addEventListener('pointerdown', e => { const o = e.target.closest('[data-ws-slash]'); if (!o) return; e.preventDefault(); const c = SLASH.find(x => x.id === o.dataset.wsSlash); setDraft(''); closeSlash(); runSlash(c); });
    $('#ws-new').addEventListener('click', newChat);
    $('#ws-ai').addEventListener('click', () => openPanel(!C.open));
    el.ctxB.addEventListener('click', () => { WS.prefs.ctx = !WS.prefs.ctx; WS.save(); drawNow(); });
    const attOpen = on => { el.att.hidden = !on; el.attB.setAttribute('aria-expanded', String(on)); if (on) { el.att.querySelectorAll('[data-ws-att="set"],[data-ws-att="folder"]').forEach(b => { b.hidden = !!(S.state && S.state.chooser === false); }); el.att.querySelector('button').focus(); } };
    el.attB.addEventListener('click', () => attOpen(el.att.hidden));
    el.att.addEventListener('click', async e => {
      const b = e.target.closest('[data-ws-att]'); if (!b) return; attOpen(false);
      if (b.dataset.wsAtt === 'files') { el.file.click(); return; }
      try { const r = await post('/api/pick', {kind: b.dataset.wsAtt}); if (r && r.path) { setDraft((el.ta.value + ` "${r.path}"`).trim()); el.ta.focus(); } } catch (err) { fail(err); }
    });
    el.file.addEventListener('change', () => { const f = [...el.file.files]; el.file.value = ''; drop({files: f, paths: []}); });
    document.addEventListener('click', e => { if (!el.att.hidden && !e.target.closest('.ws-att')) attOpen(false); });
    host.addEventListener('keydown', e => {
      if (e.key !== 'Escape') return;
      if (!el.att.hidden) { e.stopPropagation(); attOpen(false); el.attB.focus(); }
      else if (C.open) { e.stopPropagation(); openPanel(false); }
      else if (R.editing) { e.stopPropagation(); endEdit(); }
      else if (e.target !== el.ta && store.busy && !e.target.closest('input, textarea, select')) stop();
    });
    host.addEventListener('click', onClick);
    host.addEventListener('input', e => { if (e.target.id === 'ws-again') { R.editText = e.target.value; grow(e.target); } });
    host.addEventListener('keydown', e => { if (e.target.id === 'ws-again' && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); resend(); } });
    let depth = 0;
    const files = e => R.shown && HX.chatDrop.hasFileDrag(e.dataTransfer), hide = () => { depth = 0; el.drop.hidden = true; };
    host.addEventListener('dragenter', e => { if (files(e)) { e.preventDefault(); depth++; el.drop.hidden = false; } });
    host.addEventListener('dragover', e => { if (files(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
    host.addEventListener('dragleave', () => { if (--depth <= 0) hide(); });
    host.addEventListener('drop', e => { if (!files(e)) return; e.preventDefault(); hide(); HX.chatDrop.extractDropped(e.dataTransfer).then(drop).catch(fail); });
    host.addEventListener('paste', e => { const f = e.clipboardData && e.clipboardData.files; if (f && f.length) { e.preventDefault(); drop({files: [...f], paths: []}); } });
    document.addEventListener('visibilitychange', () => { if (!document.hidden) sync(false).catch(() => {}); });
    HX.chat.subscribe(onStore);
    sync(true).catch(() => {}).then(poll);
    grow(el.ta); syncBox(); drawNow(); drawTop();
  }
  function endEdit() { const id = R.editing; R.editing = ''; R.editText = ''; const row = R.rows.get(id); if (row) row.innerHTML = ''; later([id]); el.ta.focus(); }
  async function resend() {
    const id = R.editing, it = store.items[store.byId[id]], v = ($('#ws-again') || {}).value; if (!it || !String(v || '').trim()) return;
    const heard = heardWith(it.text);
    try { await HX.chat.queueOp('resend', undefined, v.trim() + (heard ? `\n\n[Listening: ${heard}]` : '')); R.editing = ''; R.editText = ''; toLatest(); later(); el.ta.focus(); } catch (e) { fail(e); }
  }
  async function copy(b, text) {
    try { await navigator.clipboard.writeText(text); const was = b.textContent; b.textContent = 'Copied'; say('Copied.'); setTimeout(() => { b.textContent = was; }, 1400); }
    catch (_) { showMsg('The browser did not allow copying. Select the text and copy it yourself.', 'hint'); }
  }
  function onClick(e) {
    const b = e.target.closest('button'); if (!b) return;
    const d = b.dataset, row = b.closest('.ws-r'), it = row && store.items[store.byId[row.dataset.id]];
    if (d.wsSay) { send(d.wsSay, {chip: true}); return; }
    if (d.wsCopycode != null) { copy(b, b.closest('.ws-code').querySelector('pre').textContent); return; }
    if (d.wsOrder) { const L = WS.listening(), id = b.closest('[data-order]').dataset.order; if (d.wsOrder === 'play') L.playOrder(id); else { L.hideOrder(id); el.ta.focus(); } return; }
    const a = d.wsAct; if (!a) return;
    if (a === 'copy' && it) copy(b, it.kind === 'user' ? words(it.text) : it.text || '');
    else if (a === 'edit' && it) { R.editing = it.id; R.editText = ''; later([it.id]); }
    else if (a === 'noedit') endEdit();
    else if (a === 'resend') resend();
    else if (a === 'again') { const u = store.items[store.byId[lastUser]]; if (u && !store.busy) HX.chat.queueOp('resend', undefined, u.text).then(toLatest, fail); }
    else if (a === 'closepanel') openPanel(false);
    else if (a === 'fullpanel') { R.full = true; drawPanel(true); const s = $('#cprov'); if (s) s.focus(); }
    else if (a === 'song') WS.listening().addSong();
    else if (a === 'can') { if (window.openWhatItCanDo) window.openWhatItCanDo(); }
    else if (a === 'ai' || a === 'guide') { C.open = false; drawPanel(); if (WS.guide) WS.guide.start(a === 'ai' ? 'ai' : ''); }
    else if (a === 'moment') {
      const n = nowLine(); if (!n) return;
      WS.prefs.ctx = true; WS.save(); drawNow();
      if (!el.ta.value.trim()) { setDraft(`What do you notice at ${clock(n.t)}, and would you change anything?`); el.ta.focus(); el.ta.select(); } else el.ta.focus();
    }
    else if (a === 'fix') { const L = WS.listening(), n = nowLine(); if (L && n) { try { L.openSendJob({kind: 'fix', note: el.ta.value.trim(), t: n.t}); } catch (err) { fail(err); } } }
  }

  WS.attach({
    mount, sync, drop, send, later,
    guideHost: () => el.guide,
    ai, store,
    loaded: () => !!R.loaded,
    toLatest, reveal,
    redraw() { later([]); },
    focus() { if (el.ta) el.ta.focus(); },
    setMode() { R.open.clear(); if (el.rows) el.rows.querySelectorAll('details').forEach(d => { d._h = null; }); later(); if (WS.guide) WS.guide.draw(); },
    shown(on) {
      R.shown = !!on; if (!el.rows) return;
      if (on) { later([]); sync(false).catch(() => {}); requestAnimationFrame(() => { if (R.follow) pin(); grow(el.ta); }); }
    },
    nowChanged() { drawNow(); },
  });
})();
