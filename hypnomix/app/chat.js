// The Assistant tab (served at /chat.js; uses the page's own helpers: $, esc, get, post, S, render).
const C = {
  items: [], total: 0, rev: 0, run: '', busy: false, pending: null, settings: null, open: false, models: [],
  draft: '', usage: null, lopen: false, lmodels: [], draftProv: null, listening: false,
  queue: [], queueHeld: false, jobs: [], es: null, esBroken: false, editQueueId: '', editResend: false,
  showThinking: (() => { try { return localStorage.getItem('hx.chat.showThinking') === '1'; } catch (_) { return false; } })(),
};

// The app without HypnoDAW shows the chat in its workspace (workspace.js, workchat.js). This file keeps what both use there: the
// settings, the questions and what their buttons do. Reading, streaming, the message box and dropped files are the workspace's.
const CHAT_WS = typeof DAW_MODE !== 'undefined' && !DAW_MODE;

(function () {   // the tab's own look, on top of the page's styles (calm hierarchy, single accent, no moving backgrounds)
  const st = document.createElement('style');
  st.textContent = `#chatlog{display:flex;flex-direction:column;gap:8px;margin:14px 0;max-height:60vh;overflow:auto}
  .msg{padding:10px 12px;border-radius:10px;max-width:85%;line-height:1.45;white-space:normal;overflow-wrap:anywhere;word-break:break-word;min-width:0}
  .msg.me{align-self:flex-end;background:var(--card);border:1px solid var(--line)}
  .msg.ai{align-self:flex-start;border:1px solid var(--line);border-left:3px solid var(--accent,#8578de)}
  .msg.err{border:1px solid var(--hi);color:var(--hi)}
  .msg.replaced{opacity:.48;text-decoration:line-through}
  .msg pre,.ask pre{white-space:pre-wrap;word-break:break-all;overflow-x:auto}.msg code{overflow-wrap:anywhere;word-break:break-all}.act{color:var(--mute);font-size:.9em;overflow-wrap:anywhere}
  .c-actions{display:flex;gap:6px;margin-top:6px;opacity:.8}.c-actions button{font-size:.82em;padding:2px 7px}
  .c-think{border:1px solid var(--line);border-radius:8px;padding:6px 10px;font-size:.88em;color:var(--mute);background:var(--card)}
  .c-think summary{cursor:pointer}.c-think pre{margin:6px 0 0;white-space:pre-wrap;font:inherit;color:var(--ink)}
  .c-tool{border:1px solid var(--line);border-radius:8px;padding:5px 10px;font-size:.86em;display:flex;flex-direction:column;gap:4px;background:var(--card)}
  .c-tool-top{display:flex;align-items:center;gap:8px}.c-tool-ms{margin-left:auto;color:var(--mute);font-family:monospace;font-size:.85em}
  .c-card{border:1px solid var(--accent,#8578de);border-radius:10px;padding:10px 12px;background:var(--card);display:flex;flex-direction:column;gap:8px}
  .c-card.closed{border-color:var(--line);opacity:.86}
  .c-card-h{display:flex;justify-content:space-between;align-items:center;gap:8px}
  .c-opt-list{display:flex;flex-direction:column;gap:6px}.c-opt{text-align:left;padding:7px 10px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--ink)}
  .c-opt.rec{border-color:var(--accent,#8578de)}.c-opt small{display:block;color:var(--mute);margin-top:2px}
  .c-jobs,.c-queue{display:flex;flex-direction:column;gap:6px;margin:8px 0}
  .c-job-chip,.c-q-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);font-size:.9em}
  .c-q-row{border-style:dashed}
  .c-bar{height:6px;border-radius:99px;background:var(--line);overflow:hidden}.c-bar i{display:block;height:100%;background:var(--accent,#8578de)}
  #ctext{width:100%;box-sizing:border-box;font:inherit}
  #ckey,#clkey{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink);flex:1;min-width:200px}
  #cbudget{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink)}
  #cvoice.listening{background:var(--hi,#e05a54);color:#fff;border-color:var(--hi,#e05a54)}
  #cspeak.on{border-color:var(--accent,#f5a623);color:var(--accent,#f5a623)}
  .c-voice-hl{outline:2px solid var(--accent,#8578de)!important;outline-offset:2px}
  #cdropOverlay{position:fixed;inset:12px;z-index:80;display:flex;align-items:center;justify-content:center;border:2px dashed var(--accent,#8578de);border-radius:12px;background:rgba(18,21,28,.85);color:#fff;pointer-events:none;font-weight:600}
  #cdropOverlay[hidden]{display:none}
  .c-file-meta{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}
  .c-pill{font-size:.82em;padding:1px 7px;border-radius:99px;border:1px solid var(--line);color:var(--mute)}
  .c-pill.listener{border-color:var(--accent,#8578de);color:var(--ink);font-weight:600}`;
  document.head.appendChild(st);
})();

function chatCloseStream() {
  if (C.es) { try { C.es.close(); } catch (_) {} C.es = null; }
}

function chatOpenStream() {
  if (CHAT_WS || C.es || C.esBroken || typeof EventSource !== 'function') return;
  try {
    const es = new EventSource('/api/chat/stream?since=' + C.total + '&rev=' + C.rev);
    C.es = es;
    es.onmessage = (ev) => {
      try {
        const d = JSON.parse(ev.data);
        chatApplyDelta(d, false);
        if (d && d.idle) { chatCloseStream(); chatPoll(false).catch(() => {}); }
      } catch (_) {}
    };
    es.onerror = () => {
      chatCloseStream();
      C.esBroken = true;
      setTimeout(() => { C.esBroken = false; }, 5000);
    };
  } catch (_) { chatCloseStream(); }
}

function chatMergeItems(r, full) {
  if (full || (typeof r.total === 'number' && r.total < C.total) || (r.run && C.run && r.run !== C.run)) {
    C.items = []; C.rev = 0; C.total = 0;
  }
  if (r.run) C.run = r.run;
  const byId = Object.create(null);
  C.items.forEach((x, idx) => { if (x && x.id) byId[x.id] = idx; });
  const incoming = (Array.isArray(r.changed) ? r.changed : []).concat(Array.isArray(r.items) ? r.items : []);
  let mutated = false;
  incoming.forEach((it) => {
    if (!it) return;
    if (it.id && byId[it.id] != null) {
      if ((it.rev || 0) >= (C.items[byId[it.id]].rev || 0)) {
        C.items[byId[it.id]] = it;
        mutated = true;
      }
    } else {
      if (it.id) byId[it.id] = C.items.length;
      C.items.push(it);
      mutated = true;
    }
  });
  return mutated;
}

function chatApplyDelta(r, full) {
  if (!r || typeof r !== 'object') return false;
  const mutated = chatMergeItems(r, full);
  if (typeof r.total === 'number') C.total = r.total;
  if (typeof r.rev === 'number') C.rev = Math.max(full ? 0 : C.rev, r.rev);
  if (typeof r.busy === 'boolean') C.busy = r.busy;
  if ('pending' in r) C.pending = r.pending;
  if (r.queue && Array.isArray(r.queue.items)) { C.queue = r.queue.items; C.queueHeld = !!r.queue.held; }
  if (Array.isArray(r.jobs)) C.jobs = r.jobs;
  if (!C.busy) C.stopping = false;
  if (C.busy || C.jobs.length) chatOpenStream(); else chatCloseStream();
  if (mutated && S.view === 'chat') chatDraw(true);
  return mutated;
}

// One request at a time. Two requests in the air asked for the same "since" and both added the same
// new messages, so a reply showed twice (and was read aloud twice). A call made while one is running
// waits for it, then asks again with the count that request left behind.
C.polls = 0; C.pollChain = Promise.resolve();
function chatPoll(full) {
  if (CHAT_WS) return typeof WS !== 'undefined' && WS ? WS.sync(!!full) : Promise.resolve();
  C.polls++;
  const done = () => { C.polls--; };
  const run = C.pollChain.then(() => chatPollOnce(full));
  C.pollChain = run.then(done, done);
  return run;
}

async function chatPollOnce(full) {
  const r = await get('/api/chat/state?since=' + (full ? 0 : C.total) + '&rev=' + (full ? 0 : C.rev), 20000);   // a stalled request gives up, so the next can ask
  if (!r || typeof r !== 'object') return;
  if (!Array.isArray(r.items)) r.items = [];
  if (typeof r.total !== 'number') r.total = full ? r.items.length : C.total + r.items.length;
  const prevBusy = !!C.busy;
  const prevQ = JSON.stringify(C.queue) + '|' + C.queueHeld;
  const prevJ = JSON.stringify(C.jobs);
  const changed = full || r.items.length || (Array.isArray(r.changed) && r.changed.length) || r.busy !== C.busy
    || JSON.stringify(r.pending) !== JSON.stringify(C.pending)
    || JSON.stringify(r.settings) !== JSON.stringify(C.settings) || JSON.stringify(r.usage) !== JSON.stringify(C.usage)
    || JSON.stringify(r.last_turn || null) !== JSON.stringify(C.last_turn || null);
  chatMergeItems(r, full);
  if (!r.busy) C.stopping = false;
  if (!full && r.items.length && window.HXVoice && window.HXVoice.isSpeakEnabled()) {
    const fresh = r.items.filter(x => (x.kind === 'assistant' && !x.live) || x.kind === 'ask');
    if (fresh.length) {
      const last = fresh[fresh.length - 1];
      const spoken = last.kind === 'ask'
        ? ((last.title || 'Proposed change') + '. ' + (last.summary || '') + ' Click Approve to apply.')
        : (last.text || '');
      if (spoken.trim()) window.HXVoice.speak(spoken);
    }
  }
  C.total = r.total; C.rev = typeof r.rev === 'number' ? Math.max(full ? 0 : C.rev, r.rev) : C.rev;
  C.busy = !!r.busy; C.pending = r.pending; C.settings = r.settings; C.usage = r.usage;
  C.last_turn = r.last_turn || null;
  if (r.queue && Array.isArray(r.queue.items)) { C.queue = r.queue.items; C.queueHeld = !!r.queue.held; }
  if (Array.isArray(r.jobs)) C.jobs = r.jobs;
  if (C.busy || C.jobs.length) chatOpenStream(); else chatCloseStream();
  // a card drawn earlier keeps its place: how it ended (approved and done, failed, cancelled, expired) comes from the server
  if (r.asks) C.items.forEach(x => { const a = x.id && r.asks[x.id]; if (a) Object.assign(x, a); });
  const sig = JSON.stringify(r.asks || {}), asked = sig !== C.asksSig; C.asksSig = sig;
  const qjChanged = (JSON.stringify(C.queue) + '|' + C.queueHeld) !== prevQ || JSON.stringify(C.jobs) !== prevJ;
  if (S.view === 'chat' && (changed || asked || qjChanged)) chatDraw(true);    // only when something changed, and what is being typed is kept
  if (prevBusy && !C.busy && !C.pending && !r.queue && Array.isArray(C.queue) && C.queue.length) {
    const nextItem = C.queue.shift();
    const nextText = typeof nextItem === 'string' ? nextItem : (nextItem && nextItem.text);
    if (nextText) post('/api/chat/send', {text: nextText}).then(() => chatPoll()).catch(() => {});
  }
}

function chatFmtMs(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n) || n < 0) return '';
  return n < 1000 ? Math.round(n) + ' ms' : (n / 1000).toFixed(1) + ' s';
}

function chatCardHtml(it) {
  const d = it.data || {}, open = it.state === 'open', cls = 'c-card' + (open ? '' : ' closed');
  const badge = it.state && it.state !== 'open' ? `<span class="note">${esc(it.state)}</span>` : '';
  let body = '';
  if (it.card === 'choices') {
    const opts = (d.options || []).map(o =>
      `<button type="button" class="c-opt${o.recommended ? ' rec' : ''}" data-ccard="${esc(it.id)}" data-cact="choose" data-cval="${esc(o.id)}" data-crev="${esc(it.rev || 0)}" ${open ? '' : 'disabled'}><b>${esc(o.label)}</b>${o.recommended ? ' <span class="note">(Recommended)</span>' : ''}${o.why ? `<small>${esc(o.why)}</small>` : ''}</button>`).join('');
    const other = (open && d.other !== false) ? `<div class="row"><input type="text" data-cother-in="${esc(it.id)}" placeholder="Something else…" style="flex:1"><button type="button" data-cother-go="${esc(it.id)}" data-crev="${esc(it.rev || 0)}">Send</button></div>` : '';
    body = `<div class="c-opt-list">${opts}</div>${other}`;
  } else if (it.card === 'ab') {
    const a = d.a || {}, b = d.b || {};
    const rng = d.range ? ` · ${Math.floor(d.range.from)}s–${Math.floor(d.range.to)}s` : '';
    body = `<div class="note">${esc(d.matched || 'Compare A and B')}${esc(rng)}</div>
      <div class="row"><span><b>A:</b> ${esc(a.label || 'Now')}</span> <span><b>B:</b> ${esc(b.label || 'With fix')}</span></div>`;
  } else if (it.card === 'fixlist') {
    body = (d.rows || []).map((r, i) => `<div class="row"><button type="button" data-ccard="${esc(it.id)}" data-cact="open" data-cval="${esc(r.id)}" data-crev="${esc(it.rev || 0)}" ${open ? '' : 'disabled'}>${i + 1}. ${esc(r.what)}</button> <span class="note">${esc(r.where || '')} ${esc(r.sure || '')}</span></div>`).join('');
  } else if (it.card === 'job') {
    const pct = d.pct == null ? 35 : Math.max(0, Math.min(100, Math.round(Number(d.pct) || 0)));
    body = `<div class="c-bar"><i style="width:${pct}%"></i></div><div class="note">${d.pct == null ? '' : pct + '% · '}${esc(d.note || d.state || '')}</div>`;
  } else if (it.card === 'file' || it.card === 'slices') {
    const extra = it.card === 'slices' && Array.isArray(d.cuts) ? ` · ${d.cuts.length} slices` : '';
    const sr = d.sample_rate ? ` · ${(Number(d.sample_rate) / 1000).toFixed(1).replace(/\.0$/, '')} kHz` : '';
    const pills = [];
    if (d.analysis_state === 'running') pills.push('<span class="c-pill">Measuring loudness &amp; key…</span>');
    else {
      if (d.lufs != null) pills.push(`<span class="c-pill">${Number(d.lufs).toFixed(1)} LUFS</span>`);
      if (d.key) pills.push(`<span class="c-pill">Key: ${esc(d.key)}</span>`);
    }
    if (d.sent_to_listener) pills.push(`<span class="c-pill listener">${esc(d.listener_label || 'sent to Listener')}</span>`);
    else if (d.attachment_id) pills.push('<span class="c-pill">Local only</span>');
    const audioEl = d.url ? `<audio controls preload="none" src="${esc(d.url)}" style="width:100%;height:30px;margin-top:4px"></audio>` : '';
    body = `<div class="note">${esc(d.name || it.title)}${d.seconds != null ? ' · ' + Math.round(d.seconds) + ' s' : ''}${esc(sr)}${esc(extra)}</div>
      ${pills.length ? `<div class="c-file-meta">${pills.join('')}</div>` : ''}${audioEl}`;
  }
  const acts = open ? (it.actions || []).map(a =>
    `<button type="button" class="${a.style === 'primary' ? 'primary' : ''}" data-ccard="${esc(it.id)}" data-cact="${esc(a.id)}" data-crev="${esc(it.rev || 0)}">${esc(a.label)}</button>`).join(' ') : '';
  return `<div class="${cls}"><div class="c-card-h"><b>${esc(it.title || 'Card')}</b>${badge}</div>${body}${it.result ? `<div class="note">${esc(it.result)}</div>` : ''}${acts ? `<div class="row">${acts}</div>` : ''}</div>`;
}

function chatItem(it, lastUserId) {
  if (!it || it.gone) return '';
  const rep = it.replaced ? ' replaced' : '';
  if (it.kind === 'user') {
    const canEdit = !C.busy && !it.replaced && it.id && it.id === lastUserId;
    const editUi = (canEdit && C.editResend)
      ? `<div class="row" style="margin-top:6px"><input type="text" id="cresendIn" value="${esc(it.text)}" style="flex:1"><button type="button" class="primary" id="cresendGo">Resend</button><button type="button" id="cresendNo">Cancel</button></div>`
      : (canEdit ? `<div class="c-actions"><button type="button" id="cresendOpen">Edit & resend</button></div>` : '');
    return `<div class="msg me${rep}">${esc(it.text)}${editUi}</div>`;
  }
  if (it.kind === 'assistant') {
    const live = it.live ? ' <span class="note">●</span>' : '';
    const stopped = it.stopped ? ' <span class="note">(Stopped)</span>' : '';
    const copy = (!it.live && (it.text || '').trim()) ? `<div class="c-actions"><button type="button" data-ccopy="${esc(it.id || '')}">Copy</button></div>` : '';
    return `<div class="msg ai${rep}">${chatMd(it.text || '')}${live}${stopped}${copy}</div>`;
  }
  if (it.kind === 'thinking') {
    const lbl = !it.done ? 'Thinking…' : `Thought for ${Math.max(1, Math.round((Number(it.ms) || 0) / 1000))} s`;
    return `<details class="c-think" data-cthink="1" ${C.showThinking ? 'open' : ''}><summary>${esc(lbl)}</summary><pre>${esc(it.text || (it.done ? 'No reasoning summary.' : 'Working…'))}</pre></details>`;
  }
  if (it.kind === 'tool') {
    const st = it.state || 'ok';
    const ico = st === 'run' ? '⋯' : st === 'ok' ? '✓' : st === 'fail' ? '✗' : '■';
    const ms = it.ms != null && st !== 'run' ? `<span class="c-tool-ms">${esc(chatFmtMs(it.ms))}</span>` : '';
    const det = it.detail ? `<details><summary class="note">Details</summary><div class="note">${esc(it.detail)}</div></details>` : '';
    return `<div class="c-tool"><div class="c-tool-top"><span>${ico}</span><span>${esc(it.label || it.text || it.name || 'Tool')}</span>${ms}</div>${det}</div>`;
  }
  if (it.kind === 'card') return chatCardHtml(it);
  if (it.kind === 'ask' && (it.what === 'daw' || it.what === 'scan' || it.what === 'measure')) {   // DAW mode: a change to the open session, through the engine
    const live = C.pending && C.pending.id === it.id, daw = it.what === 'daw';
    const rows = (it.rows || []).length ? `<table class="rows">${it.rows.map(r => `<tr><td>${esc(r.what)}</td><td>${esc(r.before)}</td><td>→</td><td><b>${esc(r.after)}</b></td></tr>`).join('')}</table>` : '';
    const measure = it.what === 'measure';
    const call = daw ? `<details><summary>The exact call to the engine</summary><pre>${esc(it.tool || '')} ${esc(JSON.stringify(it.arguments || {}, null, 1))}</pre></details>` : measure ? '' : `<pre>${esc(it.text || '')}</pre>`;
    return `<div class="card ask"><b>${esc(it.title || (daw ? it.tool : 'Save the session and scan it') || '')}</b>
      ${it.summary ? `<p class="note">${esc(it.summary)}</p>` : ''}${rows}${call}
      ${live ? `<button class="primary" data-chatok="${esc(it.id)}" data-digest="${esc(it.digest || '')}">Approve</button> <button data-chatno="${esc(it.id)}">Cancel</button>
        <span class="note">Nothing changes until you approve. ${esc(it.undo_text || (daw || measure ? '' : 'Saving writes the session file; the scan itself changes nothing.'))}</span>`
        : `<span class="note">${esc(chatOutcome(it))}</span>`}</div>`;
  }
  if (it.kind === 'ask') {
    const live = C.pending && C.pending.id === it.id, hear = it.what === 'listen', budget = it.what === 'budget', part = it.what === 'part',
      opts = it.options || [], sent = it.answer && it.answer !== 'declined' && it.answer !== 'expired';
    const title = budget ? 'The assistant has used a lot on this message:' : hear ? 'The assistant wants to listen to your song:'
      : part ? 'The assistant wants to make a part for your song:' : 'The assistant wants to run this command:';
    const yes = opts.length ? opts.map(o => `<button class="primary" data-chatchoice="${esc(it.id)}" data-value="${esc(o.value)}">${esc(o.label)}</button>`).join(' ')
      : `<button class="primary" data-chatok="${esc(it.id)}">${budget ? 'Keep going' : hear ? (it.here ? 'Let it listen' : 'Send it') : part ? 'Make it' : 'Run it'}</button>`;
    const help = budget ? 'Each message has a token allowance (in the settings above). Keep going gives it another one.'
      : hear && it.here ? 'The model runs on this computer: nothing leaves it.'
      : hear ? 'Only this song leaves the computer, as a reduced mono copy, and only to the listening service you chose. The cost is an estimate.'
      : part ? 'Made by rule, no AI model: it writes new files only, in the folder shown, and changes nothing of your song or session.'
      : 'If it writes a set, it is a new one next to the original. Save and close the set in Live first.';
    const done = it.answer === 'expired' ? 'Expired unanswered: nothing was ' + (hear ? 'sent.' : budget ? 'continued.' : part ? 'made.' : 'run.')
      : budget ? (sent ? 'You said keep going.' : 'Stopped.') : sent ? (hear ? (it.here ? 'You let it listen.' : 'You sent it.') : part ? 'You made it.' : 'You ran it.') : (hear ? 'Not sent.' : part ? 'Not made.' : 'Not run.');
    const all = it.summary ? `<p class="note">${esc(it.summary)}</p><details><summary>Details: the file, the question, ${it.here ? 'the model' : 'the service, the cost'}</summary><pre>${esc(it.text)}</pre></details>` : `<pre>${esc(it.text)}</pre>`;
    return `<div class="card ask"><b>${it.title ? esc(it.title) : title}</b>${all}
      ${live ? `${yes} <button data-chatno="${esc(it.id)}">${budget ? 'Stop here' : "Don't"}</button> <span class="note">${help}</span>`
        : `<span class="note">${done}</span>`}</div>`;
  }
  if (it.again) return `<div class="act">${esc(it.text)} <button data-cagain="${esc(it.again)}" ${C.busy ? 'disabled' : ''}>Listen again</button></div>`;
  if (it.kind === 'error') return `<div class="msg err">${esc(it.text)} <button type="button" data-report="chat">Report this</button></div>`;
  return `<div class="act">${esc(it.text)}</div>`;
}

// how a card ended, in words: the real outcome, not only "approved" or "cancelled"
function chatOutcome(it) {
  const a = it.answer;
  if (a === 'sending') return 'Approved · sending it to the engine…';
  if (a === 'ran') return it.what === 'daw' ? 'Approved · applied in the engine' + (it.now ? ' · reads back: ' + it.now : '') : it.what === 'measure' ? 'Measured · ' + (it.now || '') : 'Approved · done';
  if (a === 'failed') return 'Approved, but the engine said: ' + (it.error || 'it failed') + (/may or may not/.test(it.error || '') ? '' : ' · nothing changed');
  if (a === 'declined') return 'Cancelled · nothing changed';
  if (a === 'expired') return 'Expired unanswered · nothing changed';
  return 'Not waiting any more';
}

// a small, safe subset of markdown: code, bold, line breaks, bullet lines
function chatMd(t) {
  let h = esc(t);
  h = h.replace(/```([\s\S]*?)```/g, (m, c) => `<pre>${c.replace(/^\w*\n/, '')}</pre>`);
  h = h.replace(/`([^`\n]+)`/g, '<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>');
  h = h.split('\n').map(l => /^\s*#{1,6} /.test(l) ? '<b>' + l.replace(/^\s*#{1,6} /, '') + '</b>'      // headings: bold lines
    : /^\s*(-{3,}|\*{3,})\s*$/.test(l) ? '' : /^\s*[-*] /.test(l) ? '• ' + l.replace(/^\s*[-*] /, '') : l).join('<br>');
  return h.replace(/<br>(<pre>)/g, '$1').replace(/(<\/pre>)<br>/g, '$1');
}

function chatSettings() {
  const st = C.settings; if (!st || !Array.isArray(st.providers) || !st.providers.length) return '';
  const pid = C.draftProv || st.provider;
  const p = st.providers.find(x => x.id === pid) || st.providers[0];
  const opts = st.providers.map(x => `<option value="${esc(x.id)}" ${x.id === p.id ? 'selected' : ''}>${esc(x.label)}</option>`).join('');
  const needsBase = p.id === 'custom' || p.id === 'ollama';
  const isCli = p.id === 'cli';
  const clis = (Array.isArray(st.clis) ? st.clis : []).filter(c => c && typeof c === 'object');
  const dm = p.default_model || '', models = (dm ? [dm] : []).concat((C.models || []).filter(m => m !== dm));
  const cliOpts = clis.map(c => `<option value="${esc(c.id)}" ${c.id === p.model ? 'selected' : ''}>${esc(c.name)} (${esc(c.executable)}) — ${c.available ? 'detected' : 'not found'}</option>`).join('');
  const curCli = clis.find(c => c.id === p.model);
  return `<div class="card"><div class="row"><label for="cprov">AI provider</label><select id="cprov">${opts}</select></div>
    ${isCli ? '<div class="row note">No API key needed: uses your existing CLI subscription login. HypnoMix never reads or stores CLI credentials.</div>'
      : p.no_key ? '<div class="row note">No key needed: Ollama runs models on this computer (ollama.com).</div>' :
      `<div class="row"><label for="ckey">API key</label><input type="password" id="ckey" placeholder="${p.key_hint ? 'saved (' + esc(p.key_hint) + '): paste to replace' : 'paste your key'}" autocomplete="off">
      ${p.key_hint ? '<button id="cforget">Forget key</button>' : ''}</div>
      <div class="row note">${p.keys_at ? 'Get a key at ' + esc(p.keys_at) + '. ' : ''}Kept on this computer only, and sent only to ${esc(p.label)}.${st.listen && st.listen.provider ? '' : ' Your audio never leaves this computer.'}</div>`}
    ${needsBase ? `<div class="row"><label for="cbase">Address</label><input type="text" id="cbase" value="${esc(p.base_url)}" placeholder="https://…/v1"></div>` : ''}
    ${isCli ? `<div class="row"><label for="cmodel">Installed CLI</label><select id="cmodel">${cliOpts}</select></div>
      <div class="row note">${curCli && curCli.available ? 'Found at <code>' + esc(curCli.path) + '</code>.' : 'Not detected on PATH. Install it and sign in once in a terminal, then reload.'}</div>`
      : `<div class="row"><label for="cmodel">Model</label><input type="text" id="cmodel" list="cmodels" value="${esc(p.model)}" placeholder="choose with List models">
      <datalist id="cmodels">${models.map(m => `<option value="${esc(m)}"${m === dm ? ' label="' + esc(m) + ' (suggested)"' : ''}>`).join('')}</datalist><button id="clist">List models</button></div>
    ${dm ? `<div class="row note">${p.model === dm ? esc(dm) + ' is the suggested default model.' : 'Suggested default: <b>' + esc(dm) + '</b>.'} You can overwrite it, use List models, or type any model name.</div>` : ''}`}
    <div class="row"><label for="cautonomy">Permissions</label><select id="cautonomy">${(st.autonomy_modes || [
      {id: 'ask_all', label: 'Ask before every change'},
      {id: 'ask_destructive', label: 'Change freely, ask before deleting'},
      {id: 'never_ask', label: 'Never ask (DAW edits)'}
    ]).map(m => `<option value="${esc(m.id)}" ${(st.autonomy || 'ask_all') === m.id ? 'selected' : ''}>${esc(m.label)}</option>`).join('')}</select></div>
    <div class="row"><label for="cbudget">Ask me before one message uses more than</label><input type="number" id="cbudget" min="50000" step="50000" value="${esc(st.budget_tokens == null ? '' : st.budget_tokens)}" style="width:9em"> <span>input tokens</span></div>
    <div class="row note">Each step re-reads the conversation, so a long message adds up. Past this it stops and asks "keep going?" (default ${(st.budget_default || 400000).toLocaleString('en-US')}).</div>
    ${C.notice ? `<div class="row note"><b>${esc(C.notice)}</b></div>` : ''}
    <div class="row"><button class="primary" id="csave">Save</button> <span class="note" id="csaved"></span></div></div>`;
}

// The Listener: a second model, with its own key, that hears a bounce for notes by ear. The chat model above can be
// anything; the listener is a Google model (directly, or through OpenRouter). Off until chosen; each listen asks first.
function chatListen() {
  const L = C.settings && C.settings.listen; if (!L || !Array.isArray(L.options)) return '';
  const cur = L.options.find(o => o.id === L.provider);
  if (cur && !Array.isArray(cur.picks)) cur.picks = [];
  if (cur && typeof cur.key_hint !== 'string') cur.key_hint = '';
  if (!C.lopen && (!cur || cur.has_key)) return `<p class="note">Listener: ${cur ? esc(cur.label) + ' · ' + esc(cur.model)
    : 'off (your audio stays on this computer)'} <button id="clopen">${cur ? 'Listener settings' : 'Set up a listener'}</button></p>`;
  const opts = [`<option value="" ${cur ? '' : 'selected'}>Off (audio stays on this computer)</option>`]
    .concat(L.options.map(o => `<option value="${esc(o.id)}" ${cur && cur.id === o.id ? 'selected' : ''}>${esc(o.label)}</option>`)).join('');
  const models = cur ? [...cur.picks.map(x => x.id), ...(C.lmodels || []).filter(m => !cur.picks.some(x => x.id === m))] : [];
  return `<div class="card"><h3 style="margin-top:0">Listener: a Google model that hears your songs</h3>
    <p class="note">The assistant above talks and runs HypnoMix; the listener only listens. Use the model that is best at each.</p>
    <div class="row"><label for="clisten">Service</label><select id="clisten">${opts}</select></div>
    ${cur ? `<div class="row"><label for="clkey">${esc(cur.label)} key</label><input type="password" id="clkey" autocomplete="off"
        placeholder="${cur.key_hint ? (cur.key_hint.startsWith('from ') ? esc(cur.key_hint) + ': paste to save one here' : 'saved (' + esc(cur.key_hint) + '): paste to replace') : 'paste your key'}">
        ${cur.key_hint && !cur.key_hint.startsWith('from ') ? '<button id="clforget">Forget key</button>' : ''}</div>
      <div class="row note">Get one at ${esc(cur.keys_at)}${cur.id === 'gemini' ? ' (free tier available; on the free tier Google may use what you send to improve its models, the paid tier does not)' : ''}.
        Kept on this computer only, and sent only to ${esc(cur.label)}.</div>
      <div class="row"><label for="clmodel">Model</label><input type="text" id="clmodel" list="clmodels" value="${esc(cur.model)}">
        <datalist id="clmodels">${models.map(m => `<option value="${esc(m)}">`).join('')}</datalist><button id="cllist">List models</button></div>
      <ul class="note" style="margin:4px 0 8px;padding-left:18px">${cur.picks.map(x => `<li><b>${esc(x.id)}</b>: ${esc(x.note)}</li>`).join('')}
        ${C.lmodels.length ? `<li>${C.lmodels.length} models on this key take audio: pick any in the Model box.</li>` : ''}</ul>
      <div class="row note">The assistant asks before each listen and shows the song, its length and rough cost. Only a reduced mono copy is sent.</div>` : ''}
    <div class="row"><button class="primary" id="clsave">Save</button> <span class="note" id="clsaved"></span></div></div>`;
}

function chatCost() {
  const u = C.usage; if (!u || !u.calls) return '';
  const num = v => Number(v) || 0;
  const k = n => n >= 10000 ? Math.round(n / 1000) + 'k' : n >= 1000 ? (n / 1000).toFixed(1) + 'k' : String(n);
  const calls = num(u.calls), read = num(u.input) + num(u.cache_write) + num(u.cache_read);
  const cost = esc(u.cost_text || '');    // worded by the server (chat.py cost_text): by the provider this conversation is with, listening apart
  return `<p class="note" id="ccost">This conversation: ${calls} call${calls === 1 ? '' : 's'} · ${k(read)} tokens read`
    + (num(u.cache_read) ? ` (${k(num(u.cache_read))} from cache, cheaper)` : '') + ` · ${k(num(u.output))} written · ${cost}</p>`;
}

function chatView() {
  const st = C.settings, p = st && ((st.providers || []).find(x => x.id === st.provider));
  const ready = p && (p.no_key || p.key_hint) && p.model;
  const lt = C.last_turn && C.last_turn.count > 0 && !C.last_turn.undone ? C.last_turn : null;
  const ltHtml = lt ? `<div class="card" id="clastturn" style="padding:8px 12px;margin:8px 0">
    <div class="row" style="justify-content:space-between;align-items:center">
      <span><b>Last turn</b> · ${lt.count} change${lt.count === 1 ? '' : 's'}</span>
      <button id="cundoturn" ${lt.user_edited_since ? 'disabled title="You edited the session by hand since — use normal Undo"' : ''}>${lt.user_edited_since ? 'Edited by hand since (use ⌘Z)' : '↶ Undo this turn'}</button>
    </div></div>` : '';
  const jobsHtml = (C.jobs && C.jobs.length) ? `<div class="c-jobs">${C.jobs.map(j =>
    `<div class="c-job-chip"><b>${esc(j.label)}</b>${j.pct != null ? ' ' + Math.round(j.pct) + '%' : ''}${j.state === 'paused' ? ' (paused)' : ''}
      ${j.pausable ? `<button type="button" data-cjob="${esc(j.id)}" data-cjact="${j.state === 'paused' ? 'resume' : 'pause'}">${j.state === 'paused' ? 'Go on' : 'Pause'}</button>` : ''}
      <button type="button" data-cjob="${esc(j.id)}" data-cjact="cancel">Cancel</button></div>`).join('')}</div>` : '';
  const qHtml = (C.queue && C.queue.length) ? `<div class="c-queue">${C.queueHeld ? '<div class="note">Queued messages held after stop. <button type="button" id="cqclear">Clear queue</button></div>' : ''}${C.queue.map((qm, i) => {
    const qid = typeof qm === 'string' ? '' : (qm.id || ''), txt = typeof qm === 'string' ? qm : (qm.text || '');
    if (qid && C.editQueueId === qid) {
      return `<div class="c-q-row"><input type="text" id="cqeditIn" value="${esc(txt)}" style="flex:1"><button type="button" class="primary" data-cqsave="${esc(qid)}">Save</button><button type="button" id="cqeditNo">Cancel</button></div>`;
    }
    return `<div class="c-q-row"><b>Queued:</b> <span style="flex:1">${esc(txt)}</span>
      ${qid ? `<button type="button" data-cqnow="${esc(qid)}">Send now</button><button type="button" data-cqedit="${esc(qid)}">Edit</button>` : ''}
      <button type="button" data-cqun="${qid || i}">×</button></div>`;
  }).join('')}</div>` : '';
  let lastUserId = '';
  for (let i = C.items.length - 1; i >= 0; i--) {
    if (C.items[i] && C.items[i].kind === 'user' && !C.items[i].replaced && !C.items[i].gone) { lastUserId = C.items[i].id || ''; break; }
  }
  return `<h1>Assistant</h1>
  <p class="sub">Say what you want in plain words: explain a problem, make a part, fix, mix or master. An AI does the work with HypnoMix's own tools. Bring a key from the AI service you like, or use an AI you already have.
  It reads HypnoMix's reports${st && st.listen && st.listen.provider ? ', listens to a song only when you click Send it,' : ', never your audio,'} and anything that changes a set waits for your click.</p>
  ${!ready || C.open ? chatSettings() : `<p class="note">${esc(p.label)} · ${esc(p.model)}${p.model === p.default_model ? ' (default)' : ''} <button id="copen">Settings</button> <button id="creset">New conversation</button> <button type="button" id="cthinktog">${C.showThinking ? 'Hide thinking' : 'Show thinking'}</button></p>`}
  ${chatListen()}
  ${chatCost()}
  <div id="chatlog" aria-live="polite">${C.items.map(it => chatItem(it, lastUserId)).join('') ||
    '<p class="note">Try: "Do a first pass on my song" (attach the set below), "Make a bass line for the chorus", "What does the review say about the vocals?", "Mix this folder of tracks" or "Master my song".</p>'}
    ${ltHtml}
    ${C.busy && !C.pending ? '<div class="act"><span class="spin"></span>working…</div>' : ''}</div>
  ${jobsHtml}${qHtml}
  <div class="card"><textarea id="ctext" rows="3" placeholder="${C.listening ? 'Listening… speak now' : ready ? (C.busy ? 'Type to queue your next message (↑ or Esc recalls it)…' : 'Ask, speak with Voice, or type /new, /stop, /thinking…') : 'Add a key and a model above first'}">${esc(C.draft)}</textarea>
    <div class="row"><button class="primary" id="csend" ${ready ? '' : 'disabled'}>${C.busy ? 'Queue' : 'Send'}</button>
      <button type="button" id="cvoice" class="${C.listening ? 'listening' : ''}" aria-pressed="${C.listening ? 'true' : 'false'}" title="Talk to the AI Assistant (${typeof window !== 'undefined' && window.HXVoice && window.HXVoice.getHotkeyLabel ? window.HXVoice.getHotkeyLabel() : '⌥⇧V'})">${C.listening ? '● Listening… (click to send)' : '🎤 Voice (' + (typeof window !== 'undefined' && window.HXVoice && window.HXVoice.getHotkeyLabel ? window.HXVoice.getHotkeyLabel() : '⌥⇧V') + ')'}</button>
      <button type="button" id="cspeak" class="${typeof window !== 'undefined' && window.HXVoice && window.HXVoice.isSpeakEnabled() ? 'on' : ''}" aria-pressed="${typeof window !== 'undefined' && window.HXVoice && window.HXVoice.isSpeakEnabled() ? 'true' : 'false'}" title="Read Assistant replies aloud">${typeof window !== 'undefined' && window.HXVoice && window.HXVoice.isSpeakEnabled() ? '🔊 Replies aloud: On' : '🔇 Replies aloud: Off'}</button>
      ${S.state && S.state.chooser === false ? '' : '<button data-cpick="set">Attach a set…</button><button data-cpick="folder">Attach a folder…</button><button data-cpick="audio">Attach audio…</button>'}
      ${C.busy ? `<button id="cstop" ${C.stopping ? 'disabled' : ''}>${C.stopping ? 'Stopping…' : 'Stop'}</button>` : ''}</div>
    <p class="note" style="margin:6px 0 0">Drag and drop audio files (.wav, .aiff, .flac, .mp3, .m4a, .ogg), a folder, or a set anywhere here, or paste a file.</p></div>
  <div id="cdropOverlay" hidden>Drop audio files, a folder, or a set into chat</div>`;
}

function chatDraw() {
  if (S.view !== 'chat') return;      // a late reply must not draw over another tab
  if (CHAT_WS) { if (typeof WS !== 'undefined' && WS) WS.redraw(); return; }
  const keep = arguments[0] === true;   // a redraw the page made on its own (new reply, status change), not one the person asked for
  const t = $('#ctext'); if (t) C.draft = t.value;
  const focus = document.activeElement && document.activeElement.id;
  const m = $('#main'); if (!m) return;
  const prevLog = $('#chatlog');
  const wasNearBottom = !prevLog || (prevLog.scrollHeight - prevLog.scrollTop - prevLog.clientHeight) < 48;
  const prevScrollTop = prevLog ? prevLog.scrollTop : 0;
  // On the page's own redraw, a key or model name being typed in the settings stays, and so does the caret.
  const typed = {}, caret = {};
  if (keep) ['ckey', 'cmodel', 'cbase', 'cbudget', 'clkey', 'clmodel', 'cqeditIn', 'cresendIn'].forEach(id => { const el = $('#' + id); if (el) typed[id] = el.value; });
  const fe = focus && $('#' + focus);
  if (fe) { try { if (typeof fe.selectionStart === 'number') { caret.a = fe.selectionStart; caret.b = fe.selectionEnd; caret.top = fe.scrollTop; } } catch (e) {} }
  m.innerHTML = chatView();
  Object.keys(typed).forEach(id => { const el = $('#' + id); if (el && el.value !== typed[id]) el.value = typed[id]; });
  const log = $('#chatlog');
  if (log) log.scrollTop = wasNearBottom ? log.scrollHeight : prevScrollTop;
  const now = focus && $('#' + focus);
  if (now) {
    now.focus();
    if (caret.a != null) { try { now.setSelectionRange(Math.min(caret.a, now.value.length), Math.min(caret.b, now.value.length)); now.scrollTop = caret.top; } catch (e) {} }
  }
}

async function chatSaveListener() {
  const body = {listen_provider: $('#clisten').value};
  if ($('#clmodel')) body.listen_model = $('#clmodel').value;
  if ($('#clkey') && $('#clkey').value) body.listen_key = $('#clkey').value;
  C.settings = await post('/api/chat/settings', body);
}

async function chatSaveSettings() {
  const body = {provider: $('#cprov').value};
  if ($('#cmodel')) body.model = $('#cmodel').value;
  if ($('#cbase')) body.base_url = $('#cbase').value;
  if ($('#ckey') && $('#ckey').value) body.key = $('#ckey').value;
  if ($('#cbudget')) body.budget_tokens = $('#cbudget').value;
  if ($('#cautonomy')) body.autonomy = $('#cautonomy').value;
  C.settings = await post('/api/chat/settings', body);
  C.draftProv = null;
  C.notice = C.settings.notice || '';
}

function chatSetThinking(on) {
  C.showThinking = !!on;
  try { localStorage.setItem('hx.chat.showThinking', C.showThinking ? '1' : '0'); } catch (_) {}
  chatDraw(true);
}

async function chatHandleSlash(text) {
  const cmd = text.slice(1).trim().toLowerCase();
  if (cmd === 'new') { await post('/api/chat/reset', {}); C.draft = ''; await chatPoll(true); return true; }
  if (cmd === 'stop' && C.busy) { await post('/api/chat/stop', {}); await chatPoll(); return true; }
  if (cmd === 'thinking') { chatSetThinking(!C.showThinking); return true; }
  if (cmd === 'undo') { await post('/api/chat/undo-turn', {}); await chatPoll(true); return true; }
  if (cmd === 'clear-queue') { await post('/api/chat/queue', {op: 'clear'}); await chatPoll(); return true; }
  return false;
}

document.addEventListener('click', async e => {
  if (S.view !== 'chat') return;
  const b = e.target.closest('button'); if (!b) return;
  if (CHAT_WS && ['csend', 'cstop', 'creset'].includes(b.id)) return;      // the workspace's own buttons (workchat.js)
  try {
    if (b.id === 'clsave' || b.id === 'cllist') { await chatSaveListener();
      if (b.id === 'clsave') { C.lopen = false; chatDraw(); }
      else { const r = await post('/api/chat/listen-models', {}); C.lmodels = Array.isArray(r && r.models) ? r.models.filter(m => typeof m === 'string') : []; chatDraw(); } }
    else if (b.id === 'clopen') { C.lopen = true; chatDraw(); }
    else if (b.id === 'clforget') { C.settings = await post('/api/chat/settings', {listen_provider: $('#clisten').value, listen_forget: true}); chatDraw(); }
    else if (b.id === 'csave') { await chatSaveSettings(); C.open = !!C.notice; chatDraw(); }
    else if (b.id === 'copen') { C.open = true; chatDraw(); }
    else if (b.id === 'cthinktog') { chatSetThinking(!C.showThinking); }
    else if (b.id === 'cforget') { C.settings = await post('/api/chat/settings', {provider: $('#cprov').value, forget: true}); chatDraw(); }
    else if (b.id === 'clist') { await chatSaveSettings(); const r = await post('/api/chat/models', {provider: $('#cprov').value}); C.models = r.models || []; chatDraw();
      const s = $('#csaved'); if (s) s.textContent = C.models.length + ' models: pick one in the Model box'; }
    else if (b.id === 'creset') { b.disabled = true;
      try { await post('/api/chat/reset', {}); } catch (err) { b.disabled = false; throw err; }
      C.draft = ''; await chatPoll(true); }
    else if (b.id === 'cundoturn') { b.disabled = true;
      const res = await post('/api/chat/undo-turn', {});
      if (res && !res.ok && res.error) (typeof showMsg === 'function' ? showMsg : alert)(res.error);
      await chatPoll(true); }
    else if (b.id === 'cresendOpen') { C.editResend = true; chatDraw(); }
    else if (b.id === 'cresendNo') { C.editResend = false; chatDraw(); }
    else if (b.id === 'cresendGo') {
      const inp = $('#cresendIn'), val = inp && inp.value.trim(); if (!val) return;
      C.editResend = false; C.esBroken = false;
      await post('/api/chat/queue', {op: 'resend', text: val});
      chatOpenStream(); await chatPoll();
    }
    else if (b.id === 'cqclear') { await post('/api/chat/queue', {op: 'clear'}); await chatPoll(); }
    else if (b.id === 'cqeditNo') { C.editQueueId = ''; chatDraw(); }
    else if (b.dataset && b.dataset.cqedit) { C.editQueueId = b.dataset.cqedit; chatDraw(); }
    else if (b.dataset && b.dataset.cqsave) {
      const inp = $('#cqeditIn'), val = inp && inp.value.trim(); C.editQueueId = '';
      if (val) await post('/api/chat/queue', {op: 'edit', id: b.dataset.cqsave, text: val});
      await chatPoll();
    }
    else if (b.dataset && b.dataset.cqnow) {
      C.esBroken = false;
      await post('/api/chat/queue', {op: 'send_now', id: b.dataset.cqnow});
      chatOpenStream(); await chatPoll();
    }
    else if (b.dataset && b.dataset.cqun != null) {
      const qid = b.dataset.cqun;
      if (qid && isNaN(Number(qid))) {
        const res = await post('/api/chat/queue', {op: 'remove', id: qid});
        if (res && res.text && !C.draft) { C.draft = res.text; }
        await chatPoll();
      } else if (Array.isArray(C.queue)) { C.queue.splice(Number(qid), 1); chatDraw(); }
    }
    else if (b.dataset && b.dataset.cjob) {
      await post('/api/chat/job', {id: b.dataset.cjob, action: b.dataset.cjact});
      await chatPoll();
    }
    else if (b.dataset && b.dataset.ccard) {
      b.disabled = true;
      await post('/api/chat/card', {id: b.dataset.ccard, action: b.dataset.cact, value: b.dataset.cval || null, rev: Number(b.dataset.crev || 0)});
      await chatPoll();
    }
    else if (b.dataset && b.dataset.cotherGo) {
      const inp = document.querySelector(`[data-cother-in="${b.dataset.cotherGo}"]`);
      const val = inp && inp.value.trim(); if (!val) return;
      b.disabled = true;
      await post('/api/chat/card', {id: b.dataset.cotherGo, action: 'other', value: val, rev: Number(b.dataset.crev || 0)});
      await chatPoll();
    }
    else if (b.dataset && b.dataset.ccopy != null) {
      const it = C.items.find(x => x && x.id === b.dataset.ccopy);
      if (it && navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(it.text || '');
        b.textContent = 'Copied'; setTimeout(() => { b.textContent = 'Copy'; }, 1200);
      }
    }
    else if (b.id === 'csend') { const t = $('#ctext').value.trim(); if (!t) return; C.draft = ''; $('#ctext').value = '';
      if (t.startsWith('/') && await chatHandleSlash(t)) return;
      C.esBroken = false;
      try { await post('/api/chat/queue', {op: 'add', text: t}); }
      catch (err) {
        try { await post('/api/chat/send', {text: t}); }
        catch (err2) { C.draft = t; if ($('#ctext')) $('#ctext').value = t; throw err2; }
      }
      chatOpenStream(); await chatPoll(); }
    else if (b.id === 'cspeak') {
      const voice = typeof window !== 'undefined' ? window.HXVoice : null;
      if (voice) {
        voice.setSpeakEnabled(!voice.isSpeakEnabled());
        chatDraw();
      }
    }
    else if (b.id === 'cvoice') {
      const voice = typeof window !== 'undefined' ? window.HXVoice : null;
      if (!voice) { (typeof showMsg === 'function' ? showMsg : alert)('Voice Mode is unavailable.'); return; }
      if (voice.isListening()) { voice.stop(false); C.listening = false; chatDraw(); return; }
      const curEl = $('#ctext');
      const baseDraft = ((curEl ? curEl.value : C.draft) || '').trim();
      const joinDraft = (txt) => (baseDraft && txt ? (baseDraft + ' ' + txt) : (txt || baseDraft));
      const ok = voice.start({
        onStart: () => { C.listening = true; chatDraw(); },
        onPartial: (txt) => {
          const combined = joinDraft((txt || '').trim());
          C.draft = combined;
          const el = $('#ctext');
          if (el) el.value = combined;
        },
        onFinal: async (txt) => {
          C.listening = false;
          const clean = joinDraft((txt || '').trim()).trim();
          if (!clean) { chatDraw(); return; }
          const parsed = voice.parseCommand ? voice.parseCommand(clean) : null;
          if (parsed && parsed.cmd === 'approve_highlight') {
            chatDraw();
            const btn = document.querySelector('[data-chatok], [data-cact="approve"]');
            if (btn) {
              btn.classList.add('c-voice-hl');
              btn.focus();
              setTimeout(() => btn.classList.remove('c-voice-hl'), 3500);
            }
            (typeof showMsg === 'function' ? showMsg : alert)('Approve highlighted — click Approve or press Enter to apply (voice never auto-applies).');
            return;
          }
          const auto = !voice.isAutoSend || voice.isAutoSend();
          const st = C.settings, p = st && (st.providers || []).find(x => x.id === st.provider);
          const canSend = auto && p && (p.no_key || p.key_hint) && p.model && !C.busy;
          if (!canSend) { C.draft = clean; chatDraw(); return; }
          C.draft = '';
          chatDraw();
          try { await post('/api/chat/send', {text: clean, spoken: true}); await chatPoll(); }
          catch (err) { C.draft = clean; chatDraw(); (typeof showMsg === 'function' ? showMsg : alert)((err && err.message) || String(err)); }
        },
        onEnd: () => { C.listening = false; chatDraw(); },
        onError: (msg) => { C.listening = false; chatDraw(); (typeof showMsg === 'function' ? showMsg : alert)(msg); },
      });
      if (!ok) { C.listening = false; chatDraw(); }
    }
    else if (b.id === 'cstop') { C.stopping = true; chatDraw();
      try { await post('/api/chat/stop', {}); }
      catch (err) { C.stopping = false; b.disabled = false; if (b.textContent === 'Stopping…') b.textContent = 'Stop'; chatDraw(); throw err; } }
    else if (b.dataset.chatok) { b.disabled = true;     // one click, one answer; the card's digest says which call this approves
      try { await post('/api/chat/answer', {id: b.dataset.chatok, ok: true, digest: b.dataset.digest || (C.pending && C.pending.id === b.dataset.chatok ? C.pending.digest : undefined) || undefined}); }
      catch (err) { b.disabled = false; chatDraw(); throw err; }
      await chatPoll(); }
    else if (b.dataset.chatchoice || b.dataset.chatno) {     // one click, one answer: a double-click must not answer twice
      const card = b.closest('.ask'), all = card ? [...card.querySelectorAll('button')] : [b];
      all.forEach(x => { x.disabled = true; });
      try { await post('/api/chat/answer', b.dataset.chatchoice ? {id: b.dataset.chatchoice, ok: true, choice: b.dataset.value} : {id: b.dataset.chatno, ok: false}); }
      catch (err) { all.forEach(x => { x.disabled = false; }); throw err; }
      await chatPoll(); }
    else if (b.dataset.cagain) { if (!C.busy) { b.disabled = true;
      try { await post('/api/chat/send', {text: b.dataset.cagain}); } catch (err) { b.disabled = false; throw err; }
      await chatPoll(); } }
    else if (b.dataset.cpick) { b.disabled = true;      // one file chooser at a time
      let r; try { r = await post('/api/pick', {kind: b.dataset.cpick}); } finally { b.disabled = false; }
      const t = $('#ctext'); if (r && r.path && t) { t.value = (t.value + ' "' + r.path + '"').trim(); C.draft = t.value; t.focus(); } }
  } catch (err) { (typeof showMsg === 'function' ? showMsg : alert)((err && err.message) || String(err)); }
});
document.addEventListener('toggle', e => {
  if (S.view === 'chat' && e.target && e.target.dataset && e.target.dataset.cthink === '1') {
    C.showThinking = !!e.target.open;
    try { localStorage.setItem('hx.chat.showThinking', C.showThinking ? '1' : '0'); } catch (_) {}
  }
}, true);
document.addEventListener('change', e => { if (S.view === 'chat' && e.target.id === 'clisten') {
  post('/api/chat/settings', {listen_provider: e.target.value})
    .then(s => { C.settings = s; C.lmodels = []; C.lopen = true; chatDraw(); })
    .catch(err => { chatDraw(); (typeof showMsg === 'function' ? showMsg : alert)((err && err.message) || 'Could not update listener setting.'); }); } });
document.addEventListener('change', e => { if (S.view === 'chat' && e.target.id === 'cprov') {
  C.draftProv = e.target.value; C.models = []; C.open = true; chatDraw(); } });
document.addEventListener('keydown', e => {
  if (CHAT_WS || S.view !== 'chat' || e.target.id !== 'ctext') return;
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
    e.preventDefault(); const s = $('#csend'); if (s && !s.disabled) s.click();
  } else if ((e.key === 'Escape' || e.key === 'ArrowUp') && !e.target.value.trim() && Array.isArray(C.queue) && C.queue.length) {
    e.preventDefault();
    const last = C.queue[C.queue.length - 1];
    if (last && last.id) {
      post('/api/chat/queue', {op: 'remove', id: last.id}).then(res => {
        e.target.value = (res && res.text) || last.text || '';
        C.draft = e.target.value;
        chatPoll();
      }).catch(() => {});
    } else {
      const recalled = C.queue.pop();
      e.target.value = (typeof recalled === 'string' ? recalled : (recalled && recalled.text)) || '';
      C.draft = e.target.value;
      chatDraw(true);
    }
  }
});
if (!CHAT_WS) setInterval(() => { if (!document.hidden && !C.polls && (S.view === 'chat' || C.busy || C.jobs.length)) chatPoll().catch(() => {}); }, 1000);   // a hidden tab asks nothing (the page's own poll does the same)

/* Drag-and-drop & paste audio files in the standalone Assistant tab */
let _chatDragDepth = 0;
async function chatUploadDropped(files) {
  const list = Array.from(files || []).filter(Boolean);
  if (!list.length) return;
  const note = ($('#ctext') && $('#ctext').value || C.draft || '').trim();
  const batchMode = list.length > 1;
  const batchIds = [];
  const errs = [];
  const hdr = window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {};
  for (const f of list) {
    const qs = new URLSearchParams({ name: f.name || 'audio.wav' });
    if (note) qs.set('note', note);
    if (batchMode) qs.set('batch', '1');
    try {
      const r = await fetch('/api/chat/attachments/upload?' + qs.toString(), { method: 'POST', headers: hdr, credentials: 'same-origin', body: f });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) errs.push(d.error || ('Could not attach ' + f.name));
      else if (d.attachment && d.attachment.id) batchIds.push(d.attachment.id);
    } catch (e) { errs.push((e && e.message) || ('Could not attach ' + f.name)); }
  }
  if (batchIds.length > 1) {
    try { await post('/api/chat/attachments/batch-question', { ids: batchIds, note }); } catch (_) {}
  }
  if (note && !errs.length) { C.draft = ''; if ($('#ctext')) $('#ctext').value = ''; }
  if (errs.length) (typeof showMsg === 'function' ? showMsg : alert)(errs[0]);
  await chatPoll();
}
document.addEventListener('dragenter', e => {
  if (CHAT_WS || S.view !== 'chat' || !e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes('Files')) return;
  e.preventDefault(); _chatDragDepth++;
  const ov = $('#cdropOverlay'); if (ov) ov.hidden = false;
});
document.addEventListener('dragover', e => {
  if (CHAT_WS || S.view !== 'chat' || !e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes('Files')) return;
  e.preventDefault();
});
document.addEventListener('dragleave', () => {
  if (S.view !== 'chat' || _chatDragDepth <= 0) return;
  _chatDragDepth = Math.max(0, _chatDragDepth - 1);
  if (_chatDragDepth === 0) { const ov = $('#cdropOverlay'); if (ov) ov.hidden = true; }
});
document.addEventListener('drop', e => {
  if (CHAT_WS || S.view !== 'chat' || !e.dataTransfer || !e.dataTransfer.files || !e.dataTransfer.files.length) return;
  e.preventDefault(); _chatDragDepth = 0;
  const ov = $('#cdropOverlay'); if (ov) ov.hidden = true;
  chatUploadDropped(e.dataTransfer.files);
});
document.addEventListener('paste', e => {
  if (CHAT_WS || S.view !== 'chat' || !e.clipboardData || !e.clipboardData.files || !e.clipboardData.files.length) return;
  e.preventDefault();
  chatUploadDropped(e.clipboardData.files);
});

chatPoll(true).catch(() => {});
