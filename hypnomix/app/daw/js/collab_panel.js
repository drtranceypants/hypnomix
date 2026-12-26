/* HypnoDAW · Share with bandmates
   A side panel that prepares the song's parts, makes a link and QR code for phones, shows who is connected, brings takes in on new
   tracks and lists comments. The fields are built once and only the changing parts are redrawn, so the
   regular refresh never wipes what you are typing or moves the keyboard focus. */
(function () {
  'use strict';
  const HX = window.HX || (window.HX = {});

  const API = '/api/daw/collab';
  const REFRESH_MS = 6000;
  const AUDIO_MS = 500;   // how often to ask how far the parts are
  const QR_PX = 140;   // the whole white box: the code brings its own white edge

  /* What each kind of link can really do. Phones only allow the microphone on a secure (HTTPS) page. */
  const MODES = {
    lan: {
      label: 'Studio Wi-Fi',
      where: 'Same Wi-Fi',
      caps: [['Listen and practice', true], ['Notes', true], ['Phone recording', false]],
      note: "For phones on the same Wi-Fi, while HypnoDAW is open. Bandmates hear the song, mute parts to practise and leave notes. Phones can't record on this link.",
    },
    remote: {
      label: 'Remote Bandmates',
      where: 'Anywhere',
      caps: [['Listen and practice', true], ['Notes', true], ['Phone recording', true]],
      note: 'For bandmates anywhere, with recording on the phone. It needs a collab site that somebody runs: type its address and its host key. You get both from the person who runs it.',
    },
  };

  const RATINGS = {
    'keep-my-feel': 'Keep My Feel',
    'too-robotic': 'Too Robotic',
    'love-it': 'Love It',
  };

  let drawer = null;
  let ui = null;
  let refreshTimer = null;
  let opener = null;

  const state = {
    mode: 'lan', // 'lan' | 'remote'; loadSetup() changes it when a collab site is set up on this computer
    sessionId: '',
    sharedMode: '',
    canRecord: false,
    shareUrl: '',
    mobileUrl: '',
    lanUrl: '',
    remoteUrl: '',
    qrSvg: '',
    watching: false,
    busy: false,
    audio: null, // the parts being prepared or uploaded: {id, state, phase, message, progress}
    offerSilent: false,
    soundNotes: [],
    soundParts: 0,
    polling: false,
    peers: [],
    comments: [],
    takes: [],
    pending: {}, // take id -> why it is still waiting
    warning: '',
    lastError: '',
  };

  function authHeaders() {
    const hdrs = { 'Content-Type': 'application/json' };
    const token = window.HX_TOKEN;
    if (token && !/^__/.test(token)) hdrs['X-Hypnomix'] = token;
    return hdrs;
  }

  /* The key this song really has, or undefined so it is left out of the request. The stand-in shown for a song that
     names no key (_keyDefault) is not sent. Same wording as the later updates from app.js (HX.getSongKey). */
  const NO_KEY = ['key not set', 'not set', 'unknown', 'none', 'off', 'scale: off', 'n/a', '-', '\u2014'];
  function currentSongKey(sess) {
    if (!sess || sess._keyDefault) return undefined;
    const now = typeof HX.getSongKey === 'function' ? HX.getSongKey() : null;
    if (now && now.scaleId === 'none') return undefined;
    const raw = (now && now.label) || sess.key;
    if (typeof raw !== 'string') return undefined;
    const key = raw.replace(/[\u0000-\u001f\u007f<>]/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 24).trim();
    return key && NO_KEY.indexOf(key.toLowerCase()) < 0 ? key : undefined;
  }

  /* The bars of a song that does not keep one tempo, for the bandmates' page (readTempoMap in daw/mobile/js/audio-engine.js):
     { map, bpm }. map is [[second, beat, BPM, beats in a bar, note value of a beat], …] with the beats counted from 0, bpm the
     tempo on average. Every beat's second is read from the grid (js/tempogrid.js), and only the ones where the spacing of the
     beats changes are kept. Null when one tempo and the time signature say it all, or when the bars can't be written so. */
  const MAX_TEMPO_POINTS = 2000;
  function songTempoMap() {
    const G = HX.grid, sess = HX.S && HX.S.session;
    if (!sess || !G || typeof G.get !== 'function') return null;
    const tm = G.get(), raw = G.map || {};
    const placed = (raw.tempos || []).concat(raw.meters || []).map((p) => (p.bbt && p.bbt.bar) || p.bar || 1);
    const songEnd = HX.timeOps && HX.timeOps.songEndBeats ? HX.timeOps.songEndBeats() : 0;
    const lastBar = Math.max(1, ...placed, Math.ceil(HX.barOf(songEnd)) - 1);
    const beats = [], turns = [0];                       /* turns: the beats a time signature starts at */
    let was = null;
    for (let bar = 1; bar <= lastBar; bar++) {
      const m = tm.meterAtBar(bar), n = m.divisionsPerBar;
      if (!Number.isInteger(n) || n < 1 || n > 64 || [1, 2, 4, 8, 16, 32, 64].indexOf(m.noteValue) < 0 || beats.length > 50000) return null;
      if (was && (was.divisionsPerBar !== n || was.noteValue !== m.noteValue)) turns.push(beats.length);
      for (let d = 0; d < n; d++) beats.push({ q: tm.barToBeat(bar) + d * m.divQ, m });
      was = m;
    }
    beats.push({ q: tm.barToBeat(lastBar + 1), m: was });
    beats.forEach((b) => { b.sec = tm.beatToSec(b.q); });
    /* from one kept beat to the next, every beat between them lies within `off` seconds of the straight line */
    const thin = (off) => {
      const keep = [0], last = beats.length - 1;
      let from = 0, lo = -Infinity, hi = Infinity, turn = 1;
      for (let i = 1; i <= last; i++) {
        const slope = (sec) => (sec - beats[from].sec) / (i - from), s = slope(beats[i].sec);
        if (s < lo || s > hi) { from = i - 1; keep.push(from); lo = -Infinity; hi = Infinity; i--; continue; }
        lo = Math.max(lo, slope(beats[i].sec - off)); hi = Math.min(hi, slope(beats[i].sec + off));
        if (i === turns[turn] && i < last) { from = i; keep.push(i); lo = -Infinity; hi = Infinity; turn++; }
      }
      return keep.concat(last);
    };
    let kept = thin(1e-4);
    for (let off = 5e-4; kept.length > MAX_TEMPO_POINTS && off < 5e-3; off *= 2) kept = thin(off);
    if (kept.length > MAX_TEMPO_POINTS) return null;
    if (kept.length === 2 && was.noteValue === 4) return null;
    const round = (v, d) => Math.round(v * d) / d;
    const bpmFrom = (a, b) => ((b.q - a.q) * 60) / (b.sec - a.sec);
    const map = kept.map((at, i) => {
      const b = beats[at], next = beats[kept[i + 1]];
      return [round(b.sec, 1e6), at, round(next ? bpmFrom(b, next) : tm.bpmAt(b.q), 1e3), b.m.divisionsPerBar, b.m.noteValue];
    });
    const first = beats[G.pickup() ? beats[0].m.divisionsPerBar : 0];
    return { map, bpm: round(bpmFrom(first, beats[beats.length - 1]), 100) };
  }

  function currentSessionInfo() {
    const sess = (HX.S && HX.S.session) || {};
    const meter = sess.meter || sess.sig || sess.timeSig || [];
    return {
      title: String(sess.name || sess.title || 'HypnoDAW Session'),
      bpm: Number(sess.tempo || sess.bpm) || 120,
      key: currentSongKey(HX.S && HX.S.session),
      timeSigNum: Number(meter[0] || sess.timeSigNum) || 4,
      timeSigDen: Number(meter[1] || sess.timeSigDen) || 4,
    };
  }

  function fmtTime(sec) {
    const tenths = Math.round(Math.max(0, Number(sec) || 0) * 10);
    const m = Math.floor(tenths / 600);
    return `${m}:${((tenths % 600) / 10).toFixed(1).padStart(4, '0')}`;
  }

  function jumpToTime(sec) {
    if (typeof HX.locate === 'function') {
      try { HX.locate(HX.secToBeats(Math.max(0, Number(sec) || 0))); } catch (_) { /* no session open */ }
    }
    if (HX.emit) HX.emit('session');
  }

  function notify(msg) {
    if (typeof HX.toast === 'function') HX.toast(msg);
  }

  function copyText(text, label) {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text)
        .then(() => notify(`${label} copied`))
        .catch(() => notify(`${label}: ${text}`));
    } else {
      notify(`${label}: ${text}`);
    }
  }

  async function api(path, payload) {
    let res;
    try {
      res = await fetch(API + path, {
        method: payload === undefined ? 'GET' : 'POST',
        headers: authHeaders(),
        body: payload === undefined ? undefined : JSON.stringify(payload),
      });
    } catch (_) {
      throw new Error("HypnoDAW isn't answering. Check that it is still running.");
    }
    let data = null;
    try { data = await res.json(); } catch (_) { /* not JSON: handled below */ }
    if (!res.ok || !data || data.ok === false) {
      throw new Error((data && data.error) || `Something went wrong (error ${res.status}).`);
    }
    return data;
  }

  const messageOf = (err) => String((err && err.message) || err);

  function takeSession(session) {
    if (!session) return;
    state.peers = session.activePeers || [];
    state.comments = session.comments || [];
    state.takes = session.takes || [];
  }

  /* The song the link on show was made for. Its takes and notes belong to that song, so the panel lets go of the link
     when another song is opened. */
  let linkSong = null;
  const songNow = () => ({
    folder: (HX.songParts && HX.songParts.folder && HX.songParts.folder()) || '',
    title: currentSessionInfo().title,
  });
  const sameSong = (a, b) => (a.folder && b.folder ? a.folder === b.folder : a.title === b.title);

  function songMayHaveChanged() {
    if (!linkSong || !state.sessionId) return;
    const now = songNow();
    if (sameSong(linkSong, now)) { linkSong = now; return; }   // it may have a new name, or a folder it had not yet
    linkSong = null;
    clearInterval(refreshTimer);
    Object.assign(state, {
      sessionId: '', sharedMode: '', canRecord: false, shareUrl: '', mobileUrl: '', lanUrl: '', remoteUrl: '', qrSvg: '',
      watching: false, offerSilent: false, soundNotes: [], soundParts: 0, peers: [], comments: [], takes: [], pending: {},
      warning: '', lastError: '',
    });
    ui.note.value = '';
    render();
    if (!drawer.hidden) findLastLink();
  }
  if (HX.on) HX.on('session', songMayHaveChanged);

  /* What this computer is set up for: once, before the first link. A choice the person made stays. */
  let setup = null;
  let modeChosen = false;
  function loadSetup() {
    if (!setup) {
      setup = api('/status').then((s) => {
        if (!modeChosen && MODES[s.defaultMode]) state.mode = s.defaultMode;
        if (s.remoteReady && !ui.remoteUrl.value) ui.remoteUrl.value = s.remoteBaseUrl || '';
        if (s.hasHostKey) ui.hostKey.placeholder = 'Already set on this computer';
        render();
      }).catch(() => { setup = null; });   // asked again next time
    }
    return setup;
  }

  /* The page was loaded again, or HypnoDAW was started again: the song's last link that still opens comes back, with its
     notes, ratings and takes. A Studio Wi-Fi link lives as long as the app runs, a Remote Bandmates link longer. */
  let looking = false;
  async function findLastLink() {
    if (state.sessionId || state.busy || looking) return;
    looking = true;
    try {
      const song = songNow();
      const last = (await api('/sessions')).sessions.find((s) => s.opens && !s.otherSong && s.title === song.title);
      if (!last) return;
      const { session } = await api(`/sessions/${encodeURIComponent(last.id)}`);
      const { qrSvg } = await api(`/qr?url=${encodeURIComponent(session.mobileUrl)}`);
      const now = await api('/status');
      if (state.sessionId || state.busy || !sameSong(song, songNow())) return;   // a new link, or another song, meanwhile
      linkSong = song;
      if (!modeChosen) state.mode = session.mode;
      Object.assign(state, {
        sessionId: last.id,
        sharedMode: session.mode,
        canRecord: session.mode === 'remote' && /^https:/.test(session.remoteBaseUrl || ''),
        shareUrl: session.shareUrl || '',
        mobileUrl: session.mobileUrl || '',
        lanUrl: session.lanUrl || '',
        remoteUrl: session.remoteUrl || '',
        qrSvg: qrSvg || '',
        soundParts: (session.stems || []).length,
        watching: Boolean(now.watching && now.watchSessionId === last.id),
      });
      if (!ui.note.value) ui.note.value = session.hostNote || '';
      takeSession(session);
      startRefreshLoop();
      render();
    } catch (_) { /* no link to show: a new one can be made */ } finally { looking = false; }
  }

  const pause = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

  /* The colours the tracks have here, so a part looks the same on the phone */
  function trackColors() {
    const out = {};
    const all = (HX.allTracks ? HX.allTracks() : (HX.S && HX.S.tracks)) || [];
    all.forEach((t) => { if (t && /^#[0-9a-f]{6}$/i.test(t.color || '')) out[t.id] = t.color; });
    return out;
  }

  /* The song's parts, prepared by the app. Returns the finished job, or null when it was cancelled. */
  async function prepareAudio(payload) {
    const { mode, passcode, remoteUrl, adminKey } = payload;
    let job = (await api('/audio', { mode, passcode, remoteUrl, adminKey, colors: trackColors() })).audio;
    let misses = 0;
    for (;;) {
      state.audio = job;
      render();
      if (job.state === 'cancelled' || job.phase === 'cancelled') return null;
      if (job.state === 'failed') {
        state.offerSilent = true;
        throw new Error(job.error);
      }
      if (job.state === 'done') return job;
      await pause(AUDIO_MS);
      try {
        job = (await api(`/audio/${job.id}`)).audio;
        misses = 0;
      } catch (err) {
        misses += 1;
        if (misses > 5) throw err;
      }
    }
  }

  /* While the parts go up to a collab site, the same address says how far they are */
  async function followUpload(id, sharing) {
    let over = false;
    const end = () => { over = true; };
    sharing.then(end, end);
    while (!over) {
      await pause(AUDIO_MS);
      if (over) return;
      try {
        const job = (await api(`/audio/${id}`)).audio;
        if (over) return;
        if (job.phase === 'uploading') { state.audio = job; render(); }
      } catch (_) { /* the link is ready, or the next try tells */ }
    }
  }

  async function cancelShare() {
    const job = state.audio;
    if (!job) return;
    ui.cancel.disabled = true;
    try {
      const res = (await api(`/audio/${job.id}/cancel`, {})).audio;
      if (job.phase !== 'uploading') state.audio = res;
    } catch (_) { /* it has just finished */ }
    render();
  }

  async function shareNow(opts) {
    if (state.busy) return null;
    const o = opts || {};
    ensureDrawer();
    if (!o.mode) await loadSetup();
    if (state.busy) return null;
    const typed = (el) => el.value.trim();
    const mode = o.mode || state.mode;
    const info = currentSessionInfo();
    const tempo = songTempoMap();
    if (tempo) { info.bpm = tempo.bpm; info.tempoMap = tempo.map; }
    const song = songNow();
    const payload = Object.assign({}, info, {
      title: o.title || info.title,
      bpm: o.bpm || info.bpm,
      mode,
      passcode: o.passcode !== undefined ? o.passcode : typed(ui.passcode),
      hostNote: o.hostNote !== undefined ? o.hostNote : typed(ui.note),
    });
    if (mode === 'remote') {
      payload.remoteUrl = o.remoteUrl || typed(ui.remoteUrl) || undefined;
      payload.publishRemote = true;
      payload.adminKey = typed(ui.hostKey) || undefined;
    }
    state.busy = true;
    state.lastError = '';
    state.offerSilent = false;
    render();
    try {
      if (o.withoutSound) {
        payload.withoutSound = true;
      } else {
        const audio = await prepareAudio(payload);
        if (!audio) {
          notify('Stopped. No link was made.');
          return null;
        }
        payload.audioId = audio.id;
      }
      const sharing = api('/share', payload);
      if (payload.audioId && mode === 'remote') followUpload(payload.audioId, sharing);
      const data = await sharing;
      if (!sameSong(song, songNow())) {
        notify(`The link for “${song.title}” is ready. Open that song again to see it.`);
        return data;
      }
      linkSong = song;
      Object.assign(state, {
        sessionId: data.id || '',
        mode: data.mode || mode,
        sharedMode: data.mode || mode,
        canRecord: Boolean(data.connection && data.connection.canRecord),
        shareUrl: data.shareUrl || '',
        mobileUrl: data.mobileUrl || '',
        lanUrl: data.lanUrl || '',
        remoteUrl: data.remoteUrl || '',
        qrSvg: data.qrSvg || '',
        warning: data.warning || '',
        soundNotes: data.soundNotes || [],
        soundParts: ((data.session && data.session.stems) || []).length,
        watching: false,
        pending: {},
        peers: [],
        comments: [],
        takes: [],
      });
      takeSession(data.session);
      startRefreshLoop();
      notify(state.warning || 'Link and QR code ready');
      if (HX.emit) HX.emit('collab:shared', data);
      return data;
    } catch (err) {
      state.lastError = messageOf(err);
      return null;
    } finally {
      state.busy = false;
      state.audio = null;
      render();
    }
  }

  async function pollNow() {
    if (!state.sessionId || state.polling) return null;
    state.polling = true;
    state.lastError = '';
    render();
    try {
      const res = await api('/poll', {
        sessionId: state.sessionId,
        dropOnNewLane: true,
        passcode: ui.passcode.value.trim() || undefined,
      });
      takeSession(res.session);
      state.pending = {};
      (res.pending || []).forEach((p) => { state.pending[p.takeId] = p.reason || ''; });
      state.lastError = res.remoteError || '';
      const placed = Number(res.newCount) || 0;
      const waiting = Number(res.pendingCount) || 0;
      if (placed) {
        notify(placed === 1 ? '1 take added on a new track' : `${placed} takes added on new tracks`);
        if (HX.emit) HX.emit('session');
      } else if (waiting) {
        notify(waiting === 1 ? '1 take is waiting to be added' : `${waiting} takes are waiting to be added`);
      } else if (!state.lastError) {
        notify('No new takes yet');
      }
      return res;
    } catch (err) {
      state.lastError = messageOf(err);
      return null;
    } finally {
      state.polling = false;
      render();
    }
  }

  async function toggleWatch() {
    if (!state.sessionId) return;
    try {
      const res = await api('/watch', {
        action: state.watching ? 'stop' : 'start',
        sessionId: state.sessionId,
        intervalSec: 5,
      });
      state.watching = Boolean(res.watching);
      state.lastError = '';
      notify(state.watching ? 'New takes will be added as they arrive' : 'Takes are no longer added automatically');
    } catch (err) {
      state.lastError = messageOf(err);
    }
    render();
  }

  async function refreshSessionState() {
    if (!state.sessionId || !drawer || drawer.hidden) return;
    const id = state.sessionId;
    try {
      const data = await api(`/sessions/${encodeURIComponent(id)}`);
      if (id !== state.sessionId) return; // a new link was made meanwhile
      const before = state.takes.filter((t) => t.laneDropped).length;
      takeSession(data.session);
      // Auto-add works in the background: redraw the arrangement when it has added something
      if (state.watching && state.takes.filter((t) => t.laneDropped).length > before && HX.emit) HX.emit('session');
      render();
    } catch (_) {
      // one missed refresh is not worth an error message
    }
  }

  function startRefreshLoop() {
    clearInterval(refreshTimer);
    refreshTimer = setInterval(refreshSessionState, REFRESH_MS);
  }

  /* An element with a class and children. Text goes in as text, never as HTML. */
  function make(tag, className, ...children) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    el.append(...children.map((c) => (c instanceof Node ? c : String(c == null ? '' : c))));
    return el;
  }

  /* The panel's fixed markup. Nothing is filled in here: words that change are put in as text by render(). */
  const SHELL = document.createElement('template');
  SHELL.innerHTML = `
    <div class="hx-collab-head">
      <span class="hx-collab-head-title" id="hxCollabTitle" tabindex="-1">Share with bandmates</span>
      <button type="button" class="hx-collab-close" id="hxCollabClose" aria-label="Close" title="Close">
        <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>
        </svg>
      </button>
    </div>
    <div class="hx-collab-body">
      <div>
        <div class="hx-collab-mode-seg" role="group" aria-label="Who is this link for?">
          <button type="button" class="hx-collab-seg-btn" data-collab-mode="lan"></button>
          <button type="button" class="hx-collab-seg-btn" data-collab-mode="remote"></button>
        </div>
        <ul class="hx-collab-caps" id="hxCollabCaps" aria-label="What this link can do"></ul>
        <p class="hx-collab-mode-note" id="hxCollabModeNote" aria-live="polite"></p>
      </div>

      <div class="hx-collab-fields">
        <label class="hx-collab-field">
          <span>Note for bandmates (optional)</span>
          <input id="hxCollabHostNote" class="hx-collab-input" type="text" maxlength="500" placeholder="Two vocal takes in the chorus, please">
        </label>
        <div class="hx-collab-field">
          <label for="hxCollabPasscode">Passcode (optional)</label>
          <div class="hx-collab-pass-row">
            <input id="hxCollabPasscode" class="hx-collab-input hx-collab-passcode" type="password" maxlength="64" autocomplete="new-password" autocapitalize="off" spellcheck="false" placeholder="At least 6 characters">
            <button type="button" class="hx-collab-btn" id="hxCollabPassShow" aria-pressed="false" aria-controls="hxCollabPasscode">Show</button>
          </div>
        </div>
        <div class="hx-collab-remote" id="hxCollabRemoteFields" hidden>
          <label class="hx-collab-field">
            <span>Collab site address</span>
            <input id="hxCollabRemoteUrl" class="hx-collab-input" type="url" autocapitalize="off" spellcheck="false" placeholder="https://">
          </label>
          <label class="hx-collab-field">
            <span>Host key of that site (not kept)</span>
            <input id="hxCollabHostKey" class="hx-collab-input" type="password" autocomplete="off" autocapitalize="off" spellcheck="false">
          </label>
        </div>
      </div>

      <button type="button" class="hx-collab-primary" id="hxCollabGenerate"></button>

      <div class="hx-collab-busy" id="hxCollabBusy" hidden>
        <div class="hx-collab-busy-row">
          <span id="hxCollabBusyText" role="status"></span>
          <button type="button" class="hx-collab-btn" id="hxCollabCancel"></button>
        </div>
        <div class="hx-collab-bar" id="hxCollabBar" role="progressbar" aria-label="Making the link" aria-valuemin="0" aria-valuemax="100"><i></i></div>
        <p class="hx-collab-mode-note" id="hxCollabBusyNote"></p>
      </div>

      <div class="hx-collab-err" id="hxCollabErr" role="alert" hidden></div>
      <button type="button" class="hx-collab-btn" id="hxCollabSilent" hidden>Make the link without sound</button>
      <div id="hxCollabQr"></div>

      <div class="hx-collab-section">
        <div class="hx-collab-sec-head">
          <span>Connected</span>
          <span class="hx-collab-count" id="hxCollabPeerCount">0</span>
        </div>
        <div class="hx-collab-peers" id="hxCollabPeers"></div>
      </div>

      <div class="hx-collab-section">
        <div class="hx-collab-sec-head">
          <span>Takes</span>
          <div class="hx-collab-sec-acts">
            <button type="button" class="hx-collab-mini" id="hxCollabPoll">Get takes</button>
            <button type="button" class="hx-collab-mini" id="hxCollabWatch" aria-pressed="false" title="Add new takes to the session as they arrive">Auto-add</button>
          </div>
        </div>
        <div class="hx-collab-list" id="hxCollabTakes"></div>
      </div>

      <div class="hx-collab-section">
        <div class="hx-collab-sec-head">
          <span>Comments</span>
          <span class="hx-collab-count" id="hxCollabCommentCount">0</span>
        </div>
        <div class="hx-collab-list" id="hxCollabComments"></div>
      </div>
    </div>`;

  function ensureDrawer() {
    if (drawer) return drawer;
    const el = document.createElement('section');
    el.id = 'collabPanelDrawer';
    el.className = 'hx-collab-drawer';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-labelledby', 'hxCollabTitle');
    el.hidden = true;
    el.append(document.importNode(SHELL.content, true));
    document.body.appendChild(el);
    drawer = el;
    const $ = (id) => el.querySelector(`#${id}`);
    ui = {
      note: $('hxCollabHostNote'), passcode: $('hxCollabPasscode'), passShow: $('hxCollabPassShow'),
      remoteFields: $('hxCollabRemoteFields'), remoteUrl: $('hxCollabRemoteUrl'), hostKey: $('hxCollabHostKey'),
      modeNote: $('hxCollabModeNote'), caps: $('hxCollabCaps'), generate: $('hxCollabGenerate'), err: $('hxCollabErr'), qr: $('hxCollabQr'),
      peers: $('hxCollabPeers'), peerCount: $('hxCollabPeerCount'), takes: $('hxCollabTakes'),
      comments: $('hxCollabComments'), commentCount: $('hxCollabCommentCount'),
      busy: $('hxCollabBusy'), busyText: $('hxCollabBusyText'), busyNote: $('hxCollabBusyNote'), bar: $('hxCollabBar'),
      cancel: $('hxCollabCancel'), silent: $('hxCollabSilent'),
      poll: $('hxCollabPoll'), watch: $('hxCollabWatch'),
      modes: Array.from(el.querySelectorAll('[data-collab-mode]')),
    };

    ui.modes.forEach((btn) => {
      const m = MODES[btn.dataset.collabMode];
      btn.append(make('span', '', m.label), ' ', make('small', '', m.where));
    });
    $('hxCollabClose').addEventListener('click', close);
    ui.modes.forEach((btn) => btn.addEventListener('click', () => { modeChosen = true; state.mode = btn.dataset.collabMode; render(); }));
    ui.passShow.addEventListener('click', () => {
      const show = ui.passcode.type === 'password';
      ui.passcode.type = show ? 'text' : 'password';
      ui.passShow.textContent = show ? 'Hide' : 'Show';
      ui.passShow.setAttribute('aria-pressed', String(show));
    });
    ui.generate.addEventListener('click', () => shareNow());
    ui.silent.addEventListener('click', () => shareNow({ withoutSound: true }));
    ui.cancel.addEventListener('click', () => cancelShare());
    ui.poll.addEventListener('click', () => pollNow());
    ui.watch.addEventListener('click', () => toggleWatch());
    // These parts are redrawn, so their buttons are handled here
    el.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-jump-sec], [data-copy]');
      if (!btn) return;
      if (btn.dataset.jumpSec !== undefined) jumpToTime(btn.dataset.jumpSec);
      else if (btn.dataset.copy === 'mobile') copyText(state.mobileUrl, 'Phone link');
      else copyText(state.shareUrl || state.remoteUrl, 'Computer link');
    });
    return drawer;
  }

  /* Only touch the page when something changed: keeps focus, scroll position and text selection. */
  const drawn = new WeakMap();
  function redraw(el, data, build) {
    const key = JSON.stringify(data);
    if (drawn.get(el) === key) return;
    drawn.set(el, key);
    el.replaceChildren(...build());
  }
  function setText(el, text) {
    if (el.textContent !== text) el.textContent = text;
  }

  const muted = (text) => make('div', 'hx-collab-muted', text);

  function peerEl(p) {
    const color = /^#[0-9a-f]{6}$/i.test(p.color || '') ? p.color : '#f5a623';
    const doing = p.state === 'recording' ? 'recording' : p.state === 'playing' ? 'playing' : 'connected';
    const name = String(p.name || 'Bandmate').trim() || 'Bandmate';
    const avatar = make('i', 'hx-collab-avatar', initials(name));
    avatar.setAttribute('aria-hidden', 'true');
    avatar.style.background = color;
    avatar.style.color = inkOn(color);
    const el = make('span', `hx-collab-peer is-${doing}`, avatar, make('span', 'hx-collab-peer-name', name), ' ', make('small', '', doing));
    el.title = `${name}: ${doing}`;
    return el;
  }

  /* One or two letters, whole characters only (a name may start with an emoji or an accented letter) */
  function initials(name) {
    const words = name.split(/\s+/).filter(Boolean);
    const first = (w) => Array.from(w)[0] || '';
    return (first(words[0] || '') + (words.length > 1 ? first(words[words.length - 1]) : '')).toUpperCase();
  }

  /* Black or white, whichever reads better on the bandmate's own colour */
  function inkOn(hex) {
    const lin = [1, 3, 5].map((i) => {
      const c = parseInt(hex.slice(i, i + 2), 16) / 255;
      return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2] > 0.179 ? '#000000' : '#ffffff';
  }

  /* Yes or no in words too: the mark and its colour are not the only sign */
  function capEl([label, can]) {
    const svg = svgEl('svg', { width: 12, height: 12, viewBox: '0 0 12 12', fill: 'none', 'aria-hidden': 'true' });
    svg.append(svgEl('path', {
      d: can ? 'M2.5 6.5l2.5 2.5 4.5-5.5' : 'M3 3l6 6M9 3l-6 6',
      stroke: 'currentColor', 'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round',
    }));
    return make('li', `hx-collab-cap ${can ? 'is-yes' : 'is-no'}`, svg, make('span', '', can ? label : 'No ' + label.toLowerCase()));
  }

  function svgEl(tag, attrs) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    Object.keys(attrs).forEach((k) => el.setAttribute(k, String(attrs[k])));
    return el;
  }

  /* The QR picture from the app, built again from the few shapes and settings it is made of; anything else is left out */
  const QR_ATTRS = ['viewBox', 'width', 'height', 'fill', 'd', 'shape-rendering', 'role', 'aria-label'];
  function qrPicture(text) {
    const root = new DOMParser().parseFromString(text, 'image/svg+xml').documentElement;
    if (!root || root.localName !== 'svg') return '';
    const copy = (from) => {
      const attrs = {};
      QR_ATTRS.forEach((k) => { if (from.hasAttribute(k)) attrs[k] = from.getAttribute(k); });
      return svgEl(from.localName, attrs);
    };
    const svg = copy(root);
    Array.from(root.children).forEach((c) => { if (c.localName === 'rect' || c.localName === 'path') svg.append(copy(c)); });
    return svg;
  }

  /* Whole screen pixels per QR square: sharp edges, and easier for a phone to read */
  function sizeQr() {
    const svg = ui.qr.querySelector('.hx-collab-qr-box svg');
    const squares = svg ? Number(String(svg.getAttribute('viewBox') || '').split(/\s+/)[2]) : 0;
    if (!(squares > 0)) return;
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    const size = String((Math.max(1, Math.floor((QR_PX * dpr) / squares)) * squares) / dpr);
    if (svg.getAttribute('width') === size) return;
    svg.setAttribute('width', size);
    svg.setAttribute('height', size);
  }

  function takeEl(t, why) {
    const status = t.laneDropped ? 'Added' : why ? 'Waiting' : 'New';
    const main = make('div', 'hx-collab-row-main', make('strong', '', t.trackName), ' ', make('small', '', `by ${t.performerName == null ? '' : t.performerName}`));
    if (why) main.append(make('div', 'hx-collab-why', why));
    return make('div', 'hx-collab-row', main, make('span', `hx-collab-tag ${t.laneDropped ? 'is-ok' : ''}`.trim(), status));
  }

  function commentEl(c) {
    const jump = button('hx-collab-jump', fmtTime(c.timeSec));
    jump.dataset.jumpSec = String(Number(c.timeSec) || 0);
    jump.title = 'Go to this place';
    const el = make('div', 'hx-collab-note', make('div', 'hx-collab-note-top', make('strong', '', c.author || 'Bandmate'), jump));
    if (Object.prototype.hasOwnProperty.call(RATINGS, c.rating || '')) el.append(make('span', `hx-collab-feel is-${c.rating}`, RATINGS[c.rating]));
    el.append(make('div', 'hx-collab-note-body', c.text));
    return el;
  }

  function button(className, label) {
    const el = make('button', className, label);
    el.type = 'button';
    return el;
  }

  function copyButton(what, label) {
    const el = button('hx-collab-btn', label);
    el.dataset.copy = what;
    return el;
  }

  function qrEls() {
    if (!state.qrSvg) return [];
    const hint = state.canRecord
      ? 'Scan with a phone camera to listen, leave notes and record.'
      : state.sharedMode === 'remote'
        ? "Scan with a phone camera to listen and leave notes. Recording needs an https:// address."
        : 'Scan with a phone on this Wi-Fi to listen and leave notes. Works while HypnoDAW is open.';
    const kind = (state.sharedMode === 'remote' ? 'Remote' : 'Wi-Fi') + (state.canRecord ? ' · recording on' : ' · listen and leave notes');
    const url = make('div', 'hx-collab-url mono', state.mobileUrl);
    url.title = state.mobileUrl;
    const card = make('div', 'hx-collab-qr-card',
      make('div', 'hx-collab-qr-frame', make('div', 'hx-collab-qr-box', qrPicture(state.qrSvg))),
      make('div', 'hx-collab-qr-meta',
        make('span', `hx-collab-link-kind ${state.canRecord ? 'can-record' : ''}`.trim(), kind),
        make('div', 'hx-collab-qr-hint', hint),
        url,
        make('div', 'hx-collab-copy-row', copyButton('mobile', 'Copy phone link'), copyButton('desktop', 'Copy computer link'))));
    const out = state.warning ? [make('div', 'hx-collab-err', state.warning), card] : [card];
    if (state.soundParts) out.push(muted(['The parts are a copy of the song as it is now. When you change the song, make a new link.', ...state.soundNotes].join(' ')));
    return out;
  }

  function render() {
    ensureDrawer();
    ui.modes.forEach((btn) => {
      const on = btn.dataset.collabMode === state.mode;
      btn.classList.toggle('on', on);
      btn.setAttribute('aria-pressed', String(on));
    });
    setText(ui.modeNote, MODES[state.mode].note);
    redraw(ui.caps, state.mode, () => MODES[state.mode].caps.map(capEl));
    ui.remoteFields.hidden = state.mode !== 'remote';

    ui.generate.disabled = state.busy;
    const job = state.busy ? state.audio : null;
    ui.busy.hidden = !job;
    if (job) {
      const uploading = job.phase === 'uploading';
      const pct = Math.round((job.progress || 0) * 100);
      setText(ui.busyText, job.message || (job.phase === 'cancelled' ? 'Stopping…' : 'Making the link…'));
      setText(ui.cancel, uploading ? 'Stop the upload' : 'Cancel');
      ui.cancel.disabled = job.phase === 'cancelled';
      setText(ui.busyNote, uploading ? 'You can go on working.'
        : 'Preparing the parts. You can go on working, but the song can only play between two parts.');
      ui.bar.setAttribute('aria-valuenow', String(pct));
      ui.bar.firstElementChild.style.width = `${pct}%`;
    }
    ui.silent.hidden = !state.offerSilent || state.busy;
    setText(ui.generate, state.busy ? 'Making the link…' : state.sessionId ? 'Make a new link and QR code' : 'Make a link and QR code');

    ui.err.hidden = !state.lastError;
    setText(ui.err, state.lastError);
    redraw(ui.qr, [state.qrSvg, state.warning, state.soundNotes, state.soundParts, state.canRecord, state.sharedMode, state.mobileUrl], qrEls);
    sizeQr();

    setText(ui.peerCount, String(state.peers.length));
    redraw(ui.peers, state.peers.map((p) => [p.name, p.color, p.state]), () => (
      state.peers.length ? state.peers.map(peerEl) : [muted('Nobody is connected yet.')]));

    ui.poll.disabled = !state.sessionId || state.polling;
    setText(ui.poll, state.polling ? 'Getting takes…' : 'Get takes');
    ui.watch.disabled = !state.sessionId;
    ui.watch.classList.toggle('on', state.watching);
    ui.watch.setAttribute('aria-pressed', String(state.watching));
    setText(ui.watch, state.watching ? 'Auto-add on' : 'Auto-add');
    const whyWaiting = (t) => (t.laneDropped ? '' : state.pending[t.id] || '');
    redraw(ui.takes, state.takes.map((t) => [t.trackName, t.performerName, Boolean(t.laneDropped), whyWaiting(t)]), () => (state.takes.length
      ? state.takes.map((t) => takeEl(t, whyWaiting(t)))
      : [muted('Takes from bandmates are added on new tracks. Nothing you have recorded is changed.')]));

    setText(ui.commentCount, String(state.comments.length));
    redraw(ui.comments, state.comments.map((c) => [c.author, c.timeSec, c.rating, c.text]), () => (state.comments.length
      ? state.comments.slice().reverse().map(commentEl)
      : [muted('Comments and ratings from bandmates show here.')]));
  }

  function onEscape(e) {
    if (HX.modalOpen && HX.modalOpen()) return;   // a dialog over the panel closes first
    if (e.key === 'Escape' && !e.defaultPrevented && drawer && !drawer.hidden) close();
  }

  function open() {
    const d = ensureDrawer();
    if (HX.closeOtherStudioDrawers) HX.closeOtherStudioDrawers('collab');
    if (d.hidden) {
      opener = document.activeElement;
      document.addEventListener('keydown', onEscape);   // listens only while the panel is open
    }
    d.hidden = false;
    render();
    loadSetup().then(findLastLink);
    // The title: read out by a screen reader, Tab goes on from there, and Space still plays the song
    const title = d.querySelector('#hxCollabTitle');
    if (title) title.focus({ preventScroll: true });
    if (state.sessionId) {
      refreshSessionState();
      startRefreshLoop();
    }
  }

  function close() {
    if (!drawer || drawer.hidden) return;
    const hadFocus = drawer.contains(document.activeElement);
    drawer.hidden = true;
    document.removeEventListener('keydown', onEscape);
    clearInterval(refreshTimer);
    if (hadFocus && opener && opener.isConnected && typeof opener.focus === 'function') opener.focus();
  }

  function toggle() {
    if (ensureDrawer().hidden) open();
    else close();
  }

  HX.collab = {
    open,
    close,
    toggle,
    shareNow,
    pollNow,
    toggleWatch,
    getState: () => Object.assign({}, state),
  };
})();
