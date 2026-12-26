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

  /* A field in which a message is edited. The list around it is drawn again whenever something new arrives, so what was
     typed, and the cursor, live in `draft`. Enter sends as in the message field, Shift+Enter begins a new line, Esc gives up. */
  function editField(el, draft, save, cancel) {
    el.value = draft.text || '';
    const mark = () => { draft.text = el.value; draft.at = el.selectionStart; };
    ['input', 'keyup', 'click'].forEach((ev) => el.addEventListener(ev, mark));
    el.addEventListener('keydown', (e) => {
      if (e.isComposing) return;
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); save(); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); cancel(); }
    });
    el.addEventListener('focus', () => { draft.away = false; });
    /* left for another field, or only drawn again? Drawn again, it takes the cursor back at once: no key gets lost */
    el.addEventListener('blur', () => { setTimeout(() => { if (el.isConnected && document.activeElement !== el) draft.away = true; }, 0); });
    Promise.resolve().then(() => {
      if (draft.away || !el.isConnected) return;
      const at = draft.at == null ? el.value.length : draft.at;
      el.focus({ preventScroll: true });
      if (el.setSelectionRange) el.setSelectionRange(at, at);
      if (draft.shown) return;
      draft.shown = true;
      const box = (el.closest && el.closest('.hx-resend-box')) || el;
      if (box.scrollIntoView) box.scrollIntoView({ block: 'nearest' });
    });
    return el;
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
    const hdr = window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {};
    return fetch(path, { headers: hdr, credentials: 'same-origin' }).then((r) => r.json());
  }

  function apiPost(path, body) {
    if (HX.api && typeof HX.api.post === 'function') return HX.api.post(path, body);
    const hdr = Object.assign({ 'Content-Type': 'application/json' }, window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {});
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

  const listeners = new Set();   /* mounted chats: while there is one, the store polls */
  const watchers = new Set();    /* other parts of the page that follow the conversation; they start no polling */

  function notifyAll(info) {
    const tell = (fn) => {
      try { fn(store, info || {}); } catch (_) {}
    };
    listeners.forEach(tell);
    watchers.forEach(tell);
  }

  /* fn(store, {addedIds, changedIds, reset}) after every change of the conversation -> a function that ends it */
  function subscribe(fn) {
    watchers.add(fn);
    return () => watchers.delete(fn);
  }

  function applyDelta(d, fullReset) {
    if (!d || typeof d !== 'object') return { addedIds: [], changedIds: [], reset: false };
    const needReset = !!fullReset
      || (d.run && store.run && d.run !== store.run)
      || (typeof d.total === 'number' && d.total < store.total)
      || (d.id && store.id && d.id !== store.id);
    /* The dock and this store read the chat on their own. An answer that begins after what is here (the dock had the
       first ten messages, this store none yet) would leave them out for good: read the whole chat instead. */
    if (!fullReset && typeof d.total === 'number' && Array.isArray(d.items)
        && d.total - d.items.length > (needReset ? 0 : store.items.length)) {
      if (!store.catchingUp) {
        store.catchingUp = true;
        Promise.resolve(sync(true)).finally(() => { store.catchingUp = false; });
      }
      return { addedIds: [], changedIds: [], reset: false };
    }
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
    /* EventSource cannot send a header: the session cookie is what lets it in. The page token never goes into an address. */
    const url = '/api/chat/stream?since=' + store.total + '&rev=' + store.rev;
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

  function hasPendingAnalysis() {
    return store.items.some((it) => it && it.kind === 'card'
      && (it.state === 'busy' || (it.card === 'file' && it.data && it.data.analysis_state === 'running')));
  }

  function schedulePoll(ms) {
    clearTimeout(store.pollTimer);
    if (!listeners.size) return;
    const active = store.busy || store.pending || store.jobs.length || hasPendingAnalysis();
    const wait = ms != null ? ms : (active ? (store.es ? 1200 : 450) : ((typeof document !== 'undefined' && document.hidden) ? 6000 : 2500));
    store.pollTimer = setTimeout(() => {
      sync(false).finally(() => schedulePoll());
    }, wait);
  }

  /* ── Shared audio drag-and-drop / paste / folder helpers (used by HX.chat.mount, assistant.js & chat.js) ── */
  const AUDIO_DROP_EXT = /\.(wav|wave|bwf|aif|aiff|aifc|flac|mp3|m4a|ogg|oga|aac|opus|caf|w64)$/i;
  const SET_DROP_EXT = /\.(als|rpp|ardour)$/i;
  const VIDEO_DROP_EXT = /\.(mp4|mov|m4v|mkv|webm|avi)$/i;
  const DRM_DROP_EXT = /\.(m4p|aa|aax)$/i;

  function classifyFileName(name) {
    const n = String(name || '');
    if (DRM_DROP_EXT.test(n)) return 'drm';
    if (AUDIO_DROP_EXT.test(n)) return 'audio';
    if (SET_DROP_EXT.test(n)) return 'set';
    if (VIDEO_DROP_EXT.test(n)) return 'video';
    return 'unsupported';
  }

  function hasFileDrag(dt) {
    if (!dt) return false;
    try {
      const types = Array.from(dt.types || []);
      if (types.includes('Files') || types.includes('application/x-hypnomix-audio') || types.includes('text/uri-list')) return true;
      if (dt.files && dt.files.length > 0) return true;
    } catch (_) {}
    return false;
  }

  function readDirectoryEntry(entry) {
    return new Promise((resolve) => {
      if (!entry) { resolve([]); return; }
      if (entry.isFile && typeof entry.file === 'function') {
        entry.file((f) => resolve(f ? [f] : []), () => resolve([]));
        return;
      }
      if (entry.isDirectory && typeof entry.createReader === 'function') {
        const reader = entry.createReader();
        const collected = [];
        const readBatch = () => {
          reader.readEntries((entries) => {
            if (!entries || !entries.length) {
              Promise.all(collected.map(readDirectoryEntry)).then((nested) => resolve(nested.flat()));
              return;
            }
            for (let i = 0; i < entries.length; i++) collected.push(entries[i]);
            readBatch();
          }, () => resolve([]));
        };
        readBatch();
        return;
      }
      resolve([]);
    });
  }

  /* file:///Users/me/a%20b.wav -> /Users/me/a b.wav, file:///C:/Music/a.wav -> C:/Music/a.wav, file://nas/x.wav -> //nas/x.wav */
  function fileUriToPath(uri) {
    const m = /^file:\/\/([^/]*)(\/.*)$/i.exec(String(uri || '').trim());
    if (!m) return '';
    let p = m[2];
    try { p = decodeURIComponent(p); } catch (_) { /* a stray % in a name: taken as written */ }
    if (/^\/[A-Za-z][:|](\/|$)/.test(p)) return p[1] + ':' + p.slice(3);
    const hostName = m[1].toLowerCase();
    return hostName && hostName !== 'localhost' ? '//' + m[1] + p : p;
  }

  async function extractDropped(dt) {
    const files = [];
    const paths = [];
    const errors = [];
    if (!dt) return { files, paths, errors };

    /* 1. Internal HypnoDAW / Browser / Chat card drags carrying a file path */
    try {
      const hxRaw = dt.getData && dt.getData('application/x-hypnomix-audio');
      if (hxRaw) {
        try {
          const obj = JSON.parse(hxRaw);
          if (obj && obj.path) paths.push(String(obj.path));
          else if (Array.isArray(obj)) obj.forEach((x) => { if (x && x.path) paths.push(String(x.path)); else if (typeof x === 'string') paths.push(x); });
        } catch (_) {
          if (hxRaw.trim()) paths.push(hxRaw.trim());
        }
      }
    } catch (_) {}

    /* 2. Folder or file entries via webkitGetAsEntry (supports recursive folder drops) */
    const items = dt.items ? Array.from(dt.items) : [];
    const entries = [];
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (it && typeof it.webkitGetAsEntry === 'function') {
        const ent = it.webkitGetAsEntry();
        if (ent) entries.push(ent);
      }
    }
    if (entries.length) {
      const nested = await Promise.all(entries.map(readDirectoryEntry));
      nested.forEach((list, i) => {
        /* in a folder, notes, pictures and hidden files lie beside the audio: they are passed over, and only a folder
           without anything to use is worth a word */
        const dir = entries[i] && entries[i].isDirectory;
        const got = list.filter((f) => f && (!dir || (f.name[0] !== '.' && classifyFileName(f.name) !== 'unsupported')));
        if (dir && !got.length) errors.push("There is no audio in the folder '" + entries[i].name + "'. Audio files are .wav, .aiff, .flac, .mp3, .m4a and .ogg.");
        files.push(...got);
      });
    } else if (dt.files && dt.files.length) {
      Array.from(dt.files).forEach((f) => { if (f) files.push(f); });
    }

    /* 3. file:// URI drags from external hosts (e.g. Live / Studio browser) when no File objects present */
    if (!files.length && !paths.length && dt.getData) {
      try {
        const uriList = dt.getData('text/uri-list') || '';
        uriList.split(/\r?\n/).forEach((line) => {
          const p = fileUriToPath(line);
          if (p) paths.push(p);
        });
      } catch (_) {}
    }

    return { files, paths, errors };
  }

  function samplerToolRegistered() {
    return !!(HX.chatSuggest && typeof HX.chatSuggest.hasTool === 'function' && HX.chatSuggest.hasTool('slice_to_sampler'));
  }

  async function uploadSingleFile(file, opts) {
    const o = opts || {};
    const qs = new URLSearchParams();
    qs.set('name', file.name || 'audio.wav');
    if (o.note) qs.set('note', o.note);
    if (o.song) qs.set('song', o.song);
    if (o.samplerAvailable) qs.set('sampler', '1');
    if (o.batchMode) qs.set('batch', '1');
    const hdr = window.HX_TOKEN ? { 'X-Hypnomix': window.HX_TOKEN } : {};
    const resp = await fetch('/api/chat/attachments/upload?' + qs.toString(), {
      method: 'POST',
      headers: hdr,
      credentials: 'same-origin',
      body: file,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error((data && data.error) || ('Could not attach ' + (file.name || 'file')));
    }
    return data;
  }

  async function dropFilesAndPaths(payload, opts) {
    const o = opts || {};
    const files = (payload && Array.isArray(payload.files)) ? payload.files : [];
    const paths = (payload && Array.isArray(payload.paths)) ? payload.paths : [];
    const note = String(o.note || '').trim();
    const song = String(o.song || (HX.S && HX.S.session && HX.S.session.name) || '');
    const samplerAvailable = o.samplerAvailable != null ? !!o.samplerAvailable : samplerToolRegistered();
    const errors = (payload && Array.isArray(payload.errors)) ? payload.errors.slice() : [];
    const uploaded = [];
    const sets = [];
    const videos = [];

    if (paths.length) {
      try {
        const res = await apiPost('/api/chat/attachments/add', {
          paths,
          note,
          song,
          sampler_available: samplerAvailable,
        });
        if (res && Array.isArray(res.attachments)) uploaded.push(...res.attachments);
        if (res && Array.isArray(res.sets)) sets.push(...res.sets);
        if (res && Array.isArray(res.videos)) videos.push(...res.videos);
        if (res && Array.isArray(res.errors)) errors.push(...res.errors);
      } catch (e) {
        errors.push((e && e.message) || 'Could not attach dropped paths.');
      }
    }

    const audioCount = files.filter((f) => classifyFileName(f && f.name) === 'audio').length;
    const batchMode = audioCount > 1;
    const batchIds = [];

    for (let i = 0; i < files.length; i++) {
      const f = files[i];
      if (!f) continue;
      const kind = classifyFileName(f.name);
      if (kind === 'drm') {
        errors.push("'" + f.name + "' appears to be DRM-protected and can't be read. Export an unprotected copy (.wav, .aiff, .flac, .mp3, .m4a, .ogg) first.");
        continue;
      }
      if (kind === 'unsupported') {
        const dot = String(f.name || '').lastIndexOf('.');
        const ext = dot >= 0 ? f.name.slice(dot).toLowerCase() : '(no extension)';
        errors.push("'" + f.name + "' uses an unsupported format (" + ext + "). Drop audio files (.wav, .aiff, .flac, .mp3, .m4a, .ogg), a folder of audio files, or a set (.als, .rpp, .ardour).");
        continue;
      }
      try {
        const res = await uploadSingleFile(f, { note, song, samplerAvailable, batchMode });
        if (res && res.kind === 'set') sets.push(res);
        else if (res && res.kind === 'video') videos.push(res);
        else if (res && res.attachment) {
          uploaded.push(res.attachment);
          if (batchMode && res.attachment.id) batchIds.push(res.attachment.id);
        }
      } catch (e) {
        errors.push((e && e.message) || ('Could not attach ' + f.name));
      }
    }

    if (batchIds.length > 1) {
      try {
        await apiPost('/api/chat/attachments/batch-question', {
          ids: batchIds,
          note,
          sampler_available: samplerAvailable,
        });
      } catch (_) {}
    }

    await sync(false);
    return { ok: uploaded.length > 0 || sets.length > 0 || videos.length > 0, attachments: uploaded, sets, videos, errors };
  }

  /* ── Shared voice helpers (approve highlight-only safety, hands-free commands) ── */
  function highlightApproveIn(container) {
    if (!container || !container.querySelectorAll) return null;
    let btns = Array.from(container.querySelectorAll('button[data-approve], button[data-card-action="approve"]'))
      .filter((b) => b && !b.disabled);
    if (!btns.length) {
      btns = Array.from(container.querySelectorAll('button[data-card-action]'))
        .filter((b) => b && !b.disabled && b.getAttribute && (b.getAttribute('data-card-action') === 'approve' || b.getAttribute('data-approve') != null));
    }
    const target = btns[btns.length - 1] || null;
    if (!target) return null;
    if (target.classList) {
      target.classList.add('hx-voice-highlight');
      setTimeout(() => { try { target.classList.remove('hx-voice-highlight'); } catch (_) {} }, 3500);
    }
    if (typeof target.scrollIntoView === 'function') {
      try { target.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } catch (_) {}
    }
    if (typeof target.focus === 'function') {
      try { target.focus(); } catch (_) {}
    }
    return target;
  }

  const activeMounts = [];
  let lastSpokenAssistantId = '';

  /* ── Actions against the backend ── */
  let queueChain = Promise.resolve();
  function enqueueQueueCall(fn) {
    const next = queueChain.then(fn, fn);
    queueChain = next.catch(() => {});
    return next;
  }

  async function sendText(text, view, extra) {
    const clean = String(text || '').trim();
    if (!clean) return { ok: false };
    const payload = Object.assign({ op: 'add', text: clean, view: view || null }, extra || {});
    const r = await enqueueQueueCall(() => apiPost('/api/chat/queue', payload));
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
    const r = await enqueueQueueCall(() => apiPost('/api/chat/queue', { op, id, text, view }));
    if (op === 'send_now' || op === 'resend') {
      store.esBroken = false;
      ensureStream();
    }
    await sync(false);
    return r;
  }

  /* What a file's button promised and only the page can do: new tracks, the slices, the reference deck, the Remix view.
     Called once, with the answer to the click itself (a card that is drawn again does nothing). */
  async function cardFollowUp(card) {
    const d = (card && card.state === 'done' && card.data) || {};
    const act = d.action_taken;
    const files = Array.isArray(d.files) ? d.files
      : (d.name ? [{ name: d.name, path: d.import_path || d.sampler_path || '', url: d.url || '' }] : []);
    const paths = files.map((f) => f.path).filter(Boolean);
    try {
      if ((act === 'import' || act === 'remix') && paths.length && typeof HX.importAudio === 'function') {
        await HX.importAudio(paths, { beat: HX.pos ? HX.pos() : 0 });
        if (act === 'remix' && typeof HX.setView === 'function') HX.setView('remix');
      } else if (act === 'sampler' && HX.sliceSampler) {
        for (const f of files) if (f.path) await HX.sliceSampler.run({ path: f.path, name: f.name });
      } else if (act === 'reference' && HX.refDeck && typeof HX.refDeck.loadUrls === 'function') {
        await HX.refDeck.loadUrls(files);
      }
    } catch (e) {
      if (HX.toast) HX.toast('That did not work: ' + ((e && e.message) || e), 5000);
    }
  }

  /* a press that was refused while the question stays open (no AI to read typed words, or the card changed): the reason is
     said, or the press looks dead. A card that failed says it itself. */
  function cardRefused(r) {
    if (r && r.ok === false && r.why && (!r.card || r.card.state === 'open') && HX.toast) HX.toast(r.why, 6000);
  }

  async function cardAct(id, action, value, rev) {
    const r = await apiPost('/api/chat/card', { id, action, value, rev });
    if (r && r.card && r.card.id) {
      applyDelta({ changed: [r.card], items: [], total: store.total, rev: Math.max(store.rev, r.card.rev || 0) }, false);
      cardFollowUp(r.card);
    }
    cardRefused(r);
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
      onDropFiles: null,
      onVoiceCommand: null,
      onAttachPick: null,
      isRecording: null,
      onDuck: null,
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
    let editingQueueId = '', queueDraft = {}, resendDraft = {};
    let editingResend = '';
    let lastRows = [];
    let winStart = 0;
    let winEnd = 0;
    let dragDepth = 0;
    let voiceSettingsOpen = false;
    let voiceStatusMsg = '';
    let voiceStatusKind = ''; /* '' | 'live' | 'err' | 'warn' | 'info' */
    let metrics = { renders: 0, tokenUpdates: 0, lastTokenMs: 0 };

    const heightCache = new Map();
    const nodeById = new Map();
    const itemMetaById = new Map(); /* id -> { rev, kind } */

    host.innerHTML = '';
    const root = h('div.hx-chat.mode-' + mode, { 'data-chat-mode': mode, 'data-chat-view': view });

    const hotkeyLbl = (window.HXVoice && window.HXVoice.getHotkeyLabel) ? window.HXVoice.getHotkeyLabel() : '⌥⇧V';

    /* Optional header (used in full mode or standalone embeds); always displays PTT hotkey */
    const barThinkBtn = h('button.btn.sm.quiet', {
      type: 'button',
      'aria-pressed': String(store.showThinking),
      onclick: () => setShowThinking(!store.showThinking),
    }, store.showThinking ? 'Hide thinking' : 'Show thinking');
    const headerPttBadge = h('span.hx-ptt-badge', {
      title: 'Push-to-talk hotkey (hold to talk or tap to toggle; works while unfocused)',
      'data-ptt-hotkey': hotkeyLbl,
    }, '🎤 ' + hotkeyLbl);
    const bar = o.header ? h('div.hx-chat-bar', null,
      h('span.hx-chat-bar-title', null, typeof o.header === 'string' ? o.header : 'HypnoDAW Assistant'),
      h('div.hx-chat-bar-right', null,
        headerPttBadge,
        barThinkBtn,
        h('button.btn.sm.quiet', { type: 'button', onclick: () => (o.onNewChat ? o.onNewChat() : newChat()) }, 'New chat')))
      : h('div.hx-chat-subbar', null,
        headerPttBadge,
        h('span.hx-chat-subbar-hint', null, 'Drop audio or press ' + hotkeyLbl + ' to talk'));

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

    const dropOverlay = h('div.hx-drop-overlay', { hidden: true, role: 'region', 'aria-label': 'Drop audio files into chat' },
      h('div.hx-drop-overlay-box', null,
        h('b', null, 'Drop audio files, a folder, or a set'),
        h('span', null, 'WAV, AIFF, FLAC, MP3, M4A, OGG · copies to assistant/attachments/ (originals untouched)')));

    const trayEl = h('div.hx-chat-tray');
    const voiceBarEl = h('div.hx-voice-bar', { hidden: true, role: 'status', 'aria-live': 'polite' });
    const voiceSettingsEl = h('div.hx-voice-settings', { hidden: true, role: 'region', 'aria-label': 'Voice settings' });
    const slashMenu = h('div.palette.hx-slash-menu', { role: 'listbox', 'aria-label': 'Slash commands', hidden: true });
    const inputEl = h('input.hx-chat-input', {
      type: 'text',
      placeholder: 'Ask anything, drop audio, or type / for commands…',
      'aria-label': 'Message the Assistant',
      spellcheck: 'false',
    });
    const voiceBtn = h('button.btn.sm.hx-voice-btn', {
      type: 'button',
      'aria-label': 'Voice input (' + hotkeyLbl + ')',
      'aria-pressed': 'false',
      title: 'Talk to Assistant — hold or tap ' + hotkeyLbl,
      onclick: () => triggerVoiceToggle(),
    }, '🎤');
    const voiceOptBtn = h('button.btn.sm.hx-voice-opt-btn', {
      type: 'button',
      'aria-label': 'Voice settings',
      'aria-expanded': 'false',
      title: 'Voice settings (auto-send, mic, ducking, replies aloud)',
      onclick: () => toggleVoiceSettings(),
    }, '⚙');
    const attachFileInput = h('input', {
      type: 'file',
      multiple: true,
      accept: '.wav,.aif,.aiff,.flac,.mp3,.m4a,.ogg,.als,.rpp,.ardour,.mp4,.mov,.webm',
      hidden: true,
      'aria-hidden': 'true',
    });
    attachFileInput.addEventListener('change', () => {
      const fl = attachFileInput.files ? Array.from(attachFileInput.files) : [];
      attachFileInput.value = '';
      if (fl.length) handleDropFiles({ files: fl, paths: [] });
    });
    const attachBtn = h('button.btn.sm.hx-attach-btn', {
      type: 'button',
      'aria-label': 'Attach audio or set…',
      title: 'Attach audio files, folder, or set…',
      onclick: () => {
        if (typeof o.onAttachPick === 'function') o.onAttachPick();
        else if (attachFileInput && typeof attachFileInput.click === 'function') attachFileInput.click();
      },
    }, 'Attach…');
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
      voiceSettingsEl,
      voiceBarEl,
      attachFileInput,
      h('div.hx-chat-composer-inner', null,
        h('div.hx-chat-input-row', null, attachBtn, inputEl, voiceBtn, voiceOptBtn, stopBtn, sendBtn))) : null;

    if (bar) root.append(bar);
    root.append(scrollEl, trayEl);
    if (composer) root.append(composer);
    root.append(dropOverlay);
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
              onclick: () => { if (editingResend === it.id) return; editingResend = it.id; resendDraft = { text: it.text || '' }; openResendInline(box); },
            }, 'Edit & resend'));
          box.append(actRow);
          if (editingResend === it.id) openResendInline(box);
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
        const live = st.pending && st.pending.id === it.id, w = askWords(it);
        const reply = (ok, choice) => apiPost('/api/chat/answer', { id: it.id, ok, digest: ok ? it.digest : undefined, choice })
          .catch((e) => { if (HX.toast) HX.toast((e && e.message) || 'Your answer did not arrive.', 3600); }).then(() => sync(false));
        const box = h('div.hx-card' + (live ? '.hx-card-open' : '.hx-card-done'), { role: 'region', 'aria-label': w.title },
          h('div.hx-card-h', null, h('b.hx-card-title', null, w.title)),
          h('div.hx-card-body', null, it.summary ? h('p.hx-card-q', null, it.summary) : null,
            w.all ? h('details.hx-ask-all', { open: !it.summary }, h('summary', null, w.allName), h('pre', null, w.all)) : null),
          h('div.hx-card-f', null, live && w.note ? h('small.hx-ask-note', null, w.note) : null,
            live ? h('div.hx-card-actions', null,
              w.yes.map((y) => h('button.btn.sm.hx-card-btn.pri', { type: 'button', onclick: () => reply(true, y.value) }, y.label)),
              h('button.btn.sm.hx-card-btn.quiet', { type: 'button', onclick: () => reply(false) }, w.no))
              : h('span.hx-card-result', null, w.said)));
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

    function openResendInline(box) {
      const ta = h('textarea', { 'aria-label': 'Edit your message' });
      const sendEdited = h('button.btn.sm.hx-card-btn.pri', {
        type: 'button',
        onclick: () => {
          const val = (ta.value || '').trim();
          if (!val) { ta.focus(); return; }
          editingResend = '';
          if (typeof o.onQueueOp === 'function') o.onQueueOp('resend', '', val, view);
          else queueOp('resend', '', val, view);
        },
      }, 'Resend');
      const cancelBtn = h('button.btn.sm.hx-card-btn.quiet', {
        type: 'button',
        onclick: () => { editingResend = ''; editBox.remove(); },
      }, 'Cancel');
      const editBox = h('div.hx-resend-box', null, ta, h('div.hx-msg-actions', null, sendEdited, cancelBtn));
      box.append(editBox);
      editField(ta, resendDraft, () => sendEdited.click(), () => cancelBtn.click());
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

    /* Where the chat stands when new things came: at the end. But when several open cards came since the person last did
       something here, and they do not fit, it starts at the first of them (with the message that brings them), or a person
       would begin at the last card. */
    let knownRows = new Set();
    let freshFrom = '';
    const caughtUp = () => { freshFrom = ''; };
    ['pointerdown', 'wheel', 'keydown', 'click'].forEach((ev) => scrollEl.addEventListener(ev, caughtUp, { capture: true, passive: true }));
    function noteFresh(rows) {
      if (freshFrom && !rows.some((r) => r.rowId === freshFrom)) freshFrom = '';
      if (!freshFrom) {
        const one = rows.find((r) => !knownRows.has(r.rowId));
        freshFrom = one ? one.rowId : '';
      }
      knownRows = new Set(rows.map((r) => r.rowId));
    }
    function pinEnd(rows) {
      const from = freshFrom ? rows.findIndex((r) => r.rowId === freshFrom) : -1;
      let i = rows.length;
      while (from >= 0 && i > from && rows[i - 1].kind === 'card' && (rows[i - 1].item.state || 'open') === 'open') i--;
      const cards = rows.length - i;
      if (cards > 1 && i > from && rows[i - 1].kind === 'assistant') i--;
      const first = cards > 1 ? nodeById.get(rows[i].rowId) : null;
      if (first && first.getBoundingClientRect) {
        const top = first.getBoundingClientRect().top - scrollEl.getBoundingClientRect().top + scrollEl.scrollTop;
        if (scrollEl.scrollHeight - top > scrollEl.clientHeight + NEAR_BOTTOM) {
          stick = false;
          scrollEl.scrollTop = Math.max(0, top - 8);
          jumpBtn.hidden = false;
          return;
        }
      }
      pinBottom();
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
        pinEnd(rows);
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
            h('span', null, 'Stopped, so these wait: they go out after your next message.'),
            h('button.hx-mini-btn', {
              type: 'button',
              onclick: () => (o.onQueueOp ? o.onQueueOp('clear') : queueOp('clear')),
            }, 'Clear queue')));
        }
        qItems.forEach((qm) => {
          if (editingQueueId === qm.id) {
            const editIn = h('input.hx-choice-other-in', { type: 'text', value: qm.text, 'aria-label': 'Edit queued message' });
            const saveBtn = h('button.hx-mini-btn', {
              type: 'button',
              onclick: () => {
                const v = (editIn.value || '').trim();
                editingQueueId = '';
                if (v) (o.onQueueOp ? o.onQueueOp('edit', qm.id, v) : queueOp('edit', qm.id, v));
                else renderTray(currentState());
              },
            }, 'Save');
            editField(editIn, queueDraft, () => saveBtn.click(), () => { editingQueueId = ''; renderTray(currentState()); });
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
                onclick: () => { editingQueueId = qm.id; queueDraft = { text: qm.text }; renderTray(currentState()); },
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
      noteFresh(lastRows);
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

    /* ── Voice input, hands-free commands, PTT & record-arm guard ── */
    function setVoiceBar(msg, kind) {
      voiceStatusMsg = String(msg || '');
      voiceStatusKind = kind || '';
      if (!voiceBarEl) return;
      voiceBarEl.innerHTML = '';
      voiceBarEl.className = 'hx-voice-bar' + (voiceStatusKind ? ' st-' + voiceStatusKind : '');
      voiceBarEl.hidden = !voiceStatusMsg;
      if (voiceStatusMsg) {
        if (voiceStatusKind === 'live') voiceBarEl.append(h('i.hx-voice-dot', { 'aria-hidden': 'true' }));
        voiceBarEl.append(h('span.hx-voice-msg', null, voiceStatusMsg));
        if (voiceStatusKind === 'err' || voiceStatusKind === 'warn' || voiceStatusKind === 'info') {
          voiceBarEl.append(h('button.hx-mini-btn', { type: 'button', 'aria-label': 'Dismiss voice message', onclick: () => setVoiceBar('', '') }, '×'));
        }
      }
    }

    function syncVoiceControls() {
      const V = window.HXVoice;
      const blocked = !!(V && V.isBlockedByRecording && V.isBlockedByRecording({ isRecording: o.isRecording }));
      const live = !!(V && V.isListening && V.isListening());
      if (voiceBtn) {
        voiceBtn.disabled = blocked;
        voiceBtn.classList.toggle('listening', live);
        voiceBtn.classList.toggle('disabled-rec', blocked);
        voiceBtn.setAttribute('aria-pressed', String(live));
        voiceBtn.title = blocked
          ? (V.recordBlockedMessage ? V.recordBlockedMessage() : 'Voice paused while recording')
          : (live ? ('Listening… click or press ' + hotkeyLbl + ' to send') : ('Talk to Assistant — hold or tap ' + hotkeyLbl));
      }
      if (blocked && live && V.stopIfRecording) {
        V.stopIfRecording({ isRecording: o.isRecording });
        setVoiceBar(V.recordBlockedMessage(), 'warn');
      }
    }

    function renderVoiceSettings() {
      const V = window.HXVoice;
      if (!voiceSettingsEl) return;
      voiceSettingsEl.hidden = !voiceSettingsOpen;
      if (voiceOptBtn) voiceOptBtn.setAttribute('aria-expanded', String(voiceSettingsOpen));
      if (!voiceSettingsOpen) return;
      voiceSettingsEl.innerHTML = '';
      if (!V) {
        voiceSettingsEl.append(h('div.hx-voice-set-note', null, 'Voice input script is not loaded.'));
        return;
      }
      const mkCheck = (label, checked, onChange) => {
        const cb = h('input', { type: 'checkbox', checked: !!checked });
        cb.checked = !!checked;
        cb.addEventListener('change', () => onChange(cb.checked));
        return h('label.hx-voice-set-row', null, cb, h('span', null, label));
      };
      const modeSel = h('select.hx-voice-select', { 'aria-label': 'Push-to-talk hotkey mode' },
        h('option', { value: 'hold', selected: V.getPttMode() === 'hold' }, 'Hold ' + hotkeyLbl + ' to talk (tap toggles)'),
        h('option', { value: 'toggle', selected: V.getPttMode() === 'toggle' }, 'Tap ' + hotkeyLbl + ' to start / stop'));
      modeSel.value = V.getPttMode();
      modeSel.addEventListener('change', () => V.setPttMode(modeSel.value));

      const micSel = h('select.hx-voice-select', { 'aria-label': 'Voice microphone (separate from DAW record input)' },
        h('option', { value: V.getVoiceMicId() }, V.getVoiceMicLabel()));
      micSel.addEventListener('change', () => {
        const opt = micSel.options && micSel.options[micSel.selectedIndex];
        V.setVoiceMic(micSel.value, opt ? opt.textContent : '');
      });
      if (typeof V.listMics === 'function') {
        V.listMics().then((mics) => {
          if (!voiceSettingsOpen) return;
          const cur = V.getVoiceMicId();
          micSel.innerHTML = '';
          mics.forEach((m) => {
            const op = h('option', { value: m.deviceId, selected: m.deviceId === cur }, m.label);
            micSel.append(op);
          });
          micSel.value = cur;
        }).catch(() => {});
      }

      voiceSettingsEl.append(
        h('div.hx-voice-set-head', null,
          h('b', null, 'Voice input · ' + hotkeyLbl),
          h('button.hx-mini-btn', { type: 'button', onclick: () => { voiceSettingsOpen = false; renderVoiceSettings(); } }, 'Done')),
        mkCheck('Auto-send when I pause (off = review before sending)', V.isAutoSend(), (on) => V.setAutoSend(on)),
        mkCheck('Duck playback while talking', V.isDuckEnabled(), (on) => V.setDuckEnabled(on)),
        mkCheck('Read replies aloud (barge-in on speech)', V.isSpeakEnabled(), (on) => V.setSpeakEnabled(on)),
        h('div.hx-voice-set-field', null, h('span', null, 'Hotkey mode'), modeSel),
        h('div.hx-voice-set-field', null, h('span', null, 'Voice mic (separate from DAW record input)'), micSel),
        h('div.hx-voice-set-note', null, V.privacyNotice())
      );
    }

    function toggleVoiceSettings() {
      voiceSettingsOpen = !voiceSettingsOpen;
      renderVoiceSettings();
    }

    function executeVoiceCommand(parsed) {
      if (!parsed) return false;
      if (parsed.cmd === 'approve_highlight') {
        const btn = highlightApproveIn(root);
        setVoiceBar(
          btn
            ? 'Approve highlighted — click Approve or press Enter to apply (voice never auto-applies).'
            : 'No open Approve button right now — voice never auto-applies changes.',
          'info'
        );
        if (typeof o.onVoiceCommand === 'function') o.onVoiceCommand(parsed);
        return true;
      }
      if (typeof o.onVoiceCommand === 'function' && o.onVoiceCommand(parsed) === true) {
        setVoiceBar('Voice command: ' + parsed.label, 'info');
        return true;
      }
      const st = currentState();
      const openAb = (st.items || []).slice().reverse().find((it) => it && it.kind === 'card' && it.card === 'ab' && it.state === 'open');
      if (parsed.cmd === 'play_a' || parsed.cmd === 'play_b') {
        const side = parsed.cmd === 'play_a' ? 'a' : 'b';
        const btn = root.querySelector('.hx-card-ab.hx-card-open [data-ab-side="' + side + '"]');
        if (btn && typeof btn.click === 'function') btn.click();
        else if (openAb && typeof o.playAB === 'function') o.playAB(side, openAb);
        setVoiceBar('Voice command: ' + parsed.label, 'info');
        return true;
      }
      if (parsed.cmd === 'stop_playback') {
        if (openAb && typeof o.stopAB === 'function') o.stopAB(openAb);
        else if (HX.chatCards && HX.chatCards.stopLocalAudio) HX.chatCards.stopLocalAudio();
        if (typeof HX.stop === 'function') HX.stop();
        setVoiceBar('Voice command: Stopped playback', 'info');
        return true;
      }
      if (parsed.cmd === 'skip' && openAb) {
        if (typeof o.onCardAction === 'function') o.onCardAction(openAb, 'skip', null);
        else cardAct(openAb.id, 'skip', null, openAb.rev);
        setVoiceBar('Voice command: Skipped', 'info');
        return true;
      }
      if (parsed.cmd === 'next') {
        const openFix = (st.items || []).slice().reverse().find((it) => it && it.kind === 'card' && it.card === 'fixlist' && it.state === 'open');
        const nextRow = openFix && openFix.data && Array.isArray(openFix.data.rows) && openFix.data.rows.find((r) => !r.state || r.state === 'open');
        if (openFix && nextRow) {
          if (typeof o.onCardAction === 'function') o.onCardAction(openFix, 'open', nextRow.id);
          else cardAct(openFix.id, 'open', nextRow.id, openFix.rev);
        }
        setVoiceBar('Voice command: Next', 'info');
        return true;
      }
      if (parsed.cmd === 'louder' || parsed.cmd === 'softer') {
        const delta = Number(parsed.deltaDb) || (parsed.cmd === 'louder' ? 2 : -2);
        /* only what the chat plays: a word that was misheard must never move a fader of the song */
        if (HX.chatCards && HX.chatCards.nudgePreviewVolume) setVoiceBar('Voice command: ' + HX.chatCards.nudgePreviewVolume(delta), 'info');
        return true;
      }
      return false;
    }

    function handleVoiceTranscript(txt) {
      const clean = String(txt || '').trim();
      if (!clean) return { handled: false };
      const V = window.HXVoice;
      const parsed = V && V.parseCommand ? V.parseCommand(clean) : null;
      if (parsed) {
        if (inputEl) inputEl.value = '';
        executeVoiceCommand(parsed);
        return { handled: true, command: parsed };
      }
      const auto = !V || !V.isAutoSend || V.isAutoSend();
      if (!auto) {
        if (inputEl) {
          inputEl.value = clean;
          if (typeof inputEl.focus === 'function') inputEl.focus();
        }
        setVoiceBar('Review your spoken message and press Enter to send.', 'info');
        return { handled: true, review: true, text: clean };
      }
      if (inputEl) inputEl.value = '';
      setVoiceBar('', '');
      sendFromComponent(clean, { spoken: true });
      return { handled: true, sent: true, text: clean };
    }

    function triggerVoiceToggle(opts) {
      const V = window.HXVoice;
      if (!V) {
        setVoiceBar('Voice input is not supported in this host. Open HypnoDAW, Chrome, Edge, or Safari.', 'err');
        return false;
      }
      if (V.isListening()) {
        V.stop(false);
        syncVoiceControls();
        return false;
      }
      if (V.isBlockedByRecording && V.isBlockedByRecording({ isRecording: o.isRecording })) {
        setVoiceBar(V.recordBlockedMessage(), 'warn');
        syncVoiceControls();
        return false;
      }
      const ok = V.start({
        isRecording: o.isRecording,
        onDuck: o.onDuck,
        forceDuck: !!(opts && opts.ptt),
        onStart: () => {
          syncVoiceControls();
          setVoiceBar('Listening… speak now (' + hotkeyLbl + ')', 'live');
        },
        onStatus: (msg) => {
          setVoiceBar(msg || ('Listening… speak now (' + hotkeyLbl + ')'), 'live');
        },
        onPartial: (txt) => {
          if (inputEl) inputEl.value = txt;
          setVoiceBar('Hearing: “' + txt + '”', 'live');
        },
        onFinal: (txt) => {
          syncVoiceControls();
          handleVoiceTranscript(txt);
        },
        onEnd: () => {
          syncVoiceControls();
          if (voiceStatusKind === 'live') setVoiceBar('', '');
        },
        onError: (msg) => {
          syncVoiceControls();
          setVoiceBar(msg || 'Voice input failed.', 'err');
        },
      });
      syncVoiceControls();
      return ok;
    }

    /* ── Drag-and-drop audio files / folders / sets & paste onto the whole chat ── */
    async function handleDropFiles(payload) {
      const note = inputEl ? String(inputEl.value || '').trim() : '';
      if (typeof o.onDropFiles === 'function') {
        const res = await o.onDropFiles(payload, { note, view });
        if (res && Array.isArray(res.errors) && res.errors.length) {
          setVoiceBar(res.errors[0], 'err');
        }
        return res;
      }
      setVoiceBar('Attaching dropped files…', 'info');
      const res = await dropFilesAndPaths(payload, { note });
      if (res && res.ok && note && inputEl) inputEl.value = '';
      if (res && Array.isArray(res.errors) && res.errors.length) {
        setVoiceBar(res.errors.join(' '), 'err');
      } else if (res && res.sets && res.sets.length && !res.attachments.length) {
        setVoiceBar('“' + res.sets[0].name + '” is a whole project: open it with File → Open Set….', 'info');
      } else {
        setVoiceBar('', '');
      }
      return res;
    }

    root.addEventListener('dragenter', (e) => {
      if (!hasFileDrag(e.dataTransfer)) return;
      e.preventDefault();
      dragDepth++;
      dropOverlay.hidden = false;
      root.classList.add('hx-drag-over');
    });
    root.addEventListener('dragover', (e) => {
      if (!hasFileDrag(e.dataTransfer)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
      dropOverlay.hidden = false;
      root.classList.add('hx-drag-over');
    });
    root.addEventListener('dragleave', (e) => {
      if (dragDepth <= 0) return;
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) {
        dropOverlay.hidden = true;
        root.classList.remove('hx-drag-over');
      }
    });
    root.addEventListener('drop', (e) => {
      if (!hasFileDrag(e.dataTransfer)) return;
      e.preventDefault();
      e.stopPropagation();
      dragDepth = 0;
      dropOverlay.hidden = true;
      root.classList.remove('hx-drag-over');
      extractDropped(e.dataTransfer).then((payload) => {
        if ((payload.files && payload.files.length) || (payload.paths && payload.paths.length) || (payload.errors && payload.errors.length)) {
          handleDropFiles(payload);
        }
      });
    });
    root.addEventListener('paste', (e) => {
      const cd = e && e.clipboardData;
      if (!cd || !cd.files || !cd.files.length) return;
      e.preventDefault();
      handleDropFiles({ files: Array.from(cd.files), paths: [] });
    });

    function sendFromComponent(text, sendOpts) {
      const clean = String(text || '').trim();
      if (!clean) return;
      if (clean.startsWith('/') && HX.chatSlash) {
        const res = HX.chatSlash.execute(clean, slashCtx());
        if (res && res.handled) return;
      }
      stick = true;
      caughtUp();
      jumpBtn.hidden = true;
      if (typeof o.onSend === 'function') o.onSend(clean, view, sendOpts || {});
      else sendText(clean, view, sendOpts && sendOpts.spoken ? { spoken: true } : null).catch(() => {});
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

    const onStore = (st, info) => {
      render(info);
      /* Optional reply-aloud for newly finished assistant replies */
      if (window.HXVoice && window.HXVoice.isSpeakEnabled && window.HXVoice.isSpeakEnabled() && st && Array.isArray(st.items)) {
        for (let i = st.items.length - 1; i >= 0; i--) {
          const it = st.items[i];
          if (it && it.kind === 'assistant' && !it.live && !it.replaced && it.id && it.id !== lastSpokenAssistantId) {
            if (info && !info.reset && (info.addedIds.includes(it.id) || info.changedIds.includes(it.id))) {
              lastSpokenAssistantId = it.id;
              if ((it.text || '').trim()) window.HXVoice.speak(it.text);
            }
            break;
          }
        }
      }
    };
    listeners.add(onStore);

    /* Push-to-talk global hotkey (works while chat is unfocused; only topmost mounted chat handles it) */
    const pttCtrl = (window.HXVoice && window.HXVoice.createPttController)
      ? window.HXVoice.createPttController({
        onStart: (p) => triggerVoiceToggle(p),
        onStop: () => { if (window.HXVoice && window.HXVoice.isListening()) window.HXVoice.stop(false); },
      })
      : null;
    const mountEntry = { root, triggerVoiceToggle, syncVoiceControls, pttCtrl };
    activeMounts.push(mountEntry);
    const isTopMount = () => activeMounts[activeMounts.length - 1] === mountEntry;
    const onWinKeyDown = (e) => {
      if (!mounted || !pttCtrl || !isTopMount()) return;
      pttCtrl.onKeyDown(e);
    };
    const onWinKeyUp = (e) => {
      if (!mounted || !pttCtrl || !isTopMount()) return;
      pttCtrl.onKeyUp(e);
    };
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('keydown', onWinKeyDown);
      window.addEventListener('keyup', onWinKeyUp);
    }
    if (typeof HX.on === 'function') {
      HX.on('transport', syncVoiceControls);
      HX.on('param', syncVoiceControls);
    }

    if (!Array.isArray(o.localItems)) {
      if (!store.items.length && !store.syncInFlight) sync(true);
      schedulePoll();
    }
    syncVoiceControls();
    render({ reset: true });

    return {
      unmount() {
        mounted = false;
        const idx = activeMounts.indexOf(mountEntry);
        if (idx >= 0) activeMounts.splice(idx, 1);
        if (typeof window !== 'undefined' && typeof window.removeEventListener === 'function') {
          window.removeEventListener('keydown', onWinKeyDown);
          window.removeEventListener('keyup', onWinKeyUp);
        }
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
        syncVoiceControls();
        render(info || { reset: false });
      },
      triggerVoice: (opts) => triggerVoiceToggle(opts),
      handleVoiceTranscript,
      handleDropFiles,
      syncVoiceControls,
      getEl: () => root,
      getMetrics: () => Object.assign({ renderedNodes: streamEl.childNodes.length, totalRows: lastRows.length }, metrics),
    };
  }

  HX.chatDrop = {
    classifyFileName,
    hasFileDrag,
    extractDropped,
    fileUriToPath,
    uploadSingleFile,
    dropFilesAndPaths,
  };

  /* the words of a question that waits for a yes. One place, so that no page says less about what is sent or done than another */
  function askWords(it) {
    const what = it.what || '', daw = what === 'daw', hear = what === 'listen', scan = what === 'scan', budget = what === 'budget', measure = what === 'measure', part = what === 'part';
    const plain = daw || scan || measure, no = plain ? 'Cancel' : budget ? 'Stop here' : 'Don’t';
    const label = plain ? 'Approve' : budget ? 'Keep going' : hear ? 'Send it' : part ? 'Make it' : 'Run it';
    const opts = Array.isArray(it.options) ? it.options : [];
    const a = it.answer;
    return {
      title: it.title || (daw ? it.tool || 'Proposed change' : scan ? 'Save the session and scan it' : budget ? 'This message has used a lot: keep going?' : measure ? 'Measure the mix' : hear ? 'Listen to the song' : part ? 'Make a part for your song' : 'Run a HypnoMix command'),
      yes: opts.length ? opts.map((x) => ({ label: x.label, value: x.value })) : [{ label: hear && it.here ? 'Let it listen' : label }], no,
      note: hear ? (it.here ? 'stays on this computer' : 'only this leaves your computer') : daw ? 'Nothing changes until you approve.' : '',
      all: budget || measure ? '' : daw ? (it.tool || '') + ' ' + JSON.stringify(it.arguments || {}, null, 1) : it.text || '',
      allName: hear ? 'Details: the file, the question, ' + (it.here ? 'the model' : 'the service, the cost') : daw ? 'The exact call to the engine' : 'The exact command',
      said: a === 'declined' ? (hear ? 'Not sent' : budget ? 'Stopped' : 'Cancelled · nothing changed')
        : a === 'expired' ? (hear ? 'Expired unanswered · nothing was sent' : 'Expired unanswered · nothing changed')
        : a === 'sending' ? 'Approved · sending it to the engine…'
        : a === 'failed' || a === 'partial' ? 'Approved, but it did not work: ' + (it.error || 'it failed')
        : !a ? 'Not waiting any more' : hear ? (it.here ? 'You let it listen' : 'You sent it') : budget ? 'You said keep going' : 'Approved · done',
    };
  }

  HX.chat = {
    askWords,
    mount,
    sync,
    subscribe,
    applyDelta,
    sendText,
    stop,
    queueOp,
    cardAct,
    cardFollowUp,
    cardRefused,
    jobAct,
    newChat,
    highlightApproveIn,
    getState: () => store,
    getShowThinking: () => store.showThinking,
    setShowThinking,
    toggleThinking: () => setShowThinking(!store.showThinking),
    buildDisplayRows,
    md,
    fmtMs,
    editField,
  };
})();
