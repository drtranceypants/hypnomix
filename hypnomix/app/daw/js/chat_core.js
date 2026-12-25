/* HypnoDAW · One Chat Component (HX.chat).
   Contract: docs/plans/chat-component.md.
   - Shared state across every mounted host: HX.chat.mount(host, {mode: "panel|full|float|compact", ...}).
   - Live SSE via /api/chat/stream?since=&rev= with automatic poll fallback and zero lost/doubled tokens.
   - Incremental O(1) DOM updates for streaming tokens + virtualized list for 1,000+ item threads.
   - Thinking (folded by default, remembered), Tool rows (spinner/tick/cross/ms/details + folded quick reads),
     Rich Cards (HX.chatCards), Job chips, Server Queue (edit/remove/Send now), Edit & Resend, Copy, Slash menu,
     and Per-view Suggestions (HX.chatSuggest). */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const VIRTUAL_THRESHOLD = 80;
  const EST_ROW_H = 56;
  const OVERSCAN = 14;
  const NEAR_BOTTOM = 48;
  const THINK_PREF_KEY = 'hx.chat.showThinking';

  function h(sel, attrs, ...kids) {
    if (typeof HX.h === 'function') return HX.h(sel, attrs, ...kids);
    const m = String(sel).match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)$/i);
    const el = document.createElement((m && m[1]) || 'div');
    if (m && m[2]) {
      m[2].replace(/([.#])([\w-]+)/g, (_, t, n) => {
        if (t === '.') el.classList.add(n);
        else el.id = n;
      });
    }
    if (attrs) {
      for (const k in attrs) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'style' && typeof v === 'object') {
          for (const sk in v) if (v[sk] != null) el.style[sk] = v[sk];
        } else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
        else if (k === 'text') el.textContent = v;
        else el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    for (const k of kids.flat()) {
      if (k != null && k !== false) el.append(k.nodeType ? k : document.createTextNode(String(k)));
    }
    return el;
  }

  function esc(s) {
    if (typeof HX.esc === 'function') return HX.esc(s);
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function md(t) {
    let x = esc(t);
    x = x.replace(/```([\s\S]*?)```/g, (_, c) => '<pre>' + c.replace(/^\w*\n/, '') + '</pre>');
    x = x.replace(/`([^`\n]+)`/g, '<code>$1</code>');
    x = x.replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>');
    return x.split('\n').map((l) => {
      if (/^\s*#{1,6} /.test(l)) return '<b>' + l.replace(/^\s*#{1,6} /, '') + '</b>';
      if (/^\s*(-{3,}|\*{3,})\s*$/.test(l)) return '';
      if (/^\s*[-*] /.test(l)) return '• ' + l.replace(/^\s*[-*] /, '');
      return l;
    }).join('<br>').replace(/<br>(<pre>)/g, '$1').replace(/(<\/pre>)<br>/g, '$1');
  }

  function fmtMs(ms) {
    const n = Number(ms);
    if (!Number.isFinite(n) || n < 0) return '';
    if (n < 1000) return Math.round(n) + ' ms';
    return (n / 1000).toFixed(n < 10000 ? 1 : 0) + ' s';
  }

  function getShowThinking() {
    try { return localStorage.getItem(THINK_PREF_KEY) === '1'; } catch (_) { return false; }
  }

  function setShowThinking(on) {
    try { localStorage.setItem(THINK_PREF_KEY, on ? '1' : '0'); } catch (_) {}
    store.showThinking = !!on;
    notifyAll({ prefsChanged: true });
    return store.showThinking;
  }

  function copyText(text) {
    const s = String(text || '');
    if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      return navigator.clipboard.writeText(s).catch(() => {});
    }
    try {
      const ta = document.createElement('textarea');
      ta.value = s;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    } catch (_) {}
    return Promise.resolve();
  }

  /* ── Shared API helpers ── */
  function apiGet(path) {
    if (HX.api && typeof HX.api.get === 'function') return HX.api.get(path);
    const hdr = window.HX_TOKEN ? { 'X-HypnoMix-Token': window.HX_TOKEN } : {};
    return fetch(path, { headers: hdr, credentials: 'same-origin' }).then((r) => r.json());
  }

  function apiPost(path, body) {
    if (HX.api && typeof HX.api.post === 'function') return HX.api.post(path, body);
    const hdr = Object.assign({ 'Content-Type': 'application/json' }, window.HX_TOKEN ? { 'X-HypnoMix-Token': window.HX_TOKEN } : {});
    return fetch(path, { method: 'POST', headers: hdr, credentials: 'same-origin', body: JSON.stringify(body || {}) }).then((r) => r.json());
  }

  /* ── Shared live conversation store ── */
  const store = {
    run: '',
    id: '',
    rev: 0,
    total: 0,
    items: [],
    byId: Object.create(null),
    busy: false,
    pending: null,
    queue: { items: [], held: false },
    jobs: [],
    lastTurn: null,
    settings: null,
    usage: null,
    showThinking: getShowThinking(),
    es: null,
    esBroken: false,
    pollTimer: null,
    syncInFlight: false,
  };

  const listeners = new Set();

  function notifyAll(info) {
    listeners.forEach((fn) => {
      try { fn(store, info || {}); } catch (_) {}
    });
  }

  function applyDelta(d, fullReset) {
    if (!d || typeof d !== 'object') return { addedIds: [], changedIds: [], reset: false };
    const needReset = !!fullReset
      || (d.run && store.run && d.run !== store.run)
      || (typeof d.total === 'number' && d.total < store.total)
      || (d.id && store.id && d.id !== store.id);
    if (needReset) {
      store.items = [];
      store.byId = Object.create(null);
      store.total = 0;
      store.rev = 0;
    }
    if (d.run) store.run = d.run;
    if (d.id) store.id = d.id;

    const addedIds = [];
    const changedIds = [];
    const incoming = (Array.isArray(d.changed) ? d.changed : []).concat(Array.isArray(d.items) ? d.items : []);
    for (let i = 0; i < incoming.length; i++) {
      const it = incoming[i];
      if (!it || !it.id) continue;
      const idx = store.byId[it.id];
      if (idx != null && store.items[idx]) {
        if ((it.rev || 0) >= (store.items[idx].rev || 0)) {
          store.items[idx] = it;
          changedIds.push(it.id);
        }
      } else {
        store.byId[it.id] = store.items.length;
        store.items.push(it);
        addedIds.push(it.id);
      }
    }
    if (typeof d.total === 'number') store.total = d.total;
    else store.total = store.items.length;
    if (typeof d.rev === 'number') store.rev = Math.max(store.rev, d.rev);
    if (typeof d.busy === 'boolean') store.busy = d.busy;
    if ('pending' in d) store.pending = d.pending;
    if (d.queue && typeof d.queue === 'object') {
      store.queue = {
        items: Array.isArray(d.queue.items) ? d.queue.items : [],
        held: !!d.queue.held,
      };
    }
    if (Array.isArray(d.jobs)) store.jobs = d.jobs;
    if ('last_turn' in d) store.lastTurn = d.last_turn;
    if (d.settings) store.settings = d.settings;
    if (d.usage) store.usage = d.usage;

    const info = { addedIds, changedIds, reset: needReset, idle: !!d.idle };
    notifyAll(info);
    if (store.busy || store.jobs.length) ensureStream();
    else closeStream();
    return info;
  }

  function closeStream() {
    if (store.es) {
      try { store.es.close(); } catch (_) {}
      store.es = null;
    }
  }

  function ensureStream() {
    if (store.es || store.esBroken) return;
    if (typeof EventSource !== 'function') return;
    if (HX.api && HX.api.inApp === false) return;
    const tok = window.HX_TOKEN ? '&token=' + encodeURIComponent(window.HX_TOKEN) : '';
    const url = '/api/chat/stream?since=' + store.total + '&rev=' + store.rev + tok;
    try {
      const es = new EventSource(url);
      store.es = es;
      es.onmessage = (ev) => {
        try {
          const data = JSON.parse(ev.data);
          applyDelta(data, false);
          if (data && data.idle) {
            closeStream();
            sync(false); /* pick up settings/usage/last_turn once idle */
          }
        } catch (_) {}
      };
      es.onerror = () => {
        closeStream();
        store.esBroken = true;
        setTimeout(() => { store.esBroken = false; }, 5000);
        schedulePoll(450);
      };
    } catch (_) {
      closeStream();
    }
  }

  async function sync(full) {
    if (HX.api && HX.api.inApp === false) return null;
    if (store.syncInFlight && !full) return null;
    store.syncInFlight = true;
    try {
      const since = full ? 0 : store.total;
      const rev = full ? 0 : store.rev;
      const d = await apiGet('/api/chat/state?since=' + since + '&rev=' + rev);
      if (!d || typeof d !== 'object') return null;
      if (!full && ((d.run && store.run && d.run !== store.run) || (typeof d.total === 'number' && d.total < store.total))) {
        store.syncInFlight = false;
        return sync(true);
      }
      applyDelta(d, !!full);
      return d;
    } catch (_) {
      return null;
    } finally {
      store.syncInFlight = false;
    }
  }

  function schedulePoll(ms) {
    clearTimeout(store.pollTimer);
    if (!listeners.size) return;
    const wait = ms != null ? ms : (store.busy || store.pending || store.jobs.length ? (store.es ? 2000 : 500) : ((typeof document !== 'undefined' && document.hidden) ? 6000 : 2500));
    store.pollTimer = setTimeout(() => {
      sync(false).finally(() => schedulePoll());
    }, wait);
  }

  /* ── Actions against the backend ── */
  async function sendText(text, view) {
    const clean = String(text || '').trim();
    if (!clean) return { ok: false };
    const r = await apiPost('/api/chat/queue', { op: 'add', text: clean, view: view || null });
    store.esBroken = false;
    await sync(false);
    ensureStream();
    return r;
  }

  async function stop() {
    const r = await apiPost('/api/chat/stop', {});
    await sync(false);
    return r;
  }

  async function queueOp(op, id, text, view) {
    const r = await apiPost('/api/chat/queue', { op, id, text, view });
    if (op === 'send_now' || op === 'resend') {
      store.esBroken = false;
      ensureStream();
    }
    await sync(false);
    return r;
  }

  async function cardAct(id, action, value, rev) {
    const r = await apiPost('/api/chat/card', { id, action, value, rev });
    if (r && r.card && r.card.id) {
      applyDelta({ changed: [r.card], items: [], total: store.total, rev: Math.max(store.rev, r.card.rev || 0) }, false);
    }
    await sync(false);
    return r;
  }

  async function jobAct(id, action) {
    const r = await apiPost('/api/chat/job', { id, action });
    await sync(false);
    return r;
  }

  async function newChat() {
    await apiPost('/api/chat/reset', {});
    await sync(true);
  }

  /* ── Fold consecutive quick finished read tools into one summary row ── */
  const QUICK_TOOL_MS = 1800;
  function isQuickReadTool(it) {
    if (!it || it.kind !== 'tool' || it.state !== 'ok' || it.ask) return false;
    if (it.ms != null && Number(it.ms) > QUICK_TOOL_MS) return false;
    return !/set_|add_|remove|delete|write|apply|save|export|bounce|split|move|mute|solo|rename/i.test(String(it.name || ''));
  }

  function buildDisplayRows(items) {
    const visible = items.filter((it) => it && !it.gone);
    const rows = [];
    let i = 0;
    while (i < visible.length) {
      const it = visible[i];
      if (isQuickReadTool(it)) {
        let j = i + 1;
        while (j < visible.length && isQuickReadTool(visible[j])) j++;
        if (j - i >= 2) {
          const group = visible.slice(i, j);
          rows.push({
            rowId: 'grp:' + group[0].id + ':' + group.length,
            kind: 'tool-group',
            items: group,
            rev: group[group.length - 1].rev || 0,
          });
          i = j;
          continue;
        }
      }
      rows.push({ rowId: it.id || ('idx:' + i), kind: it.kind, item: it, rev: it.rev || 0 });
      i++;
    }
    return rows;
  }

  /* ── Mount one chat component in any host ── */
  function mount(host, opts) {
    if (!host) throw new Error('HX.chat.mount(host, opts) requires a host element');
    const o = Object.assign({
      mode: 'panel',
      view: '',
      header: false,
      showInput: true,
      showSuggestions: true,
      localItems: null,        /* optional standalone items array for demos/tests */
      onSend: null,
      onCardAction: null,
      onJobAction: null,
      onQueueOp: null,
      onStop: null,
      playAB: null,
      stopAB: null,
      playAudio: null,
      playSlice: null,
      renderAsk: null,
    }, opts || {});

    let mode = o.mode;
    let view = o.view || (HX.S && HX.S.ui && HX.S.ui.view) || 'arrange';
    let mounted = true;
    let stick = true;
    let slashIdx = 0;
    let slashOpen = false;
    let slashList = [];
    let editingQueueId = '';
    let editingResend = false;
    let lastRows = [];
    let winStart = 0;
    let winEnd = 0;
    let metrics = { renders: 0, tokenUpdates: 0, lastTokenMs: 0 };

    const heightCache = new Map();
    const nodeById = new Map();
    const itemMetaById = new Map(); /* id -> { rev, kind } */

    host.innerHTML = '';
    const root = h('div.hx-chat.mode-' + mode, { 'data-chat-mode': mode, 'data-chat-view': view });

    /* Optional header (used in full mode or standalone embeds) */
    const barThinkBtn = h('button.btn.sm.quiet', {
      type: 'button',
      'aria-pressed': String(store.showThinking),
      onclick: () => setShowThinking(!store.showThinking),
    }, store.showThinking ? 'Hide thinking' : 'Show thinking');
    const bar = o.header ? h('div.hx-chat-bar', null,
      h('span.hx-chat-bar-title', null, typeof o.header === 'string' ? o.header : 'HypnoDAW Assistant'),
      h('div.hx-chat-bar-right', null,
        barThinkBtn,
        h('button.btn.sm.quiet', { type: 'button', onclick: () => (o.onNewChat ? o.onNewChat() : newChat()) }, 'New chat'))) : null;

    const scrollEl = h('div.hx-chat-scroll', { role: 'log', 'aria-live': 'polite', 'aria-label': 'Chat messages' });
    const topSpacer = h('div.hx-chat-spacer');
    const streamEl = h('div.hx-chat-stream');
    const botSpacer = h('div.hx-chat-spacer');
    const jumpBtn = h('button.btn.sm.hx-jump-latest', {
      type: 'button',
      hidden: true,
      'aria-label': 'Jump to latest message',
      onclick: () => {
        stick = true;
        jumpBtn.hidden = true;
        scrollEl.scrollTop = scrollEl.scrollHeight;
      },
    }, '↓ Latest');
    scrollEl.append(topSpacer, streamEl, botSpacer, jumpBtn);

    const trayEl = h('div.hx-chat-tray');
    const slashMenu = h('div.palette.hx-slash-menu', { role: 'listbox', 'aria-label': 'Slash commands', hidden: true });
    const inputEl = h('input.hx-chat-input', {
      type: 'text',
      placeholder: 'Ask anything, or type / for commands…',
      'aria-label': 'Message the Assistant',
      spellcheck: 'false',
    });
    const sendBtn = h('button.btn.sm.hx-card-btn.pri', {
      type: 'button',
      onclick: () => submitInput(),
    }, 'Send');
    const stopBtn = h('button.btn.sm.hx-card-btn.danger', {
      type: 'button',
      hidden: true,
      'aria-label': 'Stop reply',
      onclick: () => (o.onStop ? o.onStop() : stop()),
    }, '■ Stop');

    const composer = o.showInput ? h('div.hx-chat-composer', null,
      slashMenu,
      h('div.hx-chat-composer-inner', null,
        h('div.hx-chat-input-row', null, inputEl, stopBtn, sendBtn))) : null;

    if (bar) root.append(bar);
    root.append(scrollEl, trayEl);
    if (composer) root.append(composer);
    host.append(root);

    function currentState() {
      if (Array.isArray(o.localItems)) {
        return {
          items: o.localItems,
          busy: !!o.localBusy,
          pending: o.localPending || null,
          queue: o.localQueue || { items: [], held: false },
          jobs: o.localJobs || [],
          showThinking: store.showThinking,
        };
      }
      return store;
    }

    function cardCtxFor(card) {
      return {
        act: (action, value) => {
          if (typeof o.onCardAction === 'function') return o.onCardAction(card, action, value);
          return cardAct(card.id, action, value, card.rev);
        },
        playAB: o.playAB,
        stopAB: o.stopAB,
        playAudio: o.playAudio,
        playSlice: o.playSlice,
      };
    }

    function lastUserItemId(items) {
      for (let i = items.length - 1; i >= 0; i--) {
        const it = items[i];
        if (it && it.kind === 'user' && !it.replaced && !it.gone) return it.id;
      }
      return '';
    }

    function renderRowNode(row, st, lastUid) {
      const wrap = h('div.hx-item', { 'data-row-id': row.rowId });

      if (row.kind === 'tool-group') {
        const totalMs = row.items.reduce((acc, x) => acc + (Number(x.ms) || 0), 0);
        const det = h('details.hx-tool-group', null,
          h('summary', null,
            h('span.hx-tool-ico', { 'aria-hidden': 'true' }, '✓'),
            h('span.hx-tool-lbl', null, 'Read ' + row.items.length + ' things'),
            totalMs > 0 ? h('span.hx-tool-ms', null, fmtMs(totalMs)) : null));
        const list = h('div.hx-tool-group-list');
        row.items.forEach((t) => list.append(buildToolEl(t)));
        det.append(list);
        wrap.append(det);
        return wrap;
      }

      const it = row.item;
      if (it.replaced) wrap.classList.add('replaced');

      if (it.kind === 'user') {
        const box = h('div.hx-msg.hx-msg-user', null, h('span.hx-msg-txt', null, it.text || ''));
        if (it.id === lastUid && !st.busy && !it.replaced) {
          const actRow = h('div.hx-msg-actions', null,
            h('button.hx-mini-btn', {
              type: 'button',
              'aria-label': 'Edit and resend your last message',
              onclick: () => openResendInline(box, it),
            }, 'Edit & resend'));
          box.append(actRow);
        }
        wrap.append(box);
        return wrap;
      }

      if (it.kind === 'assistant') {
        const content = h('div.hx-msg-md');
        content.innerHTML = md(it.text || '');
        const aiEl = h('div.hx-msg.hx-msg-ai', null, content);
        if (it.live) aiEl.append(h('span.hx-msg-live-dot', { 'aria-label': 'Writing' }));
        if (it.stopped) aiEl.append(h('span.hx-msg-stopped', null, 'Stopped'));
        if (!it.live && (it.text || '').trim()) {
          const copyBtn = h('button.hx-mini-btn', {
            type: 'button',
            'aria-label': 'Copy reply',
            onclick: () => {
              copyText(it.text || '');
              copyBtn.textContent = 'Copied';
              setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1400);
            },
          }, 'Copy');
          aiEl.append(h('div.hx-msg-actions', null, copyBtn));
        }
        wrap.append(aiEl);
        return wrap;
      }

      if (it.kind === 'thinking') {
        const open = !!st.showThinking;
        const headLbl = !it.done
          ? 'Thinking…'
          : ('Thought for ' + Math.max(1, Math.round((Number(it.ms) || 0) / 1000)) + ' s');
        const bodyEl = h('div.hx-think-body', { hidden: !open }, it.text || (it.done ? 'No reasoning summary returned by this model.' : 'Working…'));
        const caret = h('span.hx-think-caret', { 'aria-hidden': 'true' }, open ? '▾' : '▸');
        const headBtn = h('button.hx-think-head', {
          type: 'button',
          'aria-expanded': String(open),
          onclick: () => {
            const nextOpen = bodyEl.hidden;
            bodyEl.hidden = !nextOpen;
            caret.textContent = nextOpen ? '▾' : '▸';
            headBtn.setAttribute('aria-expanded', String(nextOpen));
            setShowThinking(nextOpen);
          },
        }, caret, !it.done ? h('span.hx-spinner', { 'aria-hidden': 'true' }) : null, h('span.hx-think-lbl', null, headLbl));
        wrap.append(h('div.hx-think', null, headBtn, bodyEl));
        return wrap;
      }

      if (it.kind === 'tool') {
        wrap.append(buildToolEl(it));
        return wrap;
      }

      if (it.kind === 'card') {
        const el = HX.chatCards ? HX.chatCards.render(it, cardCtxFor(it)) : h('div.hx-card', null, it.title || 'Card');
        wrap.append(el);
        return wrap;
      }

      if (it.kind === 'ask') {
        if (typeof o.renderAsk === 'function') {
          wrap.append(o.renderAsk(it));
          return wrap;
        }
        const live = st.pending && st.pending.id === it.id;
        const box = h('div.hx-card' + (live ? '.hx-card-open' : '.hx-card-done'), { role: 'region', 'aria-label': it.title || 'Approval' },
          h('div.hx-card-h', null, h('b.hx-card-title', null, it.title || it.tool || 'Proposed change')),
          it.summary ? h('div.hx-card-body', null, h('p.hx-card-q', null, it.summary)) : null,
          h('div.hx-card-f', null,
            live ? h('div.hx-card-actions', null,
              h('button.btn.sm.hx-card-btn.pri', {
                type: 'button',
                onclick: () => apiPost('/api/chat/answer', { id: it.id, ok: true, digest: it.digest }).then(() => sync(false)),
              }, 'Approve'),
              h('button.btn.sm.hx-card-btn.quiet', {
                type: 'button',
                onclick: () => apiPost('/api/chat/answer', { id: it.id, ok: false }).then(() => sync(false)),
              }, 'Cancel'))
              : h('span.hx-card-result', null, it.answer || 'Closed')));
        wrap.append(box);
        return wrap;
      }

      if (it.kind === 'error') {
        wrap.append(h('div.hx-msg.hx-msg-err', { role: 'alert' }, it.text || 'Error'));
        return wrap;
      }

      wrap.append(h('div.hx-msg.hx-msg-note', null, it.text || ''));
      return wrap;
    }

    function buildToolEl(it) {
      const state = it.state || 'ok';
      const ico = state === 'run'
        ? h('span.hx-tool-ico', { 'aria-label': 'Running' }, h('span.hx-spinner', { 'aria-hidden': 'true' }))
        : h('span.hx-tool-ico', { 'aria-hidden': 'true' }, state === 'ok' ? '✓' : state === 'fail' ? '✗' : '■');
      const detText = String(it.detail || '').trim();
      const detEl = detText ? h('div.hx-tool-det', { hidden: true }, detText) : null;
      const detBtn = detText ? h('button.hx-tool-det-btn', {
        type: 'button',
        'aria-expanded': 'false',
        onclick: () => {
          detEl.hidden = !detEl.hidden;
          detBtn.textContent = detEl.hidden ? 'Details ▸' : 'Details ▾';
          detBtn.setAttribute('aria-expanded', String(!detEl.hidden));
        },
      }, 'Details ▸') : null;
      return h('div.hx-tool.st-' + state, null,
        h('div.hx-tool-row', null,
          ico,
          h('span.hx-tool-lbl', null, it.label || it.text || it.name || 'Tool'),
          it.ms != null && state !== 'run' ? h('span.hx-tool-ms', null, fmtMs(it.ms)) : null,
          detBtn),
        detEl);
    }

    function openResendInline(box, it) {
      if (editingResend) return;
      editingResend = true;
      const ta = h('textarea', { 'aria-label': 'Edit your message' }, it.text || '');
      ta.value = it.text || '';
      const sendEdited = h('button.btn.sm.hx-card-btn.pri', {
        type: 'button',
        onclick: () => {
          const val = (ta.value || '').trim();
          if (!val) { ta.focus(); return; }
          editingResend = false;
          if (typeof o.onQueueOp === 'function') o.onQueueOp('resend', '', val, view);
          else queueOp('resend', '', val, view);
        },
      }, 'Resend');
      const cancelBtn = h('button.btn.sm.hx-card-btn.quiet', {
        type: 'button',
        onclick: () => { editingResend = false; editBox.remove(); },
      }, 'Cancel');
      const editBox = h('div.hx-resend-box', null, ta, h('div.hx-msg-actions', null, sendEdited, cancelBtn));
      box.append(editBox);
      ta.focus();
    }

    /* Fast in-place O(1) update for a single streaming item (assistant text / thinking / card / tool) */
    function updateNodeInPlace(id, it) {
      const wrap = nodeById.get(id);
      if (!wrap || !wrap.isConnected) return false;
      const t0 = typeof performance !== 'undefined' && performance.now ? performance.now() : 0;

      if (it.kind === 'assistant' && !it.replaced) {
        const mdEl = wrap.querySelector('.hx-msg-md');
        if (mdEl) {
          mdEl.innerHTML = md(it.text || '');
          const dot = wrap.querySelector('.hx-msg-live-dot');
          if (!it.live && dot) dot.remove();
          if (it.stopped && !wrap.querySelector('.hx-msg-stopped')) {
            const aiEl = wrap.querySelector('.hx-msg-ai');
            if (aiEl) aiEl.append(h('span.hx-msg-stopped', null, 'Stopped'));
          }
          if (!it.live && !wrap.querySelector('.hx-msg-actions') && (it.text || '').trim()) {
            const aiEl = wrap.querySelector('.hx-msg-ai');
            if (aiEl) {
              const copyBtn = h('button.hx-mini-btn', {
                type: 'button',
                'aria-label': 'Copy reply',
                onclick: () => {
                  copyText(it.text || '');
                  copyBtn.textContent = 'Copied';
                  setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1400);
                },
              }, 'Copy');
              aiEl.append(h('div.hx-msg-actions', null, copyBtn));
            }
          }
          itemMetaById.set(id, { rev: it.rev || 0, kind: it.kind });
          metrics.tokenUpdates++;
          if (t0) metrics.lastTokenMs = performance.now() - t0;
          if (stick) scrollEl.scrollTop = scrollEl.scrollHeight;
          return true;
        }
      }

      if (it.kind === 'thinking') {
        const bodyEl = wrap.querySelector('.hx-think-body');
        const lblEl = wrap.querySelector('.hx-think-lbl');
        if (bodyEl && lblEl) {
          bodyEl.textContent = it.text || (it.done ? 'No reasoning summary returned by this model.' : 'Working…');
          lblEl.textContent = !it.done
            ? 'Thinking…'
            : ('Thought for ' + Math.max(1, Math.round((Number(it.ms) || 0) / 1000)) + ' s');
          if (it.done) {
            const sp = wrap.querySelector('.hx-spinner');
            if (sp) sp.remove();
          }
          itemMetaById.set(id, { rev: it.rev || 0, kind: it.kind });
          metrics.tokenUpdates++;
          if (t0) metrics.lastTokenMs = performance.now() - t0;
          if (stick) scrollEl.scrollTop = scrollEl.scrollHeight;
          return true;
        }
      }

      if (it.kind === 'card' && HX.chatCards) {
        const cardEl = wrap.firstElementChild;
        if (cardEl) {
          HX.chatCards.update(cardEl, it, cardCtxFor(it));
          itemMetaById.set(id, { rev: it.rev || 0, kind: it.kind });
          return true;
        }
      }

      return false;
    }

    function measureVisibleHeights() {
      for (const [id, el] of nodeById.entries()) {
        if (el && el.isConnected && el.offsetHeight > 0) {
          heightCache.set(id, el.offsetHeight + 8);
        }
      }
    }

    function pinBottom() {
      scrollEl.scrollTop = scrollEl.scrollHeight;
      jumpBtn.hidden = true;
    }

    function renderWindow(rows, st, forceRebuild) {
      const total = rows.length;
      const virtualize = total > VIRTUAL_THRESHOLD;
      let start = 0;
      let end = total;
      let topH = 0;
      let botH = 0;

      if (virtualize) {
        measureVisibleHeights();
        const viewH = scrollEl.clientHeight || 520;
        let totalEstH = 0;
        for (let i = 0; i < total; i++) totalEstH += heightCache.get(rows[i].rowId) || EST_ROW_H;
        const scTop = stick ? Math.max(0, totalEstH - viewH) : (scrollEl.scrollTop || 0);
        let y = 0;
        start = total;
        for (let i = 0; i < total; i++) {
          const rh = heightCache.get(rows[i].rowId) || EST_ROW_H;
          if (y + rh >= scTop) { start = i; break; }
          y += rh;
        }
        start = Math.max(0, start - OVERSCAN);
        topH = 0;
        for (let i = 0; i < start; i++) topH += heightCache.get(rows[i].rowId) || EST_ROW_H;

        let span = 0;
        end = start;
        while (end < total && span < viewH + OVERSCAN * EST_ROW_H * 2) {
          span += heightCache.get(rows[end].rowId) || EST_ROW_H;
          end++;
        }
        if (stick) end = total;
        end = Math.min(total, end + OVERSCAN);
        botH = 0;
        for (let i = end; i < total; i++) botH += heightCache.get(rows[i].rowId) || EST_ROW_H;
      }

      if (!forceRebuild && virtualize && start === winStart && end === winEnd && rows.length === lastRows.length) {
        return;
      }

      winStart = start;
      winEnd = end;
      topSpacer.style.height = topH + 'px';
      botSpacer.style.height = botH + 'px';

      const lastUid = lastUserItemId(st.items);
      const frag = document.createDocumentFragment();
      nodeById.clear();
      itemMetaById.clear();

      for (let i = start; i < end; i++) {
        const row = rows[i];
        const el = renderRowNode(row, st, lastUid);
        nodeById.set(row.rowId, el);
        itemMetaById.set(row.rowId, { rev: row.rev || 0, kind: row.kind });
        frag.appendChild(el);
      }

      streamEl.innerHTML = '';
      streamEl.appendChild(frag);
      metrics.renders++;

      if (stick) {
        pinBottom();
      }
    }

    function renderTray(st) {
      trayEl.innerHTML = '';
      /* 1. Active background jobs as chips above composer */
      if (Array.isArray(st.jobs) && st.jobs.length) {
        const jobRow = h('div.hx-job-chips', { role: 'status', 'aria-label': 'Running background tasks' });
        st.jobs.forEach((j) => {
          const pctStr = j.pct == null ? '' : (' ' + Math.round(j.pct) + '%');
          const chip = h('div.hx-job-chip', null,
            j.state === 'run' ? h('span.hx-spinner', { 'aria-hidden': 'true' }) : null,
            h('span', null, j.label + pctStr + (j.state === 'paused' ? ' (paused)' : '')),
            j.pausable ? h('button.hx-mini-btn', {
              type: 'button',
              onclick: () => (o.onJobAction ? o.onJobAction(j.id, j.state === 'paused' ? 'resume' : 'pause') : jobAct(j.id, j.state === 'paused' ? 'resume' : 'pause')),
            }, j.state === 'paused' ? 'Go on' : 'Pause') : null,
            h('button.hx-mini-btn', {
              type: 'button',
              'aria-label': 'Cancel ' + j.label,
              onclick: () => (o.onJobAction ? o.onJobAction(j.id, 'cancel') : jobAct(j.id, 'cancel')),
            }, 'Cancel'));
          jobRow.append(chip);
        });
        trayEl.append(jobRow);
      }

      /* 2. Server-backed message queue (edit / Send now / remove) */
      const qItems = (st.queue && Array.isArray(st.queue.items)) ? st.queue.items : [];
      if (qItems.length) {
        const qBox = h('div.hx-queue-list', { role: 'region', 'aria-label': 'Queued messages' });
        if (st.queue.held) {
          qBox.append(h('div.hx-queue-held', null,
            h('span', null, 'Queued messages held after stop.'),
            h('button.hx-mini-btn', {
              type: 'button',
              onclick: () => (o.onQueueOp ? o.onQueueOp('clear') : queueOp('clear')),
            }, 'Clear queue')));
        }
        qItems.forEach((qm) => {
          if (editingQueueId === qm.id) {
            const editIn = h('input.hx-choice-other-in', { type: 'text', value: qm.text, 'aria-label': 'Edit queued message' });
            editIn.value = qm.text;
            const saveBtn = h('button.hx-mini-btn', {
              type: 'button',
              onclick: () => {
                const v = (editIn.value || '').trim();
                editingQueueId = '';
                if (v) (o.onQueueOp ? o.onQueueOp('edit', qm.id, v) : queueOp('edit', qm.id, v));
                else renderTray(currentState());
              },
            }, 'Save');
            editIn.addEventListener('keydown', (e) => {
              if (e.key === 'Enter') { e.preventDefault(); saveBtn.click(); }
              else if (e.key === 'Escape') { editingQueueId = ''; renderTray(currentState()); }
            });
            qBox.append(h('div.hx-queue-item', null, h('span.hx-queue-tag', null, 'Edit'), editIn, saveBtn));
          } else {
            qBox.append(h('div.hx-queue-item', { 'data-queue-id': qm.id },
              h('span.hx-queue-tag', null, 'Queued'),
              h('span.hx-queue-text', { title: qm.text }, qm.text),
              h('button.hx-mini-btn', {
                type: 'button',
                'data-queue-action': 'send_now',
                title: 'Stop current reply and send this now',
                onclick: () => (o.onQueueOp ? o.onQueueOp('send_now', qm.id) : queueOp('send_now', qm.id)),
              }, 'Send now'),
              h('button.hx-mini-btn', {
                type: 'button',
                'data-queue-action': 'edit',
                onclick: () => { editingQueueId = qm.id; renderTray(currentState()); },
              }, 'Edit'),
              h('button.hx-mini-btn', {
                type: 'button',
                'data-queue-action': 'remove',
                'aria-label': 'Take back queued message',
                onclick: () => {
                  const p = o.onQueueOp ? o.onQueueOp('remove', qm.id) : queueOp('remove', qm.id);
                  Promise.resolve(p).then((res) => {
                    if (inputEl && !inputEl.value) inputEl.value = (res && res.text) || qm.text || '';
                  }).catch(() => {});
                },
              }, '×')));
          }
        });
        trayEl.append(qBox);
      }

      /* 3. Per-view suggestion chips */
      if (o.showSuggestions && HX.chatSuggest && !st.busy) {
        const chips = HX.chatSuggest.get(view);
        if (chips.length) {
          const row = h('div.hx-suggest-row', { role: 'group', 'aria-label': 'Suggestions for ' + view });
          chips.forEach((c) => {
            row.append(h('button.chip-btn', {
              type: 'button',
              title: c.why || c.label,
              'data-suggest-id': c.id,
              onclick: () => {
                if (typeof c.run === 'function') c.run(HX.chatSuggest.buildContext({ view }));
                else if (typeof c.run === 'string') sendFromComponent(c.run);
              },
            }, c.label));
          });
          trayEl.append(row);
        }
      }
    }

    function syncComposer(st) {
      if (!composer) return;
      stopBtn.hidden = !st.busy;
      sendBtn.textContent = st.busy ? 'Queue' : 'Send';
      inputEl.placeholder = st.busy
        ? 'Type to queue your next message (or / for commands)…'
        : 'Ask anything, or type / for commands…';
      if (barThinkBtn) {
        barThinkBtn.textContent = st.showThinking ? 'Hide thinking' : 'Show thinking';
        barThinkBtn.setAttribute('aria-pressed', String(!!st.showThinking));
      }
    }

    function render(info) {
      if (!mounted) return;
      const st = currentState();
      syncComposer(st);

      /* Fast path: ONLY existing visible streaming items changed (e.g. single arriving token!) */
      if (info && !info.reset && !info.prefsChanged && Array.isArray(info.addedIds) && info.addedIds.length === 0
          && Array.isArray(info.changedIds) && info.changedIds.length > 0 && lastRows.length > 0) {
        let allInPlace = true;
        for (let i = 0; i < info.changedIds.length; i++) {
          const cid = info.changedIds[i];
          const it = st.items.find((x) => x && x.id === cid);
          if (!it || !updateNodeInPlace(cid, it)) {
            allInPlace = false;
            break;
          }
        }
        if (allInPlace) {
          renderTray(st);
          return;
        }
      }

      lastRows = buildDisplayRows(st.items);
      renderTray(st);
      renderWindow(lastRows, st, true);
    }

    /* Slash menu handling */
    function slashCtx() {
      const st = currentState();
      return {
        view,
        busy: !!st.busy,
        queueCount: (st.queue && st.queue.items) ? st.queue.items.length : 0,
        stop: () => (o.onStop ? o.onStop() : stop()),
        newChat: () => (o.onNewChat ? o.onNewChat() : newChat()),
        toggleThinking: () => setShowThinking(!store.showThinking),
        clearQueue: () => (o.onQueueOp ? o.onQueueOp('clear') : queueOp('clear')),
      };
    }

    function updateSlashMenu() {
      if (!composer || !HX.chatSlash) return;
      const val = inputEl.value || '';
      if (!val.startsWith('/')) {
        slashOpen = false;
        slashMenu.hidden = true;
        return;
      }
      slashList = HX.chatSlash.match(val, slashCtx());
      slashIdx = Math.max(0, Math.min(slashIdx, Math.max(0, slashList.length - 1)));
      slashMenu.innerHTML = '';
      slashList.forEach((cmd, i) => {
        const row = h('div.pal-item' + (i === slashIdx ? '.on' : ''), {
          role: 'option',
          'aria-selected': String(i === slashIdx),
          onmousedown: (e) => {
            e.preventDefault();
            runSlashAt(i);
          },
        },
          h('span.k', null, '/' + cmd.name),
          h('span', null, cmd.desc),
          cmd.key ? h('span.kb', null, cmd.key) : null);
        slashMenu.append(row);
      });
      slashOpen = slashList.length > 0;
      slashMenu.hidden = !slashOpen;
    }

    function runSlashAt(idx) {
      const cmd = slashList[idx];
      if (!cmd) return;
      inputEl.value = '';
      slashOpen = false;
      slashMenu.hidden = true;
      cmd.run('', slashCtx());
    }

    function sendFromComponent(text) {
      const clean = String(text || '').trim();
      if (!clean) return;
      if (clean.startsWith('/') && HX.chatSlash) {
        const res = HX.chatSlash.execute(clean, slashCtx());
        if (res && res.handled) return;
      }
      stick = true;
      jumpBtn.hidden = true;
      if (typeof o.onSend === 'function') o.onSend(clean, view);
      else sendText(clean, view).catch(() => {});
    }

    function submitInput() {
      const raw = (inputEl.value || '').trim();
      if (!raw) return;
      if (slashOpen && slashList[slashIdx]) {
        runSlashAt(slashIdx);
        return;
      }
      inputEl.value = '';
      slashOpen = false;
      slashMenu.hidden = true;
      sendFromComponent(raw);
    }

    if (composer) {
      inputEl.addEventListener('input', () => { slashIdx = 0; updateSlashMenu(); });
      inputEl.addEventListener('keydown', (e) => {
        if (slashOpen && e.key === 'ArrowDown') {
          e.preventDefault();
          slashIdx = Math.min(slashList.length - 1, slashIdx + 1);
          updateSlashMenu();
          return;
        }
        if (slashOpen && e.key === 'ArrowUp') {
          e.preventDefault();
          slashIdx = Math.max(0, slashIdx - 1);
          updateSlashMenu();
          return;
        }
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          submitInput();
          return;
        }
        if (e.key === 'Escape') {
          if (slashOpen) { e.preventDefault(); slashOpen = false; slashMenu.hidden = true; return; }
          if (inputEl.value) { e.preventDefault(); inputEl.value = ''; return; }
        }
      });
    }

    let scrollRaf = 0;
    scrollEl.addEventListener('scroll', () => {
      const near = (scrollEl.scrollHeight - scrollEl.scrollTop - scrollEl.clientHeight) < NEAR_BOTTOM;
      stick = near;
      jumpBtn.hidden = near;
      if (lastRows.length > VIRTUAL_THRESHOLD && !scrollRaf) {
        const run = () => {
          scrollRaf = 0;
          if (mounted) renderWindow(lastRows, currentState(), false);
        };
        scrollRaf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame(run) : setTimeout(run, 0);
      }
    }, { passive: true });
    let scrollRo = null;
    if (typeof ResizeObserver === 'function') {
      scrollRo = new ResizeObserver(() => {
        if (mounted && stick) pinBottom();
      });
      scrollRo.observe(scrollEl);
    }

    const onStore = (_, info) => render(info);
    listeners.add(onStore);
    if (!Array.isArray(o.localItems)) {
      if (!store.items.length && !store.syncInFlight) sync(true);
      schedulePoll();
    }
    render({ reset: true });

    return {
      unmount() {
        mounted = false;
        if (scrollRo) { try { scrollRo.disconnect(); } catch (_) {} scrollRo = null; }
        listeners.delete(onStore);
        if (!listeners.size) {
          closeStream();
          clearTimeout(store.pollTimer);
        }
        root.remove();
      },
      setMode(nextMode) {
        root.classList.remove('mode-' + mode);
        mode = nextMode || 'panel';
        root.classList.add('mode-' + mode);
        root.dataset.chatMode = mode;
      },
      setView(nextView) {
        view = String(nextView || 'arrange').toLowerCase();
        root.dataset.chatView = view;
        renderTray(currentState());
      },
      focus() {
        if (inputEl && typeof inputEl.focus === 'function') inputEl.focus();
      },
      refresh(info) {
        render(info || { reset: false });
      },
      getEl: () => root,
      getMetrics: () => Object.assign({ renderedNodes: streamEl.childNodes.length, totalRows: lastRows.length }, metrics),
    };
  }

  HX.chat = {
    mount,
    sync,
    applyDelta,
    sendText,
    stop,
    queueOp,
    cardAct,
    jobAct,
    newChat,
    getState: () => store,
    getShowThinking: () => store.showThinking,
    setShowThinking,
    toggleThinking: () => setShowThinking(!store.showThinking),
    buildDisplayRows,
    md,
    fmtMs,
  };
})();
