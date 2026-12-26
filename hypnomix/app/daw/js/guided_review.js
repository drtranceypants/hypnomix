/* HypnoDAW · Guided Review (2.3.0): full-window guided chat as the default Review experience,
   with Quick Listen (reads and ranks the scan that was made), a chip with the real progress of the background scan,
   step-by-step A/B cards, and an Advanced layout toggle remembered per person.
   - New users start in Guided Review (mode: 'full', view: 'review').
   - Existing users keep Advanced layout with a one-time dismissible "Try guided Review" note.
   - Floating the chat in Review reveals the Advanced layout underneath.
   - Without a song (the demo) the cards show the demo's example findings, and nothing says a scan ran.
   - Both views share the exact same findings and decisions (never loses work on switch). */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});
  const h = HX.h;

  const PREF_LAYOUT_KEY = 'hx.review.layout';
  const PREF_TRY_DISMISSED_KEY = 'hx.review.tryGuidedDismissed';
  const LEGACY_KEYS = ['hx.review.excludedGroups', 'hx.review.autoApply'];

  const G = {
    layout: null,           /* 'guided' | 'advanced' */
    explicit: false,
    existingUser: false,
    showTryNote: false,
    serverLoaded: false,
    chatHandle: null,
    hostEl: null,
    activeDir: '',
    session: null,
    listener: { configured: false, note: 'Local scan only — no Listener is set up.', offer_setup: true },
    deepJob: null,
    snapshotStale: false,
    abAudio: null,
    abPlaying: null,        /* { id, side } */
    localItems: null,       /* standalone demo items when engine/server scan is absent */
    pollTimer: null,
    loadedDir: null,        /* the scan folder the state was last loaded for */
    lastCtx: null,
  };

  function lsGet(k) {
    try { return window.localStorage ? window.localStorage.getItem(k) : null; } catch (_) { return null; }
  }
  function lsSet(k, v) {
    try { if (window.localStorage) window.localStorage.setItem(k, String(v)); } catch (_) {}
  }

  function hasLegacyLocalState() {
    try {
      if (!window.localStorage) return false;
      for (let i = 0; i < LEGACY_KEYS.length; i++) {
        if (window.localStorage.getItem(LEGACY_KEYS[i]) != null) return true;
      }
      for (let i = 0; i < window.localStorage.length; i++) {
        const k = window.localStorage.key(i) || '';
        if (k.indexOf('hx.review.userEdits.v1:') === 0) return true;
      }
    } catch (_) {}
    return false;
  }

  /* The layout this person's settings say, written into the page by the server: known before the first paint */
  function layoutFromPage() {
    try {
      const m = document.querySelector('meta[name="hx-review-layout"]');
      const v = m ? JSON.parse(m.getAttribute('content') || 'null') : null;
      return v && (v.layout === 'guided' || v.layout === 'advanced') ? v : null;
    } catch (_) { return null; }
  }

  function initLayoutLocal() {
    if (G.layout) return G.layout;
    const saved = lsGet(PREF_LAYOUT_KEY);
    if (saved === 'guided' || saved === 'advanced') {
      G.layout = saved;
      G.explicit = true;
      G.showTryNote = false;
      return G.layout;
    }
    const kept = layoutFromPage();
    if (kept && kept.explicit) {
      G.layout = kept.layout;
      G.explicit = true;
      return G.layout;
    }
    const legacy = hasLegacyLocalState() || !!(kept && kept.layout === 'advanced');
    G.existingUser = legacy;
    if (legacy) {
      G.layout = 'advanced';
      G.explicit = false;
      G.showTryNote = lsGet(PREF_TRY_DISMISSED_KEY) !== '1' && !(kept && kept.dismissed_try_note);
    } else {
      G.layout = 'guided';
      G.explicit = false;
      G.showTryNote = false;
      /* Remembered: the first fix put into a song leaves a key behind that would make this person an earlier user */
      lsSet(PREF_LAYOUT_KEY, 'guided');
    }
    return G.layout;
  }

  function isChatFloating() {
    const dockMode = HX.chatDock && typeof HX.chatDock.getMode === 'function' ? HX.chatDock.getMode() : '';
    const appEl = typeof document !== 'undefined' && document.getElementById ? document.getElementById('app') : null;
    return dockMode === 'float' || !!(appEl && appEl.classList && appEl.classList.contains('as-floating'));
  }

  function shouldRenderGuided() {
    initLayoutLocal();
    if (G.layout !== 'guided') return false;
    /* Floating the chat in Review reveals the Advanced layout underneath */
    if (isChatFloating()) return false;
    return true;
  }

  function shouldShowTryNote() {
    initLayoutLocal();
    return G.layout === 'advanced' && !!G.showTryNote;
  }

  function syncDockVisibilityForReview() {
    const appEl = typeof document !== 'undefined' && document.getElementById ? document.getElementById('app') : null;
    if (!appEl || !HX.S || !HX.S.ui || HX.S.ui.view !== 'review') return;
    if (shouldRenderGuided()) {
      appEl.classList.add('dock-min', 'review-guided-full');
    } else {
      appEl.classList.remove('review-guided-full');
      if (!isChatFloating()) appEl.classList.remove('dock-min');
    }
  }

  function setLayout(mode, opts) {
    const next = mode === 'advanced' ? 'advanced' : 'guided';
    const o = opts || {};
    G.layout = next;
    G.explicit = true;
    if (next === 'guided') {
      G.showTryNote = false;
      lsSet(PREF_TRY_DISMISSED_KEY, '1');
      /* When explicitly switching back to full Guided Review, unfloat chat if it was floating */
      if (isChatFloating() && HX.chatDock && typeof HX.chatDock.setMode === 'function') {
        HX.chatDock.setMode(HX.chatDock.getLastDockMode ? HX.chatDock.getLastDockMode() : 'bottom', { skipSave: true });
      }
    }
    lsSet(PREF_LAYOUT_KEY, next);
    if (!o.localOnly && HX.api && typeof HX.api.post === 'function') {
      HX.api.post('/api/review/guided/layout', { layout: next }).catch(() => {});
    }
    syncDockVisibilityForReview();
    if (!o.noRedraw && HX.emit) HX.emit('review-layout', { layout: next });
    return next;
  }

  function dismissTryNote() {
    G.showTryNote = false;
    lsSet(PREF_TRY_DISMISSED_KEY, '1');
    if (HX.api && typeof HX.api.post === 'function') {
      HX.api.post('/api/review/guided/layout', { dismiss_try_note: true }).catch(() => {});
    }
    redrawReview();
  }

  function redrawReview() {
    if (HX.emit) HX.emit('review-layout', { layout: G.layout });
  }

  /* ── Shared A/B playback (backed by server ab_spec / ab_set_state / ab_gain or clip audio) ── */
  function stopAB() {
    if (G.abAudio) {
      try { G.abAudio.pause(); } catch (_) {}
      G.abAudio = null;
    }
    G.abPlaying = null;
    if (HX.chatCards && typeof HX.chatCards.stopLocalAudio === 'function') {
      HX.chatCards.stopLocalAudio();
    }
    if (G.lastCtx && typeof G.lastCtx.stopAB === 'function') {
      try { G.lastCtx.stopAB(); } catch (_) {}
    }
  }

  function playAB(side, card) {
    stopAB();
    const s = String(side || 'a').toLowerCase() === 'b' ? 'b' : 'a';
    const data = (card && card.data) || {};
    const fid = data.finding_id || (card && card.id) || '';
    const dir = data.scan_dir || G.activeDir || '';
    G.abPlaying = { id: fid, side: s };

    if (dir && fid && HX.api && typeof HX.api.post === 'function') {
      HX.api.post('/api/review/guided/ab', {
        dir,
        id: fid,
        side: s.toUpperCase(),
        match: true,
        source: 'studio',
      }).catch(() => {});
    }

    const sideObj = data[s] || {};
    if (sideObj.url && typeof Audio !== 'undefined') {
      try {
        const aud = new Audio(sideObj.url);
        G.abAudio = aud;
        aud.onended = () => { if (G.abAudio === aud) stopAB(); };
        if (HX.chatCards && HX.chatCards.usePreviewVolume) HX.chatCards.usePreviewVolume(aud);
        const p = aud.play();
        if (p && typeof p.catch === 'function') p.catch(() => {});
        if (HX.emit) HX.emit('review', { what: 'ab', side: s.toUpperCase() });      /* the review tour waits for both sides (the other branch says so itself) */
      } catch (_) {}
    } else if (G.lastCtx && typeof G.lastCtx.playAB === 'function') {
      try { G.lastCtx.playAB(fid, s.toUpperCase()); } catch (_) {}
    }
  }

  /* The person says which side they keep. Playing a side is not a choice and never comes here. */
  async function pickAB(side, card) {
    const data = (card && card.data) || {};
    const dir = data.scan_dir || G.activeDir || '';
    if (!dir || !data.finding_id || !HX.api || typeof HX.api.post !== 'function') return null;
    return HX.api.post('/api/review/guided/ab', {
      dir, id: data.finding_id, side: String(side).toUpperCase(), pick: true, source: 'studio',
    });
  }

  /* ── The background scan: what the server says, once a second while it runs ── */
  function deepActive() {
    return !!(G.deepJob && (G.deepJob.state === 'run' || G.deepJob.state === 'paused'));
  }

  function setDeepJob(j) {
    const ran = deepActive();
    G.deepJob = j || null;
    updateBarChip();
    if (ran && j && !deepActive() && HX.realReview && HX.realReview.reload) HX.realReview.reload();      /* what it found is in the list now */
    if (deepActive()) {
      if (!G.pollTimer) G.pollTimer = setTimeout(pollDeep, 1000);
    } else if (G.pollTimer) {
      clearTimeout(G.pollTimer);
      G.pollTimer = null;
    }
  }

  async function pollDeep() {
    G.pollTimer = null;
    const id = G.deepJob && G.deepJob.id;
    if (!id) return;
    let j = null;
    try {
      j = await HX.api.get('/api/review/guided/status?job=' + encodeURIComponent(id));
    } catch (e) {
      if (!G.deepJob || G.deepJob.id !== id) return;
      if (e && e.status === 404) { setDeepJob(null); return; }
      if (!G.pollTimer) G.pollTimer = setTimeout(pollDeep, 5000);     /* the app is not answering: keep what is known, ask later */
      return;
    }
    if (!G.deepJob || G.deepJob.id !== id) return;                    /* another scan was started meanwhile */
    setDeepJob(j && j.id ? j : null);
    if (!deepActive()) deepEnded(j);
  }

  function deepEnded(j) {
    if (j && j.line && j.controllable === false && HX.toast && j.state !== 'cancelled') HX.toast(j.line, 3200);
    loadServerState(G.loadedDir || G.activeDir);
    if (HX.chat && typeof HX.chat.sync === 'function') HX.chat.sync(false);
    if (HX.realReview && typeof HX.realReview.refresh === 'function') HX.realReview.refresh(false);
  }

  /* ── Sync backend state without blocking initial paint ── */
  async function loadServerState(dir) {
    if (!HX.api || typeof HX.api.get !== 'function') return;
    G.loadedDir = dir || '';
    try {
      const q = [];
      if (dir) q.push('dir=' + encodeURIComponent(dir));
      if (hasLegacyLocalState()) q.push('has_legacy=1');
      const r = await HX.api.get('/api/review/guided/state' + (q.length ? '?' + q.join('&') : ''));
      if (!r || typeof r !== 'object') return;
      if ((dir || '') !== G.loadedDir) return;       /* another song was opened meanwhile */
      G.serverLoaded = true;
      /* The layout is not touched here: the page came with it, and it never changes under the person's eyes */
      if (r.listener) G.listener = r.listener;
      /* With no folder the server answers for the newest scan, which may be another song: only a named one is taken */
      G.session = (dir && r.session) || null;
      if (G.session) G.activeDir = G.session.dir || G.activeDir;
      showListener();
      const job = dir ? r.deep_job : null;
      setDeepJob(job && (job.state === 'run' || job.state === 'paused') ? job : null);
      G.snapshotStale = !!(dir && r.snapshot_stale);
      const again = G.hostEl && G.hostEl.querySelector ? G.hostEl.querySelector('#grDeeperBtn') : null;
      if (again) again.hidden = !G.snapshotStale;
      syncDockVisibilityForReview();
    } catch (_) {
      if ((dir || '') === G.loadedDir) G.loadedDir = null;      /* not answered: asked again the next time Review is drawn */
    }
  }

  function showListener() {
    const pill = G.hostEl && G.hostEl.querySelector ? G.hostEl.querySelector('#grListenerPill') : null;
    if (!pill) return;
    pill.textContent = listenerLabel();
    pill.title = listenerNote();
  }
  function listenerNote() { return isDemo() ? 'This demo shows written examples. Nothing was scanned.' : (G.listener && G.listener.note) || 'Local scan only'; }
  function listenerLabel() {
    if (isDemo()) return 'Example findings';
    return (G.listener && G.listener.configured) ? ('Listener: ' + (G.listener.label || 'On')) : 'Local scan';
  }

  /* ── Demo / Offline local Guided Review flow (shares S.findings with Advanced layout!) ── */
  function localCard(f, id, rev) {
    const st = f.status || 'open';
    const approved = st === 'approved' || st === 'applied';
    const skipped = st === 'skipped';
    const changed = st === 'changed';
    const trkObj = f.track && HX.track ? HX.track(f.track) : null;
    const trackLabel = (trkObj && trkObj.name) || (f.track === 'm' ? 'Master' : f.track) || 'Mix';
    return {
      id,
      rev,
      kind: 'card',
      card: 'ab',
      v: 1,
      title: f.title || f.problem || f.id,
      state: (skipped || changed) ? 'done' : 'open',
      data: {
        guided_review: true,
        local_demo: true,
        finding_id: f.id,
        why: f.why || (f.fix && f.fix.label) || f.problem || '',
        where: trackLabel + (f.where ? ' · ' + f.where : ''),
        badge: 'Example',
        amount: f.amount != null ? f.amount : 100,
        decided: approved ? 'approve' : skipped ? 'skip' : changed ? 'change' : '',
        a: { label: 'A · Now', note: trackLabel },
        b: { label: 'B · With fix', note: (f.fix && f.fix.label) || f.title || 'Proposed fix' },
        matched: '',
      },
      actions: approved
        ? [{ id: 'undo', label: 'Undo', style: 'quiet' }]
        : (skipped || changed)
          ? []
          : [
              { id: 'approve', label: 'Approve', style: 'primary' },
              { id: 'skip', label: 'Skip', style: 'quiet' },
              { id: 'change', label: 'Change it', style: 'quiet' },
            ],
      result: approved ? 'Approved' : skipped ? 'Skipped' : changed ? 'Changed' : '',
    };
  }

  const SEV_WEIGHT = { high: 3, med: 2, medium: 2, low: 1 };
  function rankLocal(findings) {
    return findings.slice().sort((a, b) => (SEV_WEIGHT[b.sev || b.severity] || 1) - (SEV_WEIGHT[a.sev || a.severity] || 1));
  }

  function buildLocalCardsFromFindings() {
    const findings = (HX.S && Array.isArray(HX.S.findings)) ? HX.S.findings : [];
    const songName = (HX.S && HX.S.session && HX.S.session.name) || 'Current song';
    const items = [];
    const nowRev = () => items.length + 1;

    if (!findings.length) {
      items.push({
        id: 'gr-welcome',
        rev: 1,
        kind: 'assistant',
        text: isDemo()
          ? 'Welcome to Guided Review. This is the demo song: press **Quick Listen** and you see how a review goes, with written example findings. With a song of your own it ranks what the scan really found, shows the top 3 fixes one by one, and runs the checks the first scan left out in the background.'
          : 'Welcome to Guided Review for **' + songName + '**. Nothing has been scanned here yet. Scan this song: **Quick Listen** then ranks what the scan found, shows the top 3 fixes one by one, and runs the checks the first scan left out in the background.',
      });
      return items;
    }

    const ranked = rankLocal(findings);
    const top3 = ranked.slice(0, 3);
    items.push({
      id: 'gr-read',
      rev: 1,
      kind: 'assistant',
      text: 'This is the demo: **' + ranked.length + ' example findings** for **' + songName + '**, not a scan of your music. Start with the top 3 below — approve, skip, or adjust each one. Nothing changes without your click.',
    });
    top3.forEach((f, idx) => items.push(localCard(f, 'gr-ab-' + f.id, idx + 3)));
    if (ranked.length > 3) {
      items.push({
        id: 'gr-more',
        rev: nowRev(),
        kind: 'card',
        card: 'choices',
        v: 1,
        title: "That's the big stuff. Want to keep going?",
        state: 'open',
        data: {
          question: "That's the big stuff. Want to keep going?",
          options: [
            { id: 'next5', label: 'Next ' + Math.min(5, ranked.length - 3) + ' fixes', why: 'Continue one by one', recommended: true },
            { id: 'show_all', label: 'Show everything', why: 'Full ranked list (' + ranked.length + ' items)' },
            { id: 'done', label: "I'm done", why: 'Wrap up and keep approved decisions' },
          ],
          other: true,
          local_demo: true,
        },
        actions: [],
        result: '',
      });
    }
    return items;
  }

  function handleLocalCardAction(card, action, value) {
    const data = (card && card.data) || {};
    const findings = (HX.S && Array.isArray(HX.S.findings)) ? HX.S.findings : [];

    if (card.card === 'ab' && data.finding_id) {
      const f = findings.find((x) => x && x.id === data.finding_id);
      if (f) {
        if (action === 'approve') {
          f.status = 'approved';
          card.state = 'open';
          card.data.decided = 'approve';
          card.actions = [{ id: 'undo', label: 'Undo', style: 'quiet' }];
          card.result = 'Approved';
        } else if (action === 'undo') {
          f.status = 'open';
          card.state = 'open';
          card.data.decided = '';
          card.actions = [
            { id: 'approve', label: 'Approve', style: 'primary' },
            { id: 'skip', label: 'Skip', style: 'quiet' },
            { id: 'change', label: 'Change it', style: 'quiet' },
          ];
          card.result = 'Undone — back to original';
        } else if (action === 'skip') {
          f.status = 'skipped';
          card.state = 'done';
          card.data.decided = 'skip';
          card.actions = [];
          card.result = 'Skipped';
        } else if (action === 'change') {
          f.status = 'changed';
          const amt = value && typeof value === 'object' ? value.amount : null;
          const txt = value && typeof value === 'object' ? (value.text || value.note || '') : String(value || '');
          if (amt != null) f.amount = amt;
          if (txt) f.note = txt;
          card.state = 'done';
          card.data.decided = 'change';
          card.actions = [];
          card.result = amt != null ? ('Changed (' + amt + '%)') : (txt ? ('Changed: ' + txt) : 'Marked to change');
        }
        card.rev = (card.rev || 1) + 1;
        if (HX.emit) HX.emit('findings');
      }
      if (G.chatHandle && typeof G.chatHandle.refresh === 'function') G.chatHandle.refresh();
      return Promise.resolve({ ok: true, card });
    }

    if (card.card === 'choices' && data.local_demo) {
      const picked = action === 'other' ? { id: 'other', label: String(value || '') }
        : ((data.options || []).find((o) => o.id === value) || { id: String(value || ''), label: String(value || '') });
      card.state = 'done';
      card.data.answer = picked;
      card.result = picked.label;
      card.rev = (card.rev || 1) + 1;
      if (picked.id === 'next5' && Array.isArray(G.localItems)) {
        const shown = new Set(G.localItems.map((it) => it.data && it.data.finding_id).filter(Boolean));
        rankLocal(findings).filter((f) => !shown.has(f.id)).slice(0, 5)
          .forEach((f, idx) => G.localItems.push(localCard(f, 'gr-ab-' + f.id, idx + 3)));
      }
      if (picked.id === 'show_all' && Array.isArray(G.localItems)) {
        G.localItems.push({
          id: 'gr-fixlist-' + Date.now(),
          rev: 1,
          kind: 'card',
          card: 'fixlist',
          v: 1,
          title: 'All findings (' + findings.length + ')',
          state: 'open',
          data: {
            local_demo: true,
            rows: findings.map((f) => ({
              id: f.id,
              what: f.title || f.problem || f.id,
              where: f.track || 'Mix',
              sure: f.sev || f.severity || '',
              state: f.status || 'open',
            })),
          },
          actions: [],
          result: '',
        });
      }
      if (G.chatHandle && typeof G.chatHandle.refresh === 'function') G.chatHandle.refresh();
      return Promise.resolve({ ok: true, card });
    }

    if (card.card === 'fixlist' && action === 'open' && data.local_demo) {
      const f = findings.find((x) => x && x.id === value);
      if (f && Array.isArray(G.localItems)) {
        G.localItems.push(localCard(f, 'gr-ab-open-' + f.id + '-' + Date.now(), 1));
        if (G.chatHandle && typeof G.chatHandle.refresh === 'function') G.chatHandle.refresh();
      }
      return Promise.resolve({ ok: true, card });
    }
    return Promise.resolve({ ok: false, card });
  }

  /* ── Trigger Quick Listen + Background Deep Scan ── */
  let starting = null;      /* one at a time: a second press while the first is being read would put every card in the chat twice */
  function startQuickListen(opts) {
    if (!starting) starting = quickListen(opts).finally(() => { starting = null; });
    return starting;
  }
  async function quickListen(opts) {
    const o = opts || {};
    const dir = o.dir || G.activeDir || (G.lastCtx && G.lastCtx.dir) || '';
    if (dir && HX.api && typeof HX.api.post === 'function') {
      try {
        const r = await HX.api.post('/api/review/guided/start', {
          dir,
          goals: o.goals || '',
          post_chat: true,
          background_deep: o.backgroundDeep !== false,
        });
        if (r && r.ok) {
          G.session = r.session || G.session;
          G.loadedDir = dir;
          G.snapshotStale = false;
          takeStarted(r.deep);
          if (HX.toast) HX.toast(!r.deep ? 'Quick Listen ready' : 'Quick Listen ready — ' + (r.deep.already ? 'a background scan is already running' : 'background scan started'), 2400);
          redrawReview();
          return r;
        }
      } catch (e) {
        if (HX.toast) HX.toast((e && e.message) || 'Could not start Quick Listen', 3200);
      }
    }
    if (!isDemo()) {
      if (!dir) scanFirst();
      return { ok: false };
    }
    /* The demo song: its example findings, and no pretend scan */
    if (HX.S && (!HX.S.findings || !HX.S.findings.length) && typeof HX.runScan === 'function') {
      HX.runScan(true);
    }
    G.localItems = buildLocalCardsFromFindings();
    redrawReview();
    return { ok: true, demo: true };
  }

  /* A song that was never scanned: Quick Listen works from a finished scan, so it asks for one, and starts by itself
     when the scan is done (the 'scanned' event below) */
  function scanFirst() {
    if (G.lastCtx && typeof G.lastCtx.scan === 'function') { G.lastCtx.scan(); return true; }
    if (HX.toast) HX.toast('Scan this song first: Quick Listen works from a finished scan', 3200);
    return false;
  }

  function isDemo() {
    return !(HX.mcp && HX.mcp.connected) && !G.activeDir;
  }

  /* A scan the server has just started (or that was running already): its real numbers come with the first answer */
  function takeStarted(d) {
    if (d) setDeepJob({ id: d.job_id, label: d.label, state: d.state, pct: null, note: '', pausable: false, controllable: false });
    if (HX.chat && typeof HX.chat.sync === 'function') HX.chat.sync(false);
    if (d) askNow();
  }

  function askNow() {
    if (G.pollTimer) clearTimeout(G.pollTimer);
    G.pollTimer = setTimeout(pollDeep, 0);
  }

  async function jobControl(action) {
    const j = G.deepJob;
    if (!j || !HX.chat || typeof HX.chat.jobAct !== 'function') return;
    try {
      await HX.chat.jobAct(j.id, action);
    } catch (e) {
      if (HX.toast) HX.toast((e && e.message) || 'That did not work', 3200);
    }
    askNow();
  }

  function chipLabel() {
    const j = G.deepJob;
    if (!j) return '';
    const pct = j.pct != null ? (' ' + Math.round(j.pct) + '%') : '';
    const waits = /^Waiting/.test(j.note || '');
    return (j.label || 'Deep scan') + pct + (j.state === 'paused' ? ' (paused)' : waits ? ' (waiting)' : '…');
  }

  function updateBarChip() {
    const chip = G.hostEl && G.hostEl.querySelector ? G.hostEl.querySelector('#grDeepChip') : null;
    if (chip) paintChip(chip);
  }

  function paintChip(chip) {
    const j = G.deepJob;
    chip.hidden = !deepActive();
    if (chip.hidden) return;
    const paused = j.state === 'paused';
    chip.title = j.note || '';
    chip.querySelector('.gr-chip-lbl').textContent = chipLabel();
    const hold = chip.querySelector('#grDeepPause');
    hold.hidden = !(j.controllable && j.pausable);
    hold.textContent = paused ? 'Resume' : 'Pause';
    hold.setAttribute('aria-label', paused ? 'Resume deep scan' : 'Pause deep scan');
    chip.querySelector('#grDeepCancel').hidden = !j.controllable;      /* a scan another program started is only shown */
  }

  function buildTryNoteBanner() {
    if (!shouldShowTryNote()) return null;
    return h('div.gr-try-banner#rvTryGuidedBanner', { role: 'status', 'aria-live': 'polite' },
      h('span.gr-try-copy', null,
        h('b', null, 'Try guided Review'),
        ' — Review now opens as a step-by-step chat with A/B cards and a background deep scan. Your decisions stay in sync.'),
      h('div.gr-try-acts', null,
        h('button.btn.sm.primary#rvSwitchToGuided', { type: 'button', onclick: () => setLayout('guided') }, 'Try guided Review'),
        h('button.btn.sm.ghost#rvDismissTryGuided', { type: 'button', onclick: () => dismissTryNote() }, 'Keep Advanced')));
  }

  function buildAdvancedToggleBtn() {
    return h('button.btn.sm.gr-layout-toggle#rvLayoutToggleGuided', {
      type: 'button',
      onclick: () => setLayout('guided'),
      'data-info': 'Switch to Guided Review full-window chat (decisions and findings stay in sync)',
    }, '✦ Guided Review');
  }

  /* ── Render full-window Guided Review into #viewReview ── */
  function renderInto(el, ctx) {
    initLayoutLocal();
    G.lastCtx = ctx || G.lastCtx;
    G.hostEl = el;
    if (ctx && ctx.dir) G.activeDir = ctx.dir;
    const want = (ctx && ctx.dir) || '';
    if (G.loadedDir !== want) {
      if (G.loadedDir !== null) { G.session = null; setDeepJob(null); G.activeDir = want; }      /* another song */
      loadServerState(want);
    }
    syncDockVisibilityForReview();

    const songName = (ctx && ctx.songName) || (G.session && G.session.project) || (HX.S && HX.S.session && HX.S.session.name) || 'Current song';
    const findingsCount = (ctx && typeof ctx.findingsCount === 'number')
      ? ctx.findingsCount
      : ((G.session && Array.isArray(G.session.findings)) ? G.session.findings.length : ((HX.S && HX.S.findings) ? HX.S.findings.length : 0));

    el.innerHTML = '';
    const shell = h('div.gr-shell#guidedReviewShell', { 'data-review-layout': 'guided' });

    const deepChip = h('div.gr-chip#grDeepChip', { hidden: true, role: 'group', 'aria-label': 'Background scan' },
      h('span.gr-chip-dot', { 'aria-hidden': 'true' }),
      h('span.gr-chip-lbl', null, ''),
      h('button.btn.sm.quiet#grDeepPause', {
        type: 'button',
        onclick: () => jobControl(G.deepJob && G.deepJob.state === 'paused' ? 'resume' : 'pause'),
      }, 'Pause'),
      h('button.btn.sm.quiet#grDeepCancel', {
        type: 'button',
        'aria-label': 'Cancel deep scan',
        onclick: () => jobControl('cancel'),
      }, 'Cancel'));
    paintChip(deepChip);

    const listenerPill = h('span.gr-meta-pill#grListenerPill', {
      title: listenerNote(),
    }, listenerLabel());

    const topBar = h('div.gr-bar#grTopBar', { role: 'toolbar', 'aria-label': 'Guided Review controls' },
      h('div.gr-bar-left', null,
        h('span.gr-title', null, 'Review'),
        h('span.gr-song', null, songName),
        findingsCount > 0 ? h('span.gr-meta-pill', null, findingsCount + ' finding' + (findingsCount === 1 ? '' : 's')) : null,
        listenerPill,
        deepChip),
      h('div.gr-bar-right', null,
        h('button.btn.sm.primary#grQuickListenBtn', {
          type: 'button',
          onclick: () => startQuickListen({ dir: G.activeDir }),
          'data-info': 'Rank what the scan found, measure the bounce, and run the checks the scan left out in the background. No audio is sent without your click',
        }, '⚡ Quick Listen'),
        h('button.btn.sm.quiet#grDeeperBtn', {
          type: 'button',
          hidden: !G.snapshotStale,
          onclick: () => runDeeper('quick_mix'),
          'data-info': 'The project was saved again since this review was started: check it as it is now',
        }, 'Run a deeper scan'),
        h('button.btn.sm.quiet#grFloatChatBtn', {
          type: 'button',
          onclick: () => {
            if (HX.chatDock && typeof HX.chatDock.setMode === 'function') {
              HX.chatDock.setMode('float');
            } else {
              const appEl = document.getElementById('app');
              if (appEl) appEl.classList.add('as-floating');
            }
            redrawReview();
          },
          'data-info': 'Float the chat window to reveal the Advanced layout underneath',
        }, '⤢ Float'),
        h('button.btn.sm.gr-layout-toggle#rvLayoutToggleAdvanced', {
          type: 'button',
          'aria-pressed': 'false',
          onclick: () => setLayout('advanced'),
          'data-info': 'Switch to the Advanced Review layout (findings list, strength sliders, evidence plots — decisions stay shared)',
        }, 'Advanced layout')));

    /* No scan yet, or one is asked for or runs: the page says so and offers it, above the chat */
    const startBox = (ctx && ctx.startBox) || null;
    const asking = !!(ctx && ctx.asking && startBox);
    const chatHost = h('div.gr-chat-host#grChatHost', { hidden: asking });
    shell.append(topBar);
    if (startBox) shell.append(h('div.gr-start' + (asking ? '.gr-start-only' : '') + '#grStart', null, startBox));
    if (ctx && ctx.applyBar) shell.append(ctx.applyBar);
    shell.append(chatHost);
    el.append(shell);

    if (G.chatHandle && typeof G.chatHandle.unmount === 'function') {
      try { G.chatHandle.unmount(); } catch (_) {}
      G.chatHandle = null;
    }
    if (asking) return;

    const useLocalDemo = isDemo();
    if (useLocalDemo) {
      G.localItems = buildLocalCardsFromFindings();
    }

    if (HX.chat && typeof HX.chat.mount === 'function') {
      const mountOpts = {
        mode: 'full',
        view: 'review',
        header: false,
        showInput: true,
        showSuggestions: true,
        playAB,
        stopAB,
      };
      if (useLocalDemo) {
        mountOpts.localItems = G.localItems;
        mountOpts.onCardAction = handleLocalCardAction;
        mountOpts.onSend = (txt) => {
          if (!Array.isArray(G.localItems)) G.localItems = [];
          G.localItems.push({ id: 'gr-u-' + Date.now(), rev: 1, kind: 'user', text: txt });
          G.localItems.push({
            id: 'gr-a-' + (Date.now() + 1),
            rev: 1,
            kind: 'note',
            text: 'This is the demo: no assistant reads messages here. Open a song of your own to talk about it.',
          });
          if (G.chatHandle && typeof G.chatHandle.refresh === 'function') G.chatHandle.refresh();
        };
      } else {
        mountOpts.onCardAction = (card, action, value) => HX.chat.cardAct(card.id, action, value, card.rev);
      }
      G.chatHandle = HX.chat.mount(chatHost, mountOpts);
    }
  }

  async function runDeeper(mode) {
    const m = mode || 'quick_mix';
    if (G.activeDir && HX.api && typeof HX.api.post === 'function') {
      try {
        const r = await HX.api.post('/api/review/guided/deeper', { dir: G.activeDir, mode: m, post_chat: true });
        if (r && r.ok) {
          takeStarted(r);
          if (r.already && HX.toast) HX.toast('A background scan of this song is already running', 2400);
          redrawReview();
          return r;
        }
      } catch (e) {
        if (HX.toast) HX.toast((e && e.message) || 'Could not start deeper scan', 3200);
      }
    }
    if (!G.activeDir && !isDemo()) scanFirst();
    else if (HX.toast && !G.activeDir) HX.toast('This is the demo: there is no song here to scan', 2800);
    return { ok: false, demo: isDemo() };
  }

  /* A decision made on a card, on this page or in the chat beside it: the page above says what waits for the song */
  if (HX.on) {
    HX.on('chat-card-action', (d) => {
      if (d && d.card && d.card.data && d.card.data.guided_review && HX.realReview && HX.realReview.reload) HX.realReview.reload();
    });
  }

  /* A scan has just finished on the guided page: go straight on to the ranked fixes */
  if (HX.on) {
    HX.on('review', (d) => {
      if (d && d.what === 'scanned' && d.dir && HX.S && HX.S.ui && HX.S.ui.view === 'review' && shouldRenderGuided()) startQuickListen({ dir: d.dir });
    });
  }

  /* When chat floats or docks while in Review, re-render Review so Advanced shows underneath floating chat */
  if (HX.on) {
    /* set up, changed or switched off in the window of Review's Advanced layout (review_listener.js) */
    HX.on('listener', (l) => {
      G.listener = { configured: !!l.configured, provider: l.provider, label: l.label, model: l.model,
        note: l.configured ? 'Listener ready (' + l.label + ').' : 'Local scan only — no Listener is set up.' };
      showListener();
    });
    HX.on('chat-dock', () => {
      if (HX.S && HX.S.ui && HX.S.ui.view === 'review') {
        syncDockVisibilityForReview();
        redrawReview();
      }
    });
    HX.on('view', (v) => {
      if (v === 'review') syncDockVisibilityForReview();
      else {
        const appEl = typeof document !== 'undefined' && document.getElementById ? document.getElementById('app') : null;
        if (appEl) appEl.classList.remove('review-guided-full');
      }
    });
  }

  HX.guidedReview = {
    getLayout: () => initLayoutLocal(),
    setLayout,
    shouldRenderGuided,
    shouldShowTryNote,
    dismissTryNote,
    buildTryNoteBanner,
    buildAdvancedToggleBtn,
    renderInto,
    startQuickListen,
    runDeeper,
    playAB,
    stopAB,
    pickAB,
    loadServerState,
    _state: G,
  };
})();
