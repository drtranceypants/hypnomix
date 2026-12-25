/* HypnoDAW · Guided Review (2.3.0): full-window guided chat as the default Review experience,
   with Quick Listen, background deep scan progress chip, step-by-step level-matched A/B cards,
   and an Advanced layout toggle remembered per person.
   - New users start in Guided Review (mode: 'full', view: 'review').
   - Existing users keep Advanced layout with a one-time dismissible "Try guided Review" note.
   - Floating the chat in Review reveals the Advanced layout underneath.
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
    localJobs: [],
    localDeepTimer: null,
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

  function initLayoutLocal() {
    if (G.layout) return G.layout;
    const saved = lsGet(PREF_LAYOUT_KEY);
    if (saved === 'guided' || saved === 'advanced') {
      G.layout = saved;
      G.explicit = true;
      G.showTryNote = false;
      return G.layout;
    }
    const legacy = hasLegacyLocalState();
    G.existingUser = legacy;
    if (legacy) {
      G.layout = 'advanced';
      G.explicit = false;
      G.showTryNote = lsGet(PREF_TRY_DISMISSED_KEY) !== '1';
    } else {
      G.layout = 'guided';
      G.explicit = false;
      G.showTryNote = false;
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
        if (HX.chatCards && HX.chatCards.usePreviewVolume) HX.chatCards.usePreviewVolume(aud);
        const p = aud.play();
        if (p && typeof p.catch === 'function') p.catch(() => {});
      } catch (_) {}
    } else if (G.lastCtx && typeof G.lastCtx.playAB === 'function') {
      try { G.lastCtx.playAB(fid, s.toUpperCase()); } catch (_) {}
    }
  }

  /* ── Sync backend state without blocking initial paint ── */
  async function loadServerState(dir) {
    if (!HX.api || typeof HX.api.get !== 'function') return;
    try {
      const q = [];
      if (dir) q.push('dir=' + encodeURIComponent(dir));
      if (hasLegacyLocalState()) q.push('has_legacy=1');
      const r = await HX.api.get('/api/review/guided/state' + (q.length ? '?' + q.join('&') : ''));
      if (!r || typeof r !== 'object') return;
      G.serverLoaded = true;
      if (r.layout_pref && !G.explicit) {
        const lp = r.layout_pref;
        if (lp.explicit && (lp.layout === 'guided' || lp.layout === 'advanced')) {
          G.layout = lp.layout;
          G.explicit = true;
          lsSet(PREF_LAYOUT_KEY, lp.layout);
        } else if (lp.existing_user && !lsGet(PREF_LAYOUT_KEY)) {
          G.layout = 'advanced';
          G.existingUser = true;
          G.showTryNote = !!lp.show_try_note && lsGet(PREF_TRY_DISMISSED_KEY) !== '1';
        }
      }
      if (r.listener) G.listener = r.listener;
      if (r.session) {
        G.session = r.session;
        G.activeDir = r.session.dir || G.activeDir;
      }
      G.deepJob = r.deep_job || null;
      G.snapshotStale = !!r.snapshot_stale;
      syncDockVisibilityForReview();
    } catch (_) {}
  }

  /* ── Demo / Offline local Guided Review flow (shares S.findings with Advanced layout!) ── */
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
        text: 'Welcome to Guided Review for **' + songName + '**. Press **Quick Listen** to scan quickly, hear the top 3 fixes one by one with level-matched A/B cards, and run a deep scan in the background while we chat.\n\nWhat do you want this song to feel like, or what is bugging you most?',
      });
      return items;
    }

    const sevW = { high: 3, med: 2, medium: 2, low: 1 };
    const ranked = findings.slice().sort((a, b) => (sevW[b.sev || b.severity] || 1) - (sevW[a.sev || a.severity] || 1));
    const top3 = ranked.slice(0, 3);
    items.push({
      id: 'gr-read',
      rev: 1,
      kind: 'assistant',
      text: 'Quick Listen finished on **' + songName + '**: found **' + ranked.length + ' items**. Start with the top 3 below — audition A vs B and approve, skip, or adjust each one. Nothing changes without your click.',
    });
    if (!G.listener || !G.listener.configured) {
      items.push({
        id: 'gr-listener-note',
        rev: 2,
        kind: 'note',
        text: (G.listener && G.listener.note) || 'Local scan only — no Listener is set up. Open Setup → Listener to add ear-based notes.',
      });
    }
    top3.forEach((f, idx) => {
      const st = f.status || 'open';
      const approved = st === 'approved' || st === 'applied';
      const skipped = st === 'skipped';
      const changed = st === 'changed';
      const decided = approved ? 'approve' : skipped ? 'skip' : changed ? 'change' : '';
      const trkObj = f.track && HX.track ? HX.track(f.track) : null;
      const trackLabel = (trkObj && trkObj.name) || (f.track === 'm' ? 'Master' : f.track) || 'Mix';
      const actions = approved
        ? [{ id: 'undo', label: 'Undo', style: 'quiet' }]
        : (skipped || changed)
          ? []
          : [
              { id: 'approve', label: 'Approve', style: 'primary' },
              { id: 'skip', label: 'Skip', style: 'quiet' },
              { id: 'change', label: 'Change it', style: 'quiet' },
            ];
      items.push({
        id: 'gr-ab-' + f.id,
        rev: idx + 3,
        kind: 'card',
        card: 'ab',
        v: 1,
        title: f.title || f.problem || ('Fix #' + (idx + 1)),
        state: (skipped || changed) ? 'done' : 'open',
        data: {
          guided_review: true,
          local_demo: true,
          finding_id: f.id,
          why: f.why || (f.fix && f.fix.label) || f.problem || 'Measured local finding.',
          where: trackLabel + (f.where ? ' · ' + f.where : ''),
          badge: f.badge || (idx === 0 ? 'Scan + Listener' : 'Measured'),
          amount: f.amount != null ? f.amount : 100,
          decided,
          a: { label: 'A · Now', note: trackLabel },
          b: { label: 'B · With fix', note: (f.fix && f.fix.label) || f.title || 'Proposed fix' },
          matched: 'Level-matched',
        },
        actions,
        result: approved ? 'Approved' : skipped ? 'Skipped' : changed ? 'Changed' : '',
      });
    });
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
        G.localItems.push({
          id: 'gr-ab-open-' + f.id + '-' + Date.now(),
          rev: 1,
          kind: 'card',
          card: 'ab',
          v: 1,
          title: f.title || f.problem || f.id,
          state: 'open',
          data: {
            guided_review: true,
            local_demo: true,
            finding_id: f.id,
            why: f.why || f.problem || 'Measured local finding.',
            where: f.track || 'Mix',
            a: { label: 'A · Now', note: f.track || 'Original' },
            b: { label: 'B · With fix', note: (f.fix && f.fix.label) || f.title || 'Proposed fix' },
            matched: 'Level-matched',
          },
          actions: [
            { id: 'approve', label: 'Approve', style: 'primary' },
            { id: 'skip', label: 'Skip', style: 'quiet' },
            { id: 'change', label: 'Change it', style: 'quiet' },
          ],
          result: '',
        });
        if (G.chatHandle && typeof G.chatHandle.refresh === 'function') G.chatHandle.refresh();
      }
      return Promise.resolve({ ok: true, card });
    }
    return Promise.resolve({ ok: false, card });
  }

  /* ── Trigger Quick Listen + Background Deep Scan ── */
  async function startQuickListen(opts) {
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
          if (r.deep) G.deepJob = { id: r.deep.job_id, label: r.deep.label, state: r.deep.state, pct: 10, pausable: true };
          if (HX.chat && typeof HX.chat.sync === 'function') HX.chat.sync(false);
          if (HX.toast) HX.toast('Quick Listen ready — deep scan running in background', 2400);
          redrawReview();
          return r;
        }
      } catch (e) {
        if (HX.toast) HX.toast((e && e.message) || 'Could not start Quick Listen', 3200);
      }
    }
    /* Demo / practice song fallback */
    if (HX.S && (!HX.S.findings || !HX.S.findings.length) && typeof HX.runScan === 'function') {
      HX.runScan(true);
    }
    G.localItems = buildLocalCardsFromFindings();
    startLocalDeepProgress();
    redrawReview();
    return { ok: true, demo: true };
  }

  function startLocalDeepProgress() {
    if (G.localDeepTimer) { clearInterval(G.localDeepTimer); G.localDeepTimer = null; }
    const job = { id: 'local-deep', label: 'Deep scan', state: 'run', pct: 40, left: 25, note: 'Analyzing snapshot…', pausable: true };
    G.deepJob = job;
    G.localJobs = [job];
    let step = 40;
    G.localDeepTimer = setInterval(() => {
      if (!G.deepJob || G.deepJob.state !== 'run') return;
      step = Math.min(100, step + 20);
      G.deepJob.pct = step;
      G.deepJob.left = Math.max(0, Math.round((100 - step) * 0.4));
      if (step >= 100) {
        G.deepJob.state = 'done';
        G.deepJob.note = 'Deep scan done';
        G.localJobs = [];
        clearInterval(G.localDeepTimer);
        G.localDeepTimer = null;
        if (Array.isArray(G.localItems)) {
          G.localItems.push({ id: 'gr-deep-done-' + Date.now(), rev: 1, kind: 'note', text: 'Deep scan done: snapshot verified with no stale edits.' });
        }
      }
      if (G.chatHandle && typeof G.chatHandle.refresh === 'function') G.chatHandle.refresh();
      updateBarChip();
    }, 3500);
  }

  function jobControl(action) {
    const j = G.deepJob;
    if (!j) return;
    if (j.id === 'local-deep') {
      if (action === 'pause') j.state = 'paused';
      else if (action === 'resume') j.state = 'run';
      else if (action === 'cancel') {
        j.state = 'cancelled';
        G.localJobs = [];
        if (G.localDeepTimer) { clearInterval(G.localDeepTimer); G.localDeepTimer = null; }
      }
      if (G.chatHandle && typeof G.chatHandle.refresh === 'function') G.chatHandle.refresh();
      updateBarChip();
      return;
    }
    if (HX.chat && typeof HX.chat.jobAct === 'function') {
      HX.chat.jobAct(j.id, action);
    }
  }

  function updateBarChip() {
    const chip = G.hostEl && G.hostEl.querySelector ? G.hostEl.querySelector('#grDeepChip') : null;
    if (!chip) return;
    const j = G.deepJob;
    if (!j || j.state === 'done' || j.state === 'cancelled') {
      chip.hidden = true;
      return;
    }
    chip.hidden = false;
    const pct = j.pct != null ? (' ' + Math.round(j.pct) + '%') : '';
    const lbl = chip.querySelector('.gr-chip-lbl');
    if (lbl) lbl.textContent = (j.label || 'Deep scan') + pct + (j.state === 'paused' ? ' (paused)' : '…');
  }

  function buildTryNoteBanner() {
    if (!shouldShowTryNote()) return null;
    return h('div.gr-try-banner#rvTryGuidedBanner', { role: 'status', 'aria-live': 'polite' },
      h('span.gr-try-copy', null,
        h('b', null, 'Try guided Review'),
        ' — Review now opens as a step-by-step chat with level-matched A/B cards and a background deep scan. Your decisions stay in sync.'),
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
    if (!G.serverLoaded) loadServerState(G.activeDir);
    syncDockVisibilityForReview();

    const songName = (ctx && ctx.songName) || (G.session && G.session.project) || (HX.S && HX.S.session && HX.S.session.name) || 'Current song';
    const findingsCount = (ctx && typeof ctx.findingsCount === 'number')
      ? ctx.findingsCount
      : ((G.session && Array.isArray(G.session.findings)) ? G.session.findings.length : ((HX.S && HX.S.findings) ? HX.S.findings.length : 0));

    el.innerHTML = '';
    const shell = h('div.gr-shell#guidedReviewShell', { 'data-review-layout': 'guided' });

    const deepActive = G.deepJob && (G.deepJob.state === 'run' || G.deepJob.state === 'paused');
    const deepChip = h('div.gr-chip#grDeepChip', { hidden: !deepActive, role: 'status', 'aria-live': 'polite' },
      h('span.gr-chip-dot', { 'aria-hidden': 'true' }),
      h('span.gr-chip-lbl', null, deepActive ? ((G.deepJob.label || 'Deep scan') + (G.deepJob.pct != null ? ' ' + Math.round(G.deepJob.pct) + '%' : '') + '…') : ''),
      h('button.btn.sm.quiet', {
        type: 'button',
        'aria-label': deepActive && G.deepJob.state === 'paused' ? 'Resume deep scan' : 'Pause deep scan',
        onclick: () => jobControl(G.deepJob && G.deepJob.state === 'paused' ? 'resume' : 'pause'),
      }, deepActive && G.deepJob.state === 'paused' ? 'Resume' : 'Pause'),
      h('button.btn.sm.quiet', {
        type: 'button',
        'aria-label': 'Cancel deep scan',
        onclick: () => jobControl('cancel'),
      }, 'Cancel'));

    const listenerPill = h('span.gr-meta-pill', {
      title: (G.listener && G.listener.note) || 'Local scan only',
    }, (G.listener && G.listener.configured) ? ('Listener: ' + (G.listener.label || 'On')) : 'Local scan');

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
          'data-info': 'Run Quick Listen (fast scan + optional Listener excerpt) and start a background deep scan from a snapshot',
        }, '⚡ Quick Listen'),
        G.snapshotStale ? h('button.btn.sm.quiet#grDeeperBtn', {
          type: 'button',
          onclick: () => runDeeper('quick_mix'),
          'data-info': 'Session changed since snapshot — run a deeper scan to refresh findings',
        }, 'Run a deeper scan') : null,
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

    const chatHost = h('div.gr-chat-host#grChatHost');
    shell.append(topBar, chatHost);
    el.append(shell);

    if (G.chatHandle && typeof G.chatHandle.unmount === 'function') {
      try { G.chatHandle.unmount(); } catch (_) {}
      G.chatHandle = null;
    }

    const useLocalDemo = !(HX.mcp && HX.mcp.connected) && !G.activeDir;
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
        mountOpts.localJobs = G.localJobs;
        mountOpts.onCardAction = handleLocalCardAction;
        mountOpts.onJobAction = (_jid, act) => jobControl(act);
        mountOpts.onSend = (txt) => {
          if (!Array.isArray(G.localItems)) G.localItems = [];
          G.localItems.push({ id: 'gr-u-' + Date.now(), rev: 1, kind: 'user', text: txt });
          G.localItems.push({
            id: 'gr-a-' + (Date.now() + 1),
            rev: 1,
            kind: 'assistant',
            text: 'Got it — I will prioritize fixes around **' + txt + '**. Audition the A/B cards above or click **Quick Listen** anytime.',
          });
          if (G.chatHandle && typeof G.chatHandle.refresh === 'function') G.chatHandle.refresh();
        };
      } else {
        mountOpts.onCardAction = (card, action, value) => {
          return HX.chat.cardAct(card.id, action, value, card.rev).then((r) => {
            if (HX.realReview && typeof HX.realReview.refresh === 'function') {
              HX.realReview.refresh(false);
            }
            return r;
          });
        };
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
          G.deepJob = { id: r.job_id, label: r.label || ('Deeper scan (' + m + ')'), state: r.state || 'run', pct: 10, pausable: true };
          if (HX.chat && typeof HX.chat.sync === 'function') HX.chat.sync(false);
          redrawReview();
          return r;
        }
      } catch (e) {
        if (HX.toast) HX.toast((e && e.message) || 'Could not start deeper scan', 3200);
      }
    }
    startLocalDeepProgress();
    redrawReview();
    return { ok: true, demo: true };
  }

  /* When chat floats or docks while in Review, re-render Review so Advanced shows underneath floating chat */
  if (HX.on) {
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
    loadServerState,
    _state: G,
  };
})();
