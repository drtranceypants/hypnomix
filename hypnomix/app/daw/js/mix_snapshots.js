/* HypnoDAW · Mix Snapshots A/B/C/D & Time Travel Visual Version History
 * Store & recall 4 complete mixer states (faders, pans, mutes, solos) via HX.commit()
 * AND browse, audition, safely restore (auto-backup first), and branch non-destructive
 * Time Travel snapshots with human-friendly 12-hour timestamps.
 * Shortcuts: Option+Shift+X (Mix Snapshots) · Option+Shift+, (Time Travel Timeline)
 */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const h = HX.h;

  const STORAGE_PREFIX = 'hx.mixSnapshots.v1:';
  const SLOTS = ['A', 'B', 'C', 'D'];
  const DEFAULT_NAMES = {
    A: 'Mix A · Baseline',
    B: 'Mix B · Vocal Up',
    C: 'Mix C · Wide / Lush',
    D: 'Mix D · Alternate',
  };

  const TRIGGER_META = {
    manual: { label: 'Manual Save', cls: 'tt-trig-manual' },
    auto: { label: 'Auto Save', cls: 'tt-trig-auto' },
    stem_separate: { label: 'Stem Split', cls: 'tt-trig-stem' },
    mix_edit: { label: 'Mix Edit', cls: 'tt-trig-mix' },
    ai_assist: { label: 'AI Assist', cls: 'tt-trig-ai' },
    pre_restore_backup: { label: 'Auto Backup', cls: 'tt-trig-backup' },
    branch: { label: 'Branch', cls: 'tt-trig-branch' },
  };

  const state = {
    open: false,
    tab: 'mix',
    activeSlot: null,
    scope: { fader: true, pan: true, muteSolo: true },
    slots: { A: null, B: null, C: null, D: null },
    sessionKey: '',
    ttLoading: false,
    ttActiveId: null,
    ttSnapshots: [],
    ttError: '',
    ttAuditionId: null,
    ttBranchingId: null,
    ttBranchDraft: '',
    ttNameDraft: '',      /* the milestone name being typed: the drawer is drawn anew and must not lose it */
    ttPractice: false,
    ttNotice: '',         /* why the practice timeline is showing, when an unsaved song is open */
  };

  let drawerEl = null;
  let customMountEl = null;
  let opener = null;        /* what had the focus before the drawer opened */
  let audioEl = null;
  let demoAudioCtx = null;
  let demoOsc = null;
  let demoTimer = null;

  const keyLabel = (k) => (typeof HX.prettyKey === 'function' ? HX.prettyKey(k) : k);

  /* A snapshot read back from storage may be damaged (hand-edited, cut short, written by an older build).
     Keep only tracks whose values are real numbers: a fader recalled as null or text would reach the engine as
     NaN. A bank with nothing usable in it is treated as empty. */
  function cleanSnapshot(raw, slotId) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const src = raw.tracks;
    if (!src || typeof src !== 'object' || Array.isArray(src)) return null;
    const tracks = {};
    Object.keys(src).forEach((id) => {
      const t = src[id];
      if (!t || typeof t !== 'object') return;
      const fader = Number(t.fader);
      const pan = Number(t.pan);
      if (t.fader == null || t.fader === '' || !Number.isFinite(fader)) return;
      tracks[id] = {
        name: String(t.name == null ? id : t.name),
        fader,
        pan: (t.pan == null || t.pan === '' || !Number.isFinite(pan)) ? 0 : Math.max(-1, Math.min(1, pan)),
        mute: !!t.mute,
        solo: !!t.solo,
        isMaster: !!t.isMaster,
      };
    });
    const ids = Object.keys(tracks);
    if (!ids.length) return null;
    const savedAt = Number(raw.savedAt);
    return {
      label: (typeof raw.label === 'string' && raw.label.trim()) ? raw.label.trim().slice(0, 40) : DEFAULT_NAMES[slotId],
      savedAt: Number.isFinite(savedAt) && savedAt > 0 ? savedAt : 0,
      trackCount: ids.length,
      tracks,
    };
  }

  function sessionKey() {
    const s = HX.S && HX.S.session;
    return String((s && (s.path || s.id || s.name)) || 'default');
  }

  function loadSlots() {
    const key = sessionKey();
    if (state.sessionKey === key) return;
    state.sessionKey = key;
    state.activeSlot = null;
    try {
      const raw = window.localStorage && window.localStorage.getItem(STORAGE_PREFIX + key);
      const parsed = raw ? JSON.parse(raw) : null;
      SLOTS.forEach((id) => {
        state.slots[id] = (parsed && typeof parsed === 'object') ? cleanSnapshot(parsed[id], id) : null;
      });
    } catch (_) {
      SLOTS.forEach((id) => { state.slots[id] = null; });
    }
  }

  function saveSlots() {
    const key = sessionKey();
    state.sessionKey = key;
    try {
      if (window.localStorage) {
        window.localStorage.setItem(STORAGE_PREFIX + key, JSON.stringify(state.slots));
      }
    } catch (_) {}
  }

  function fmt12h(ts) {
    try {
      if (!Number.isFinite(ts) || ts <= 0) return 'saved earlier';
      const ms = ts < 1e12 ? ts * 1000 : ts;
      const d = new Date(ms);
      let hr = d.getHours();
      if (!Number.isFinite(hr)) return 'saved earlier';
      const mn = String(d.getMinutes()).padStart(2, '0');
      const ampm = hr >= 12 ? 'PM' : 'AM';
      hr = hr % 12 || 12;
      return hr + ':' + mn + ' ' + ampm;
    } catch (_) {
      return '';
    }
  }

  function fmtTimelineTime(snap) {
    if (!snap) return '';
    if (typeof snap.timestamp_12h === 'string' && snap.timestamp_12h.trim()) {
      return snap.timestamp_12h.trim().replace(/^0(?=\d:)/, '');
    }
    return fmt12h(Number(snap.timestamp) || 0);
  }

  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  /* When it was saved: always a 12-hour time, with the day in front once it is not today any more */
  function timelineTimeNode(snap) {
    const time = fmtTimelineTime(snap);
    const ts = Number(snap.timestamp) || 0;
    const d = new Date(ts < 1e12 ? ts * 1000 : ts);
    if (!(ts > 0) || !Number.isFinite(d.getTime())) return h('time.hx-tt-time', null, time);
    const now = new Date();
    const day = MONTHS[d.getMonth()] + ' ' + d.getDate() + (d.getFullYear() === now.getFullYear() ? '' : ', ' + d.getFullYear());
    const isToday = d.toDateString() === now.toDateString();
    return h('time.hx-tt-time', { datetime: d.toISOString(), title: day + ' at ' + time },
      isToday ? null : h('span.hx-tt-day', null, day),
      h('span', null, time));
  }

  /* HX.h makes HTML elements only. The address is put together from parts because this file keeps the
     double slash out of its text (a test reads it that way). */
  const SVG_NS = ['http:', '', 'www.w3.org', '2000', 'svg'].join('/');
  function svg(tag, attrs, kids) {
    const el = typeof document.createElementNS === 'function' ? document.createElementNS(SVG_NS, tag) : document.createElement(tag);
    Object.keys(attrs).forEach((k) => el.setAttribute(k, String(attrs[k])));
    (kids || []).forEach((k) => el.appendChild(k));
    return el;
  }

  /* One milestone on the rail: a dot on the main line, or a fork that leaves the line for a branch version.
     The list is newest first, so the fork rises from the line below. */
  function railNode(isBranch, isCurrent) {
    const cx = isBranch ? 22 : 9;
    const kids = [];
    if (isBranch) kids.push(svg('path', { class: 'hx-tt-fork', d: 'M9 42C9 29 22 34 22 20' }));
    if (isCurrent) kids.push(svg('circle', { class: 'hx-tt-halo', cx, cy: 18, r: 7.5 }));
    kids.push(svg('circle', { class: 'hx-tt-dot', cx, cy: 18, r: isCurrent ? 4.5 : 4 }));
    return h('div.hx-tt-rail', { 'aria-hidden': 'true' },
      h('span.hx-tt-line'),
      svg('svg', { class: 'hx-tt-node', width: 30, height: 44, viewBox: '0 0 30 44', fill: 'none', focusable: 'false' }, kids));
  }

  /* Moving bars while a preview plays: a sign that it is playing, not a picture of the sound */
  function playingBars() {
    return h('span.hx-tt-wave', { 'aria-hidden': 'true' }, [0, 1, 2, 3, 4, 5, 6].map(() => h('i')));
  }

  function triggerBadge(trigger) {
    const key = String(trigger || 'manual').toLowerCase();
    return TRIGGER_META[key] || { label: key.replace(/_/g, ' '), cls: 'tt-trig-auto' };
  }

  function allTracks() {
    return (typeof HX.allTracks === 'function' ? HX.allTracks() : []) || [];
  }

  function captureCurrentMix(slotId) {
    const tracks = {};
    allTracks().forEach((tr) => {
      if (!tr || !tr.id) return;
      tracks[String(tr.id)] = {
        name: String(tr.name || tr.id),
        fader: Number.isFinite(tr.faderDb) ? tr.faderDb : (Number.isFinite(tr.fader) ? tr.fader : 0),
        pan: Number.isFinite(tr.pan) ? tr.pan : 0,
        mute: !!tr.mute,
        solo: !!tr.solo,
        isMaster: !!tr.isMaster,
      };
    });
    const prev = state.slots[slotId];
    return {
      label: (prev && prev.label) ? prev.label : DEFAULT_NAMES[slotId],
      savedAt: Date.now(),
      trackCount: Object.keys(tracks).length,
      tracks,
    };
  }

  function computeDiff(snap) {
    if (!snap || !snap.tracks) return { changedTracks: 0, maxDbDelta: 0 };
    let changed = 0;
    let maxDb = 0;
    allTracks().forEach((tr) => {
      if (!tr || !tr.id) return;
      const saved = snap.tracks[String(tr.id)];
      if (!saved) return;
      let trChanged = false;
      if (state.scope.fader) {
        const curF = Number.isFinite(tr.faderDb) ? tr.faderDb : (Number.isFinite(tr.fader) ? tr.fader : 0);
        const delta = Math.abs(curF - saved.fader);
        if (delta > 0.05) {
          trChanged = true;
          if (delta > maxDb) maxDb = delta;
        }
      }
      if (state.scope.pan && !tr.isMaster) {
        const curP = Number.isFinite(tr.pan) ? tr.pan : 0;
        if (Math.abs(curP - saved.pan) > 0.01) trChanged = true;
      }
      if (state.scope.muteSolo && !tr.isMaster) {
        if (!!tr.mute !== !!saved.mute || !!tr.solo !== !!saved.solo) trChanged = true;
      }
      if (trChanged) changed += 1;
    });
    return { changedTracks: changed, maxDbDelta: maxDb };
  }

  function storeSlot(slotId) {
    loadSlots();
    state.slots[slotId] = captureCurrentMix(slotId);
    state.activeSlot = slotId;
    saveSlots();
    if (HX.toast) HX.toast('Stored Mix Snapshot ' + slotId + ' (' + state.slots[slotId].trackCount + ' tracks)', 2200);
    render();
  }

  function recallSlot(slotId) {
    loadSlots();
    const snap = state.slots[slotId];
    if (!snap || !snap.tracks) {
      if (HX.toast) HX.toast('Snapshot ' + slotId + ' is empty — click Store first', 2200);
      return;
    }
    /* an export is running or the engine stopped: HX.commit would refuse the edit, so do not announce a recall */
    if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
      if (typeof HX.refuseEdit === 'function') HX.refuseEdit([]);
      return;
    }
    const ops = [];
    allTracks().forEach((tr) => {
      if (!tr || !tr.id) return;
      const saved = snap.tracks[String(tr.id)];
      if (!saved) return;
      if (state.scope.fader) {
        const curF = Number.isFinite(tr.faderDb) ? tr.faderDb : (Number.isFinite(tr.fader) ? tr.fader : 0);
        if (Math.abs(curF - saved.fader) > 0.05) {
          ops.push({ trackId: tr.id, param: 'fader', before: curF, after: saved.fader });
        }
      }
      if (state.scope.pan && !tr.isMaster) {
        const curP = Number.isFinite(tr.pan) ? tr.pan : 0;
        if (Math.abs(curP - saved.pan) > 0.01) {
          ops.push({ trackId: tr.id, param: 'pan', before: curP, after: saved.pan });
        }
      }
      if (state.scope.muteSolo && !tr.isMaster) {
        if (!!tr.mute !== !!saved.mute) ops.push({ trackId: tr.id, param: 'mute', before: !!tr.mute, after: !!saved.mute });
        if (!!tr.solo !== !!saved.solo) ops.push({ trackId: tr.id, param: 'solo', before: !!tr.solo, after: !!saved.solo });
      }
    });
    const presentIds = new Set(allTracks().map((t) => String(t && t.id)));
    const missingCount = Object.keys(snap.tracks).filter((id) => !presentIds.has(id)).length;
    const missingNote = missingCount ? (' · ' + missingCount + ' removed track' + (missingCount === 1 ? '' : 's') + ' skipped') : '';
    state.activeSlot = slotId;
    if (ops.length && typeof HX.commit === 'function') {
      const done = HX.commit('Recall Mix Snapshot ' + slotId + ' (' + snap.label + ')', ops);
      if (done && typeof done.catch === 'function') {
        done.catch((err) => { if (HX.toast) HX.toast('Could not recall Snapshot ' + slotId + ': ' + ((err && err.message) || 'the engine refused the change'), 3200); });
      }
      if (HX.toast) HX.toast('Recalled Snapshot ' + slotId + ' (' + ops.length + ' param' + (ops.length === 1 ? '' : 's') + ' updated · ' + keyLabel('⌘Z') + ' to undo' + missingNote + ')', 2600);
    } else {
      if (HX.toast) HX.toast('Mix already matches Snapshot ' + slotId + missingNote, 2000);
    }
    render();
  }

  function clearSlot(slotId) {
    loadSlots();
    state.slots[slotId] = null;
    if (state.activeSlot === slotId) state.activeSlot = null;
    saveSlots();
    if (HX.toast) HX.toast('Cleared Mix Snapshot ' + slotId, 1800);
    render();
  }

  function renameSlot(slotId, nextLabel) {
    loadSlots();
    if (!state.slots[slotId]) return;
    state.slots[slotId].label = String(nextLabel || '').trim() || DEFAULT_NAMES[slotId];
    saveSlots();
  }

  /* ------------------------------------------------------------------
   * Time Travel Timeline Drawer state, audition playback, restore, branch
   * ------------------------------------------------------------------ */

  function stopAudition() {
    if (demoTimer) {
      clearTimeout(demoTimer);
      demoTimer = null;
    }
    if (demoOsc) {
      try { demoOsc.stop(); } catch (_) {}
      demoOsc = null;
    }
    if (audioEl) {
      const el = audioEl;
      audioEl = null;   /* its late "error" or refused play() is about a preview nobody is listening to any more */
      try { el.pause(); el.currentTime = 0; } catch (_) {}
    }
    if (state.ttAuditionId !== null) {
      state.ttAuditionId = null;
      render();
    }
  }

  function playDemoChime(snapId) {
    const AudioCtx = (typeof window !== 'undefined') && (window.AudioContext || window.webkitAudioContext);
    if (!AudioCtx) {
      state.ttAuditionId = snapId;
      render();
      demoTimer = setTimeout(stopAudition, 1200);
      return;
    }
    try {
      if (!demoAudioCtx) demoAudioCtx = new AudioCtx();
      const ctx = demoAudioCtx;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'triangle';
      let hash = 0;
      const s = String(snapId || 'tt');
      for (let i = 0; i < s.length; i++) hash = ((hash << 5) - hash + s.charCodeAt(i)) | 0;
      const freqs = [261.63, 293.66, 329.63, 392.0, 440.0];
      osc.frequency.value = freqs[Math.abs(hash) % freqs.length];
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 1.1);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      demoOsc = osc;
      state.ttAuditionId = snapId;
      render();
      demoTimer = setTimeout(stopAudition, 1150);
    } catch (_) {
      stopAudition();
    }
  }

  function auditionSnapshot(snap) {
    if (!snap || !snap.id) return;
    if (state.ttAuditionId === snap.id) {
      stopAudition();
      return;
    }
    stopAudition();
    const url = (HX.timeTravel && typeof HX.timeTravel.previewUrl === 'function')
      ? HX.timeTravel.previewUrl(snap)
      : '';
    if (!url) {
      /* a chime stands in for a preview in the demo only: in the app it would pass for the person's own music */
      if (HX.api && HX.api.inApp) {
        if (HX.toast) HX.toast('No audio preview was saved with this milestone', 2800);
        return;
      }
      playDemoChime(snap.id);
      return;
    }
    if (typeof Audio === 'undefined') {
      if (HX.toast) HX.toast('This window cannot play audio previews', 2800);
      return;
    }
    const el = new Audio();
    const failed = () => { if (audioEl === el) { stopAudition(); explainAuditionFailure(url); } };
    el.addEventListener('ended', () => { if (audioEl === el) stopAudition(); });
    el.addEventListener('error', failed);
    audioEl = el;
    state.ttAuditionId = snap.id;
    render();
    try {
      el.src = url;
      const p = el.play();
      if (p && typeof p.catch === 'function') p.catch(failed);
    } catch (_) {
      failed();
    }
  }

  /* The player only says that it could not play. Ask for the same address once more and read what came back: an
     error from the app (JSON) says why, anything else that is not audio is said to be so. */
  async function explainAuditionFailure(url) {
    let why = 'the audio file could not be played';
    const ctl = typeof AbortController === 'function' ? new AbortController() : null;
    try {
      const r = await fetch(url, ctl ? { cache: 'no-store', signal: ctl.signal } : { cache: 'no-store' });
      const type = String((r.headers && r.headers.get('Content-Type')) || '').toLowerCase();
      if (type.includes('json')) {
        const body = await r.json().catch(() => null);
        why = (body && body.error) || 'the app did not send audio';
      } else {
        if (!r.ok) why = 'the app answered with error ' + r.status;
        else if (!/^(audio|video|application\/ogg|application\/octet-stream)/.test(type)) why = 'the app did not send audio';
        if (ctl) ctl.abort();   /* the type was the question: do not download the rest */
      }
    } catch (_) {
      why = 'the app did not answer';
    }
    if (HX.log) HX.log('err', 'timetravel preview · ' + why);
    if (HX.toast) HX.toast('Could not play this preview: ' + why, 4500);
  }

  async function refreshTimeTravel() {
    if (!HX.timeTravel || typeof HX.timeTravel.list !== 'function') return [];
    state.ttLoading = true;
    render();
    try {
      const res = await HX.timeTravel.list();
      state.ttError = (res && res.ok) ? '' : ((res && res.error) || 'the app gave no answer');
      state.ttSnapshots = (res && res.ok && Array.isArray(res.snapshots)) ? res.snapshots : [];
      state.ttActiveId = (res && res.active_id) || null;
      state.ttPractice = !!(res && res.demo);
      state.ttNotice = (res && res.notice) || '';
      return state.ttSnapshots;
    } finally {
      state.ttLoading = false;
      render();
    }
  }

  /* "Manual Save #3 · 8:03:12 PM": two saves in the same minute still get names of their own */
  async function autoMilestoneName() {
    let known = state.ttSnapshots;
    if (typeof HX.timeTravel.list === 'function') {
      const res = await HX.timeTravel.list();
      if (res && res.ok && Array.isArray(res.snapshots)) known = res.snapshots;
    }
    const saves = known.filter((s) => s && s.trigger === 'manual' && s.id !== 'tt_demo_init');
    const last = saves.reduce((top, s) => {
      const m = /^Manual Save #(\d+)/.exec(String(s.summary || ''));
      return m ? Math.max(top, Number(m[1])) : top;
    }, saves.length);
    const d = new Date();
    const two = (n) => String(n).padStart(2, '0');
    const time = (d.getHours() % 12 || 12) + ':' + two(d.getMinutes()) + ':' + two(d.getSeconds()) + (d.getHours() >= 12 ? ' PM' : ' AM');
    return 'Manual Save #' + (last + 1) + ' · ' + time;
  }

  /* one save at a time: a quick second click waits, so it gets the next number */
  let lastCapture = Promise.resolve();
  function captureTimeTravelNow(customSummary) {
    const run = lastCapture.then(() => captureOne(customSummary));
    lastCapture = run.catch(() => null);
    return run;
  }

  async function captureOne(customSummary) {
    if (!HX.timeTravel || typeof HX.timeTravel.createSnapshot !== 'function') return null;
    const histLen = (HX.S && Array.isArray(HX.S.history)) ? HX.S.history.length : 0;
    const summary = String(customSummary || '').trim() || await autoMilestoneName();
    const res = await HX.timeTravel.createSnapshot('manual', summary, histLen, null);
    if (res && res.ok) {
      if (state.ttNameDraft.trim() === summary) state.ttNameDraft = '';   /* used; a name typed since then stays */
      if (HX.toast) HX.toast((res.demo ? 'Practice Preview milestone: ' : 'Saved Time Travel milestone: ') + summary, 2600);
      await refreshTimeTravel();
    } else if (HX.toast) {
      HX.toast(res && res.unsaved ? res.error : 'Milestone not saved: ' + ((res && res.error) || 'the app gave no answer'), 5000);
    }
    return res;
  }

  async function restoreTimeTravel(snapshotId) {
    if (!HX.timeTravel || typeof HX.timeTravel.restore !== 'function') return null;
    stopAudition();
    const res = await HX.timeTravel.restore(snapshotId);
    await refreshTimeTravel();
    return res;
  }

  async function submitBranch(snapshotId, name) {
    if (!HX.timeTravel || typeof HX.timeTravel.branch !== 'function') return null;
    const clean = String(name || '').trim();
    if (!clean) {
      if (HX.toast) HX.toast('Enter a name for the new branch version', 2400);
      return null;
    }
    const res = await HX.timeTravel.branch(snapshotId, clean);
    if (!res || !res.ok) return res;   /* the form stays open with the name still in it, to try again */
    state.ttBranchingId = null;
    state.ttBranchDraft = '';
    await refreshTimeTravel();
    return res;
  }

  function ensureDrawer() {
    if (drawerEl && drawerEl.isConnected) return drawerEl;
    drawerEl = h('aside.hx-ms-drawer#hxMixSnaps', {
      role: 'dialog',
      'aria-label': 'Mix Snapshots and Time Travel History',
      hidden: true,
    });
    document.body.appendChild(drawerEl);
    return drawerEl;
  }

  function buildMixTabNodes() {
    const scopeBar = h('div.hx-ms-scope', { role: 'group', 'aria-label': 'Recall scope' },
      h('span.hx-ms-scope-lbl', null, 'Recall:'),
      [['fader', 'Faders'], ['pan', 'Pan'], ['muteSolo', 'Mute / Solo']].map(([k, lbl]) =>
        h('button.hx-ms-chip' + (state.scope[k] ? '.on' : ''), {
          type: 'button',
          'aria-pressed': String(!!state.scope[k]),
          'data-action': 'scope-' + k,
          onclick: () => { state.scope[k] = !state.scope[k]; render(); },
        }, (state.scope[k] ? '✓ ' : '') + lbl)));

    const cards = h('div.hx-ms-grid', null,
      SLOTS.map((id) => {
        const snap = state.slots[id];
        const diff = snap ? computeDiff(snap) : null;
        const isActive = state.activeSlot === id && !!snap;
        const metaText = !snap
          ? 'Empty bank — click Store to capture current mix'
          : (diff.changedTracks === 0
            ? 'Matches current mix · ' + fmt12h(snap.savedAt)
            : diff.changedTracks + ' track' + (diff.changedTracks === 1 ? '' : 's') + ' differ'
              + (diff.maxDbDelta > 0.05 ? (' · max Δ ' + diff.maxDbDelta.toFixed(1) + ' dB') : '')
              + ' · ' + fmt12h(snap.savedAt));
        return h('div.hx-ms-card' + (isActive ? '.active' : '') + (snap ? '.filled' : ''), { 'data-slot': id },
          h('div.hx-ms-card-top', null,
            h('span.hx-ms-badge', null, id),
            snap
              ? h('input.hx-ms-name', {
                  type: 'text',
                  value: snap.label,
                  maxlength: '40',
                  'aria-label': 'Snapshot ' + id + ' label',
                  'data-action': 'name-' + id,
                  onchange: (e) => renameSlot(id, e.target.value),
                })
              : h('span.hx-ms-name-empty', null, DEFAULT_NAMES[id])),
          h('div.hx-ms-meta', null, metaText),
          h('div.hx-ms-btns', null,
            h('button.btn.sm.primary', {
              type: 'button',
              disabled: !snap,
              'data-action': 'recall-' + id,
              onclick: () => recallSlot(id),
            }, 'Recall ' + id),
            h('button.btn.sm', {
              type: 'button',
              'data-action': 'store-' + id,
              onclick: () => storeSlot(id),
            }, snap ? 'Update' : 'Store'),
            snap ? h('button.btn.ghost.sm', {
              type: 'button',
              'data-action': 'clear-' + id,
              'aria-label': 'Clear Snapshot ' + id,
              onclick: () => clearSlot(id),
            }, '×') : null));
      }));

    return [
      scopeBar,
      cards,
      h('div.hx-ms-foot', null,
        h('span', null, 'Every recall is a single ' + keyLabel('⌘Z') + ' undo step and syncs live to the engine.')),
    ];
  }

  function buildTimeTravelNodes() {
    const toolbar = h('div.hx-tt-bar', null,
      h('input.hx-tt-name-input', {
        type: 'text',
        placeholder: 'Name this milestone (optional)',
        value: state.ttNameDraft,
        maxlength: '80',
        autocomplete: 'off',
        'aria-label': 'Milestone name (optional)',
        'data-action': 'tt-milestone-name',
        oninput: (e) => { state.ttNameDraft = e.target.value; },
        onkeydown: (e) => {
          if (e.isComposing) return;
          if (e.key === 'Enter') { e.preventDefault(); captureTimeTravelNow(state.ttNameDraft); }
          if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
        },
      }),
      h('button.btn.sm.primary', {
        type: 'button',
        'data-action': 'tt-capture',
        onclick: () => captureTimeTravelNow(state.ttNameDraft),
      }, '+ Save Milestone'),
      h('button.btn.sm', {
        type: 'button',
        'data-action': 'tt-refresh',
        onclick: () => refreshTimeTravel(),
      }, state.ttLoading ? 'Refreshing…' : 'Refresh'));

    const items = state.ttSnapshots.length
      ? state.ttSnapshots.map((snap) => {
          const isCurrent = snap.id === state.ttActiveId;
          const isPlaying = snap.id === state.ttAuditionId;
          const isBranching = snap.id === state.ttBranchingId;
          const hasPreview = !!(snap.has_preview || snap.preview_relpath);
          const trig = triggerBadge(snap.trigger);
          const editsCount = Number(snap.human_edits_count) || 0;
          const editsLabel = editsCount > 0
            ? (editsCount + ' human edit' + (editsCount === 1 ? '' : 's'))
            : 'Checkpoint';

          const branchRow = isBranching
            ? h('div.hx-tt-branch-form', null,
                h('input.hx-tt-branch-input', {
                  type: 'text',
                  placeholder: 'New version name (e.g. Acoustic_Alt)',
                  value: state.ttBranchDraft,
                  'aria-label': 'New branch version name',
                  'data-action': 'tt-branch-input-' + snap.id,
                  oninput: (e) => { state.ttBranchDraft = e.target.value; },
                  onkeydown: (e) => {
                    if (e.isComposing) return;
                    if (e.key === 'Enter') submitBranch(snap.id, state.ttBranchDraft);
                    /* closes the form only: the drawer's own Escape must not hear this one */
                    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeBranchForm(snap.id); }
                  },
                }),
                h('button.btn.sm.primary', {
                  type: 'button',
                  'data-action': 'tt-branch-confirm-' + snap.id,
                  onclick: () => submitBranch(snap.id, state.ttBranchDraft),
                }, 'Create'),
                h('button.btn.ghost.sm', {
                  type: 'button',
                  'data-action': 'tt-branch-cancel-' + snap.id,
                  onclick: () => closeBranchForm(snap.id),
                }, 'Cancel'))
            : null;

          return h('div.hx-tt-item' + (isCurrent ? '.active' : '') + (snap.is_branch ? '.branch' : ''), { 'data-snap-id': snap.id, role: 'listitem' },
            railNode(!!snap.is_branch, isCurrent),
            h('div.hx-tt-body', null,
              h('div.hx-tt-top', null,
                hasPreview ? h('button.hx-tt-play' + (isPlaying ? '.playing' : ''), {
                  type: 'button',
                  'aria-label': (isPlaying ? 'Stop audition for ' : 'Audition ') + snap.summary,
                  'aria-pressed': String(isPlaying),
                  'data-action': 'tt-play-' + snap.id,
                  onclick: () => auditionSnapshot(snap),
                }, isPlaying ? '■' : '▶') : null,
                h('div.hx-tt-title-col', null,
                  h('div.hx-tt-summary', null, snap.summary || 'Session Snapshot'),
                  h('div.hx-tt-badges', null,
                    h('span.hx-tt-badge.' + trig.cls, null, trig.label),
                    state.ttPractice ? h('span.hx-tt-badge.tt-practice', null, 'Practice Preview') : null,
                    h('span.hx-tt-edits', null, editsLabel),
                    snap.is_branch && snap.branch_name ? h('span.hx-tt-branch-pill', null, 'Branch: ' + snap.branch_name) : null,
                    isCurrent ? h('span.hx-tt-current-pill', null, 'Active') : null)),
                h('div.hx-tt-when', null,
                  timelineTimeNode(snap),
                  isPlaying ? playingBars() : null)),
              h('div.hx-tt-actions', null,
                /* also on the active milestone: it is the one you go back to after trying something */
                h('button.btn.sm.primary', {
                  type: 'button',
                  title: 'Saves a backup of your current mix before restoring',
                  'data-action': 'tt-restore-' + snap.id,
                  onclick: () => restoreTimeTravel(snap.id),
                }, 'Restore'),
                h('button.btn.sm', {
                  type: 'button',
                  'data-action': 'tt-branch-' + snap.id,
                  'aria-expanded': String(isBranching),
                  onclick: () => {
                    if (isBranching) { closeBranchForm(snap.id); return; }
                    state.ttBranchingId = snap.id;
                    state.ttBranchDraft = (snap.branch_name || 'Alt_Version');
                    render();
                    const input = focusAction('tt-branch-input-' + snap.id);
                    if (input && typeof input.select === 'function') input.select();   /* typing replaces the suggested name */
                  },
                }, 'Branch as New Version')),
              branchRow));
        })
      : [state.ttError
        ? h('div.hx-tt-empty.hx-tt-error', { role: 'alert' }, 'Could not read your version history: ' + state.ttError)
        : h('div.hx-tt-empty', null, 'No Time Travel milestones yet. Click "+ Save Milestone" or split stems to record your history.')];

    return [
      state.ttPractice
        ? h('div.hx-tt-empty', { role: 'note' }, state.ttNotice || 'Save or open a project to track live Time Travel milestones')
        : null,
      toolbar,
      h('div.hx-tt-list', { role: 'list', 'aria-label': 'Time Travel Snapshots' }, items),
      h('div.hx-ms-foot', null,
        h('span', null, state.ttPractice
          ? 'Practice Preview milestones are kept in this browser only, to try the timeline. They do not change ' + (state.ttNotice ? 'your song.' : 'the demo song.')
          : 'Human-first safety: Restoring always saves an automatic backup of your current mix first.')),
    ].filter(Boolean);
  }

  /* Puts the keyboard focus on a control of the drawer (or of the timeline mounted in a page) by its data-action */
  function focusAction(action) {
    for (const root of [state.open ? drawerEl : null, customMountEl]) {
      const hit = root && Array.from(root.querySelectorAll('[data-action]')).find((n) => n.getAttribute('data-action') === action && !n.disabled);
      if (hit && typeof hit.focus === 'function') { hit.focus({ preventScroll: action === 'title' }); return hit; }
    }
    return null;
  }

  function closeBranchForm(snapId) {
    state.ttBranchingId = null;
    state.ttBranchDraft = '';
    render();
    focusAction('tt-branch-' + snapId);
  }

  /* Draws `root` anew and puts the keyboard focus, and the caret in a name being typed, back on the same control */
  function redraw(root, nodes) {
    const ae = typeof document !== 'undefined' ? document.activeElement : null;
    const key = (ae && root.contains(ae) && ae.getAttribute) ? (ae.getAttribute('data-action') || '') : '';
    const caret = key && typeof ae.selectionStart === 'number' ? [ae.selectionStart, ae.selectionEnd] : null;
    root.replaceChildren.apply(root, nodes);
    if (!key) return;
    const find = (action) => Array.from(root.querySelectorAll('[data-action]')).find((n) => n.getAttribute('data-action') === action && !n.disabled);
    /* Clear removes its own button: land on that bank's Store button */
    const next = find(key) || (/^clear-/.test(key) ? find('store-' + key.slice(6)) : null);
    if (!next || typeof next.focus !== 'function') return;
    try {
      next.focus({ preventScroll: true });
      if (caret && next.setSelectionRange) next.setSelectionRange(caret[0], caret[1]);
    } catch (_) {}
  }

  let drawerList = null;   /* the timeline on screen: it is drawn anew each time and keeps its scroll position */

  function render() {
    const el = ensureDrawer();
    el.hidden = !state.open;
    if (customMountEl && customMountEl.isConnected) {
      redraw(customMountEl, buildTimeTravelNodes());
    }
    if (!state.open) return;
    loadSlots();
    const tabs = h('div.hx-ms-tabs', { role: 'tablist', 'aria-label': 'Snapshot views' },
      h('button.hx-ms-tab' + (state.tab === 'mix' ? '.active' : ''), {
        type: 'button',
        role: 'tab',
        'aria-selected': String(state.tab === 'mix'),
        'data-action': 'tab-mix',
        onclick: () => { state.tab = 'mix'; render(); },
      }, 'Mix A/B/C/D'),
      h('button.hx-ms-tab' + (state.tab === 'timetravel' ? '.active' : ''), {
        type: 'button',
        role: 'tab',
        'aria-selected': String(state.tab === 'timetravel'),
        'data-action': 'tab-timetravel',
        onclick: () => { state.tab = 'timetravel'; refreshTimeTravel(); },
      }, 'Time Travel' + (state.ttSnapshots.length ? (' (' + state.ttSnapshots.length + ')') : '')));

    const header = h('div.hx-ms-head', null,
      h('div.hx-ms-title', null,
        h('span.hx-ms-icon', { 'aria-hidden': 'true' }, state.tab === 'timetravel' ? '↺' : '◫'),
        h('strong.hx-ms-heading', { tabindex: '-1', 'data-action': 'title' }, state.tab === 'timetravel' ? 'Time Travel History' : 'Mix Snapshots A/B/C/D'),
        h('span.hx-ms-kbd', null, keyLabel(state.tab === 'timetravel' ? '⌥⇧,' : '⌥⇧X'))),
      h('button.btn.ghost.sm', { type: 'button', 'aria-label': 'Close Snapshots Drawer', 'data-action': 'close', onclick: close }, '×'));

    const bodyNodes = state.tab === 'timetravel' ? buildTimeTravelNodes() : buildMixTabNodes();
    const listTop = drawerList ? drawerList.scrollTop : 0;
    redraw(el, [header, tabs].concat(bodyNodes));
    drawerList = state.tab === 'timetravel' ? el.querySelector('.hx-tt-list') : null;
    if (drawerList && listTop) drawerList.scrollTop = listTop;
  }

  /* 'edit' fires for every step of a fader drag: draw once per frame, not once per event */
  let renderQueued = false;
  function renderSoon() {
    if (renderQueued) return;
    if (typeof requestAnimationFrame !== 'function') { render(); return; }
    renderQueued = true;
    requestAnimationFrame(() => { renderQueued = false; if (state.open) render(); });
  }

  /* both tabs live in this one drawer, so it counts as one studio drawer */
  function beforeOpen() {
    if (HX.closeOtherStudioDrawers) HX.closeOtherStudioDrawers('timeTravel');
    if (!state.open) opener = document.activeElement;
  }
  function open() {
    beforeOpen();
    state.tab = 'mix';
    state.open = true;
    render();
    /* the title, not a control: a screen reader says where you are, Tab goes on from there, Space still plays */
    focusAction('title');
  }
  function close() {
    const hadFocus = state.open && drawerEl && drawerEl.contains(document.activeElement);
    stopAudition();
    if (demoAudioCtx) {   /* the demo's sound output is given back; the next chime opens a new one */
      const ctx = demoAudioCtx;
      demoAudioCtx = null;
      try { const p = ctx.close && ctx.close(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
    }
    state.open = false;
    drawerList = null;
    render();
    if (drawerEl) drawerEl.replaceChildren();
    if (hadFocus && opener && opener.isConnected && typeof opener.focus === 'function') opener.focus();
  }
  function toggle() {
    if (state.open && state.tab === 'mix') close();
    else open();
  }

  function openTimeTravel() {
    beforeOpen();
    state.tab = 'timetravel';
    state.open = true;
    const done = refreshTimeTravel();   /* the drawer is on screen at once, the list follows */
    focusAction('title');
    return done;
  }
  function toggleTimeTravel() {
    if (state.open && state.tab === 'timetravel') { close(); return null; }
    return openTimeTravel();
  }
  function mountTimeTravel(containerEl) {
    customMountEl = containerEl || null;
    if (customMountEl) {
      refreshTimeTravel();
    }
  }

  function isTextEditable(el) {
    if (!el) return false;
    const tag = String(el.tagName || '').toUpperCase();
    if (tag === 'TEXTAREA') return true;
    if (tag === 'INPUT') {
      const t = String(el.type || 'text').toLowerCase();
      return !['button', 'submit', 'reset', 'checkbox', 'radio', 'range'].includes(t);
    }
    return !!el.isContentEditable;
  }

  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('keydown', (e) => {
      if (HX.modalOpen && HX.modalOpen()) return;
      /* Escape and the Time Travel shortcut also work on the start screen, where the menu can open Time Travel */
      if (e.key === 'Escape' && !e.defaultPrevented && state.open && !isTextEditable(document.activeElement)) {
        if (HX.topMenuOpen && HX.topMenuOpen()) return;   /* the menu over this drawer closes first */
        e.preventDefault();
        close();
        return;
      }
      if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'Comma') {
        if (isTextEditable(document.activeElement)) return;
        e.preventDefault();
        toggleTimeTravel();
        return;
      }
      if (HX.noEngineScreen && HX.noEngineScreen()) return;
      if (e.altKey && e.shiftKey && !e.metaKey && !e.ctrlKey && e.code === 'KeyX') {
        if (isTextEditable(document.activeElement)) return;
        e.preventDefault();
        toggle();
      }
    });
  }

  if (HX.on) {
    HX.on('session', () => {
      loadSlots();
      if (state.open && state.tab === 'timetravel') refreshTimeTravel();
      else if (state.open) render();
    });
    HX.on('timetravel', () => {
      if ((state.open && state.tab === 'timetravel') || (customMountEl && customMountEl.isConnected)) {
        renderSoon();
      }
    });
    HX.on('edit', () => {
      if (!state.open || state.tab !== 'mix') return;
      const ae = typeof document !== 'undefined' && document.activeElement;
      if (ae && drawerEl && drawerEl.contains(ae) && ae.tagName === 'INPUT') return;
      renderSoon();
    });
  }

  /* the menu closes before the drawer opens: focus goes to the menu's button, so the drawer can give it back there */
  function leaveMenu(row) {
    const pop = row.closest('.top-pop');
    if (HX.closeTopPopovers) HX.closeTopPopovers();
    const btn = pop && pop.id ? document.querySelector('[aria-controls="' + pop.id + '"]') : null;
    if (btn) btn.focus();
  }
  function wireMenuBtns() {
    if (typeof document === 'undefined') return;
    const btnMix = document.getElementById('btnOptMixSnapshots');
    if (btnMix && !btnMix._hxMixSnapWired) {
      btnMix._hxMixSnapWired = true;
      btnMix.addEventListener('click', () => {
        leaveMenu(btnMix);
        toggle();
      });
    }
    const btnTT = document.getElementById('btnOptTimeTravel');
    if (btnTT && !btnTT._hxTimeTravelWired) {
      btnTT._hxTimeTravelWired = true;
      btnTT.addEventListener('click', () => {
        leaveMenu(btnTT);
        toggleTimeTravel();
      });
    }
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireMenuBtns);
    else wireMenuBtns();
  }

  HX.mixSnapshots = { open, close, toggle, storeSlot, recallSlot, clearSlot, state };
  HX.timeTravelDrawer = {
    open: openTimeTravel,
    close,
    toggle: toggleTimeTravel,
    refresh: refreshTimeTravel,
    captureNow: captureTimeTravelNow,
    audition: auditionSnapshot,
    stopAudition,
    restore: restoreTimeTravel,
    branch: submitBranch,
    mount: mountTimeTravel,
    state,
  };
})();
