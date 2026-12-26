/* Hypnomix · Review on the engine's session (connected, inside the app): the real hypnomix loop.
   Scan = session_save + a bounce of the mix (session_export_mix) + `hypnomix scan SESSION.ardour --mix`, run by the
   app (POST /api/dawreview/scan; progress from GET /api/job). Findings, decisions (the same decisions.json as
   `hypnomix fix --decide`) and Apply (`hypnomix fix --approved --out "<snapshot> (HypnoMix).ardour"`) go through
   hypnomix/app/dawreview.py. Opening the new snapshot is the supervisor's POST /api/daw/open, after a click.
   A/B of clip and mixer fixes: `hypnomix abset` writes "<snapshot> (A-B).ardour" (POST /api/dawreview/abset); once the
   engine has it open, A / B / Blind switch each finding over MCP (ab_use_playlist, or the track's fader / pan / mute),
   with the louder side turned down on the master fader by the measured match_db. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const _EXCLUDED_KEY = 'hx.review.excludedGroups';
  const _AUTO_APPLY_KEY = 'hx.review.autoApply';
  function _loadExcludedGroups() {
    try {
      const raw = window.localStorage && window.localStorage.getItem(_EXCLUDED_KEY);
      const obj = raw ? JSON.parse(raw) : {};
      return (obj && typeof obj === 'object') ? obj : {};
    } catch (_) { return {}; }
  }
  function _loadAutoApply() {
    try { return !!(window.localStorage && window.localStorage.getItem(_AUTO_APPLY_KEY) === '1'); }
    catch (_) { return false; }
  }
  const R = { st: null, data: null, cur: 0, job: null, busy: '', confirm: null, note: false, ev: {}, lastOut: '', err: '', log: [], applied: {}, liveApplied: {}, liveSnapSaved: false, abPlay: null, loading: false,
    ab: null, flip: null, want: null, blind: null, moreOpen: false, summaryCollapsed: true, mixRecsOpen: false, masterRecsOpen: false,
    viewMode: 'grouped', openGroups: {}, amounts: {}, groupAmounts: {}, itemOverrides: {}, globalAmount: 100,
    excludedGroups: _loadExcludedGroups(), autoApply: _loadAutoApply() };

  function isGroupIncluded(gk) { return !R.excludedGroups || !R.excludedGroups[gk]; }
  function toggleGroupIncluded(gk) {
    if (!gk) return;
    if (!R.excludedGroups) R.excludedGroups = {};
    if (R.excludedGroups[gk]) delete R.excludedGroups[gk];
    else R.excludedGroups[gk] = true;
    try { if (window.localStorage) window.localStorage.setItem(_EXCLUDED_KEY, JSON.stringify(R.excludedGroups)); } catch (_) {}
    draw();
  }
  function setAutoApply(on) {
    R.autoApply = !!on;
    try { if (window.localStorage) window.localStorage.setItem(_AUTO_APPLY_KEY, R.autoApply ? '1' : '0'); } catch (_) {}
    draw();
  }

  /* ── User-Edit Protection: never silently overwrite manual changes made after a review ── */
  const _PROTECT_PREFIX = 'hx.review.userEdits.v1:';
  const _RP = {
    sessionKey: '',
    appliedAt: 0,
    edits: [],           // [{ key, trackId, trackName, isMaster, param, family, label, ts }]
    overrideIds: {},     // { [findingId]: true } — explicitly unlocked for current review only
    dismissed: false,
  };
  function _rpSessionKey() {
    const s = S && S.session;
    const base = (s && (s.path || s.id || s.name))
      || (R.st && R.st.session && String(R.st.session).split(/[\\/]/).pop().replace(/\.ardour$/i, ''))
      || 'default';
    return String(base || 'default');
  }
  function _rpLoad() {
    const key = _rpSessionKey();
    if (_RP.sessionKey === key) return;
    _RP.sessionKey = key;
    _RP.overrideIds = {};
    _RP.dismissed = false;
    try {
      const raw = window.localStorage && window.localStorage.getItem(_PROTECT_PREFIX + key);
      const parsed = raw ? JSON.parse(raw) : null;
      _RP.appliedAt = (parsed && Number(parsed.appliedAt)) || 0;
      _RP.edits = (parsed && Array.isArray(parsed.edits)) ? parsed.edits.slice(-64) : [];
    } catch (_) {
      _RP.appliedAt = 0;
      _RP.edits = [];
    }
  }
  function _rpSave() {
    const key = _rpSessionKey();
    _RP.sessionKey = key;
    try {
      if (window.localStorage) {
        window.localStorage.setItem(_PROTECT_PREFIX + key, JSON.stringify({
          appliedAt: _RP.appliedAt,
          edits: _RP.edits.slice(-64),
        }));
      }
    } catch (_) {}
  }
  function _rpParamFamily(rawParam, kind, title, device) {
    const s = [rawParam, kind, title, device].filter(Boolean).join(' ').toLowerCase();
    if (/\b(fader|faderdb|gain|clipgain|level|volume|trim|vocallevel|harmony|lufs|loudness)\b/.test(s)) return 'level';
    if (/\b(pan|width|stereo)\b/.test(s)) return 'pan';
    if (/\b(mute|solo|arm|send)\b/.test(s)) return 'routing';
    if (/\b(tune|pitch|transpose)\b/.test(s)) return 'pitch';
    if (/\b(edge|nudge|stack|timing|start|len|offs|fadein|fadeout|clip)\b/.test(s)) return 'timing';
    if (/\b(device|devparam|devon|insert|plugin|eq|comp|limiter|mask|res|hiss|peak|deess|reverb|delay|ceiling|sidechain|dehiss)\b/.test(s)) return 'device';
    return 'other';
  }
  function _rpTrackInfo(trackIdOrName) {
    const raw = String(trackIdOrName || '').trim();
    if (!raw) return { id: '', name: '', isMaster: false };
    const tr = (HX.track && HX.track(raw)) || null;
    if (tr) {
      return {
        id: String(tr.id || raw),
        name: String(tr.name || '').trim(),
        isMaster: !!(tr.isMaster || String(tr.id) === 'm' || /^master$/i.test(String(tr.name || ''))),
      };
    }
    const all = (HX.allTracks && HX.allTracks()) || [];
    const byName = all.find((t) => t && String(t.name || '').trim().toLowerCase() === raw.toLowerCase());
    if (byName) {
      return {
        id: String(byName.id || ''),
        name: String(byName.name || raw).trim(),
        isMaster: !!(byName.isMaster || String(byName.id) === 'm' || /^master$/i.test(String(byName.name || ''))),
      };
    }
    return {
      id: raw,
      name: raw,
      isMaster: /^(m|master)$/i.test(raw),
    };
  }
  function _rpRecordEdit(entry) {
    _rpLoad();
    if (!_RP.appliedAt) return;
    if (!entry || entry.source === 'review' || entry.source === 'system') return;
    const ops = Array.isArray(entry.ops) ? entry.ops : [];
    let changed = false;
    ops.forEach((op) => {
      if (!op) return;
      const param = String(op.param || '').trim();
      if (!param || param === 'color' || param === 'name' || param === 'selected') return;
      const info = _rpTrackInfo(op.trackId || op.track);
      if (!info.id && !info.name) return;
      const family = _rpParamFamily(param, '', entry.label || '', op.devId || '');
      const key = (info.isMaster ? 'master' : (info.id || info.name.toLowerCase())) + ':' + family;
      const idx = _RP.edits.findIndex((e) => e.key === key);
      const rec = {
        key,
        trackId: info.id,
        trackName: info.name || (info.isMaster ? 'Master' : info.id),
        isMaster: info.isMaster,
        param,
        family,
        label: String(entry.label || (info.name + ' ' + param)).trim(),
        ts: Date.now(),
      };
      if (idx >= 0) _RP.edits[idx] = rec;
      else _RP.edits.push(rec);
      changed = true;
    });
    if (changed) {
      _RP.dismissed = false;
      _rpSave();
    }
  }
  function _rpMarkReviewApplied() {
    _rpLoad();
    _RP.appliedAt = Date.now();
    _rpSave();
  }
  function _rpOnNewScan() {
    _rpLoad();
    _RP.overrideIds = {};
    _RP.dismissed = false;
  }
  /* one draw asks about every finding several times (the counts, the rows, the groups): the answer is worked out once
     per finding per draw and dropped when the draw ends, so a click always reads the edits as they are now */
  let _rpMemo = null;
  function _rpMatchFinding(f) {
    if (!_rpMemo || !f) return _rpMatchFindingNow(f);
    if (_rpMemo.has(f)) return _rpMemo.get(f);
    const m = _rpMatchFindingNow(f);
    _rpMemo.set(f, m);
    return m;
  }
  function _rpMatchFindingNow(f) {
    _rpLoad();
    if (!_RP.appliedAt || !_RP.edits.length || !f) return null;
    if (_RP.overrideIds[f.id]) return null;
    const fTrackRef = f.engine_track || f.track || (f.fix && f.fix.track) || '';
    const fInfo = _rpTrackInfo(fTrackRef);
    const fFix = (f.fix && typeof f.fix === 'object') ? f.fix : {};
    const fFamily = _rpParamFamily(
      fFix.param || f.tool || '',
      f.kind || f.category || '',
      (f.title || f.problem || '') + ' ' + (fFix.label || (typeof f.fix === 'string' ? f.fix : '')),
      fFix.device || ''
    );
    const fIsMaster = fInfo.isMaster || /\b(master|true[\s-]?peak|dbtp|limiter)\b/i.test(String(f.title || f.problem || ''));
    for (let i = _RP.edits.length - 1; i >= 0; i--) {
      const e = _RP.edits[i];
      const sameTrack = (e.isMaster && fIsMaster)
        || (e.trackId && fInfo.id && String(e.trackId) === String(fInfo.id))
        || (e.trackName && fInfo.name && e.trackName.toLowerCase() === fInfo.name.toLowerCase());
      if (!sameTrack) continue;
      if (e.family === fFamily) return e;
      if (e.isMaster && fIsMaster && (e.family === 'level' || e.family === 'device') && (fFamily === 'level' || fFamily === 'device')) return e;
      if (e.family === 'other' || fFamily === 'other') return e;
    }
    return null;
  }
  function _rpIsProtected(f) {
    return !!_rpMatchFinding(f);
  }
  function _rpProtectedList(findings) {
    return (Array.isArray(findings) ? findings : []).filter((f) => _rpIsProtected(f));
  }
  function _rpAllowOverride(findings, onDone) {
    const prot = _rpProtectedList(findings);
    prot.forEach((f) => { _RP.overrideIds[f.id] = true; });
    _RP.dismissed = false;
    if (HX.toast) HX.toast('AI override unlocked for ' + prot.length + ' item' + (prot.length === 1 ? '' : 's') + ' — you can now approve or apply them', 3200);
    if (typeof onDone === 'function') onDone();
  }
  function _rpKeepEdits(findings, skipFn, onDone) {
    const prot = _rpProtectedList(findings);
    _RP.dismissed = true;
    if (typeof skipFn === 'function' && prot.length) skipFn(prot);
    if (HX.toast) HX.toast('Kept your manual edits (' + prot.length + ' review item' + (prot.length === 1 ? '' : 's') + ' ignored)', 2800);
    if (typeof onDone === 'function') onDone();
  }
  function _rpBuildBanner(findings, opts) {
    const prot = _rpProtectedList(findings);
    if (!prot.length || _RP.dismissed) return null;
    const summaryBits = [];
    const seen = new Set();
    prot.forEach((f) => {
      const m = _rpMatchFinding(f);
      const bit = m ? (m.trackName + ' · ' + m.param) : (f.track || 'Track');
      if (!seen.has(bit)) { seen.add(bit); summaryBits.push(bit); }
    });
    const listText = summaryBits.slice(0, 4).join(', ') + (summaryBits.length > 4 ? ' +' + (summaryBits.length - 4) + ' more' : '');
    return h('div.rv-confirm.rv-protect-banner#rvUserEditProtectBanner', { role: 'status', 'aria-live': 'polite' },
      h('span.rv-protect-copy', null,
        h('b', null, '🔒 ' + prot.length + ' review item' + (prot.length === 1 ? ' was' : 's were') + ' ignored to protect your manual edits'),
        ' (' + listText + '). Default Apply All will not overwrite your changes. Let the AI override them?'),
      h('div.rv-protect-acts', null,
        h('button.btn.sm#rvAllowAiOverride', {
          type: 'button',
          onclick: () => _rpAllowOverride(prot, opts && opts.onRedraw),
        }, 'Allow AI Override (' + prot.length + ')'),
        h('button.btn.ghost.sm#rvKeepUserEdits', {
          type: 'button',
          onclick: () => _rpKeepEdits(prot, opts && opts.onSkip, opts && opts.onRedraw),
        }, 'Keep My Edits')));
  }
  if (HX.on) {
    HX.on('edit', (entry) => _rpRecordEdit(entry));
    HX.on('review', (ev) => {
      if (ev && (ev.what === 'applied' || ev.what === 'liveapplied')) _rpMarkReviewApplied();
    });
    HX.on('session', () => _rpLoad());
  }
  HX.reviewProtection = {
    isFindingProtected: _rpIsProtected,
    matchFinding: _rpMatchFinding,
    buildBanner: _rpBuildBanner,
    getProtectedFindings: _rpProtectedList,
    getProtectedEdits: () => { _rpLoad(); return _RP.edits.slice(); },
    markReviewApplied: _rpMarkReviewApplied,
    onNewScan: _rpOnNewScan,
    allowOverride: (ids) => {
      (Array.isArray(ids) ? ids : []).forEach((id) => { _RP.overrideIds[id] = true; });
    },
    reset: () => {
      _RP.appliedAt = 0;
      _RP.edits = [];
      _RP.overrideIds = {};
      _RP.dismissed = false;
      _rpSave();
    },
    getState: () => {
      _rpLoad();
      return { sessionKey: _RP.sessionKey, appliedAt: _RP.appliedAt, edits: _RP.edits.slice(), overrideIds: Object.assign({}, _RP.overrideIds), dismissed: _RP.dismissed };
    },
  };

  /* What a scan found, in one line and two short lists. Only the scan's own findings: no advice where there is nothing to say. */
  function scanSummary(findings) {
    const items = (Array.isArray(findings) ? findings : []).filter(Boolean);
    const masterRx = /\b(master|true[\s-]?peak|dbtp|lufs|aac|loudness|limiter|ceiling|clipping|translation|codec|stereo\s+width|bus\s+comp)\b/i;
    const weight = (f) => { const v = String(f.severity || f.sev || '').toLowerCase(); return v === 'high' || v === 'bad' ? 3 : v === 'med' || v === 'medium' || v === 'warn' ? 2 : 1; };
    const isMaster = (f) => ['measure', 'qc', 'translate'].includes(String(f.tool || '').toLowerCase())
      || masterRx.test([f.tool, f.kind, f.problem, f.fix, f.track, f.engine_track].filter(Boolean).join(' '));
    const text = (f) => {
      const tr = String(f.engine_track || f.track || ''), what = String(f.plain || f.problem || '').replace(/\s+/g, ' ').trim();
      return !what ? '' : tr && tr.toLowerCase() !== 'mix' && !what.toLowerCase().includes(tr.toLowerCase()) ? tr + ': ' + what : what;
    };
    /* the worst first; what one check found many times on one track is one line that says how often */
    const first = (list, n) => {
      const kinds = new Map();
      list.filter((f) => text(f) && String(f.severity || '').toLowerCase() !== 'info').sort((a, b) => weight(b) - weight(a)).forEach((f) => {
        const key = [f.tool, f.tool === 'timing' ? '' : f.kind, f.engine_track || f.track].join('|');        /* a hit off the beat is one, whichever beat */
        if (kinds.has(key)) kinds.get(key).n++; else kinds.set(key, { t: text(f), n: 1 });
      });
      return [...kinds.values()].slice(0, n).map((k) => k.t + (k.n > 1 ? ' (and ' + (k.n - 1) + ' more like it)' : ''));
    };
    const master = items.filter(isMaster), mix = items.filter((f) => !master.includes(f));
    const high = items.filter((f) => weight(f) === 3).length;
    const tracks = [...new Set(items.map((f) => String(f.engine_track || f.track || '').trim()).filter((t) => t && t !== '—' && t.toLowerCase() !== 'mix'))];
    const parts = [mix.length ? mix.length + ' about the mix' : '', master.length ? master.length + ' about loudness and mastering' : ''].filter(Boolean);
    const line = !items.length ? 'The scan found nothing to fix.'
      : items.length + (items.length === 1 ? ' finding: ' : ' findings: ') + parts.join(', ')
        + (tracks.length ? ', on ' + tracks.slice(0, 3).join(', ') + (tracks.length > 3 ? ' and ' + (tracks.length - 3) + ' more' : '') : '') + '.'
        + (high ? ' Start with the ' + (high === 1 ? 'one' : high) + ' marked high.' : '');
    return { line, mix: first(mix, 4), master: first(master, 3), mixCount: mix.length, masterCount: master.length };
  }
  HX.scanSummary = scanSummary;
  HX.scanSummaryCard = summaryCard;        /* the demo below draws the same card */

  /* The card above the findings. `st` keeps what is folded: { summaryCollapsed, mixRecsOpen, masterRecsOpen } */
  function summaryCard(sum, st, redraw) {
    const plain = (t) => String(t || '').replace(/`/g, '');                 // finding text quotes names in backticks; the card shows plain text
    const column = (cls, title, items, key) => (!items.length ? null : h('div.rv-rec-col.' + cls, null,
      h('button.rv-rec-title', {
        type: 'button', 'aria-expanded': String(!!st[key]),
        style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', background: 'none', border: 0, padding: '2px 0', color: 'inherit', cursor: 'pointer', textAlign: 'left' },
        onclick: () => { st[key] = !st[key]; redraw(); },
      }, h('span', null, title + ' (' + items.length + ')'), h('span', { style: { opacity: '0.75' } }, st[key] ? '▴' : '▾')),
      st[key] ? h('ul.rv-rec-list', null, items.map((t) => h('li', null, plain(t)))) : null));
    const fold = () => { st.summaryCollapsed = !st.summaryCollapsed; redraw(); };
    return h('div.rv-reports#rvScanSummary', null,
      h('div.rv-rep-tabs', { style: { cursor: 'pointer' }, onclick: fold },
        h('b.rv-rep-head', null, st.demo ? 'What a scan finds' : 'What the scan found'),
        h('span.rv-rep-sub', null, 'Mix ' + sum.mixCount + ' · Mastering ' + sum.masterCount),
        h('button.btn.ghost.sm', {
          type: 'button', style: { marginLeft: 'auto' }, 'aria-expanded': String(!st.summaryCollapsed),
          onclick: (e) => { e.stopPropagation(); fold(); },
        }, st.summaryCollapsed ? 'Show ▾' : 'Hide ▴')),
      st.summaryCollapsed ? null : h('div.rv-rep-body', null,
        h('p.rv-rep-summary-line#rvScanSummaryText', null, plain(sum.line)),
        sum.mix.length || sum.master.length ? h('div.rv-rec-grid', null,
          column('rv-rec-mix', 'First for the mix', sum.mix, 'mixRecsOpen'),
          column('rv-rec-master', 'First for mastering', sum.master, 'masterRecsOpen')) : null));
  }

  function ensureReviewPolishStyles() {
    if (typeof document === 'undefined' || !document.head || typeof document.getElementById !== 'function' || typeof document.createElement !== 'function') return;
    if (document.getElementById('hxReviewCardPolish')) return;
    const st = document.createElement('style');
    st.id = 'hxReviewCardPolish';
    st.textContent = [
      '.rv-bar .rv-apply-all { font-weight: 600; padding: 0 10px; }',
      '.rv-apply-why { margin: 2px 12px 0; font-size: var(--fs-xs); color: var(--tx3); line-height: 1.35; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }',
      '.rv-global-strength-wrap { display: inline-flex; align-items: center; gap: 5px; padding: 0 6px 0 2px; border: 1px solid var(--line2); border-radius: var(--r1); background: var(--bg2); height: 22px; flex-shrink: 0; }',
      '.rv-global-strength-wrap .rv-global-str { border: 0; background: transparent; }',
      '.rv-global-slider { width: 68px; accent-color: var(--ai); cursor: pointer; margin: 0; height: 14px; }',
      '.rv-global-str-val { font-size: var(--fs-2xs); color: var(--tx1); min-width: 30px; text-align: right; white-space: nowrap; }',
      '.rv-group { border-bottom: 1px solid var(--line); background: var(--bg1); }',
      '.rv-group.is-manual { background: var(--bg0); }',
      '.rv-group.is-manual .rv-grp-ti b { color: var(--tx2); }',
      '.rv-group-head { display: flex; align-items: center; gap: 8px; padding: 7px 12px 5px; cursor: pointer; min-width: 0; }',
      '.rv-grp-chk { flex: none; width: 14px; height: 14px; margin: 0; accent-color: var(--acc); cursor: pointer; }',
      '.rv-auto-row { display: inline-flex; align-items: center; gap: 6px; margin-top: 6px; font-size: var(--fs-xs); color: var(--tx1); cursor: pointer; user-select: none; }',
      '.rv-auto-row input { width: 14px; height: 14px; margin: 0; accent-color: var(--acc); cursor: pointer; }',
      '.rv-grp-ti { display: flex; flex-direction: column; min-width: 0; flex: 1; gap: 1px; }',
      '.rv-grp-one-pill { flex: none; height: 18px; min-height: 18px; padding: 0 7px; font: 500 var(--fs-2xs)/16px var(--ui); color: var(--tx2); background: transparent; border: 1px solid var(--line2); border-radius: 9px; cursor: pointer; white-space: nowrap; }',
      '.rv-grp-one-pill:hover { background: var(--bg3); color: var(--tx0); border-color: var(--tx3); }',
      '.rv-grp-one-pill.on { background: var(--bg2); background: color-mix(in srgb, var(--acc) 14%, var(--bg2)); color: var(--acc); border-color: var(--acc); border-color: color-mix(in srgb, var(--acc) 45%, var(--line2)); }',
      '.rv-group-ctls { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 8px; padding: 2px 12px 8px 28px; min-width: 0; }',
      '.rv-group-ctls .rv-strength.compact { display: inline-flex; align-items: center; gap: 5px; flex: 0 1 auto; min-width: 0; }',
      '.rv-group-ctls .rv-str-seg button { min-height: calc(22px * min(var(--ui-scale, 1), 1.35)); height: auto; padding: 2px 6px; font-size: var(--fs-2xs); line-height: 1.2; }',
      '.rv-group-ctls .rv-str-slider { width: 64px; min-width: 44px; flex: 0 1 64px; }',
      '.rv-group-ctls .rv-str-val { min-width: 32px; text-align: right; font-size: var(--fs-2xs); }',
      '.rv-grp-btns { display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; margin-left: auto; flex-shrink: 0; max-width: 100%; }',
      '.rv-grp-btns .btn.sm { min-height: calc(22px * min(var(--ui-scale, 1), 1.35)); height: auto; padding: 2px 8px; font-size: var(--fs-2xs); line-height: 1.2; border-radius: var(--r1); white-space: nowrap; display: inline-flex; align-items: center; justify-content: center; }',
      '.rv-ab-status { color: var(--tx2); font-size: var(--fs-xs); }',
      '.rv-ab-status.is-warn { color: var(--warn, var(--tx1)); }',
      '.scanbar.rv-indet i { width: 35% !important; animation: rvIndet 1.1s ease-in-out infinite alternate; }',
      '@keyframes rvIndet { from { margin-left: 0; } to { margin-left: 65%; } }',
      '@media (prefers-reduced-motion: reduce) { .scanbar.rv-indet i { animation: none; width: 100% !important; opacity: 0.45; } }',
      '.rv-grp-btns .rv-grp-approve.is-approved { background: var(--bg2); background: color-mix(in srgb, var(--ok) 14%, var(--bg2)); border-color: var(--ok); border-color: color-mix(in srgb, var(--ok) 55%, var(--line2)); color: var(--ok); }',
    ].join('\n');
    document.head.appendChild(st);
  }
  HX.ensureReviewPolishStyles = ensureReviewPolishStyles;
  let root = null;
  const STAGES = 11;                                     // the scan's groups (names, files, clips, ... stems)
  const itemAmtTimers = {};
  const grpAmtTimers = {};

  const api = HX.api;
  const add = (el, ...kids) => el.append(...kids.filter((k) => k != null && k !== false));
  const decOf = (f) => { const e = R.data && R.data.decisions[f.id]; return e ? (typeof e === 'string' ? e : e.decision) : ''; };
  const isLiveApplied = (f) => !!(R.liveApplied && R.liveApplied[f.id]);
  const liveStrengthOf = (f) => {
    const e = R.liveApplied && R.liveApplied[f.id];
    if (!e) return null;
    const s = +e.strength;
    return Math.round(s > 0 && s <= 1 ? s * 100 : s);
  };
  const statusOf = (f) => (R.applied[f.id] || isLiveApplied(f)) ? 'applied' : ({ approve: 'approved', skip: 'skipped', change: 'changed' }[decOf(f)] || (f.handling === 'question' || f.handling === 'info' ? 'info' : 'open'));
  const list = () => (R.data ? R.data.findings : []);
  const sevOf = (f) => (f.severity === 'high' ? 'high' : f.severity === 'medium' ? 'med' : 'low');
  const sevRank = (f) => (f.severity === 'high' ? 0 : f.severity === 'medium' ? 1 : 2);
  const trackOf = (f) => (f.engine_track && HX.trackByName(f.engine_track)) || null;
  const fmtAt = (s) => (s == null ? 'whole' : HX.bbtStr(HX.secToBeats(s)).replace(/\. /g, '.').replace(/\.\d+$/, ''));
  const count = (st) => list().filter((f) => statusOf(f) === st).length;
  const qs = (o) => Object.keys(o).map((k) => k + '=' + encodeURIComponent(o[k])).join('&');
  const cleanText = (s) => String(s || '').replace(/`([^`]*)`/g, '$1');
  /* the scan's words also speak to the command line: here a command is left out, and a whole report gets a name */
  const COMMAND = /`[^`]*(?:hypnomix |fix DIR|--)[^`]*`/;
  const sentence = (s) => cleanText(s).replace(/^LOW END: /, 'Low end: ').replace(/^[a-z]/, (c) => c.toUpperCase());
  const problemWords = (f) => sentence(f.plain && /^(qc|translate)$/.test(String(f.tool || '').toLowerCase()) ? f.plain : f.problem);
  const fixWords = (f) => sentence(f.plain_fix && COMMAND.test(String(f.fix || '')) ? f.plain_fix : f.fix);
  const clampAmt = (v) => Math.round(HX.clamp(Number.isFinite(+v) ? +v : 100, 5, 100));
  function questionChoices(f) {
    if (!f || (f.handling !== 'question' && f.applies !== 'answer')) return [];
    const out = [];
    const addOpt = (val, label) => {
      if (!val || out.some((x) => x.value === val)) return;
      out.push({ value: val, label: label || val });
    };
    if (Array.isArray(f.notes) && f.notes.length) {
      f.notes.filter(Boolean).forEach((n) => addOpt(String(n), 'Use ' + n));
      addOpt('both', 'Both fit');
      addOpt('leave', 'Leave as sung');
      return out;
    }
    if (Array.isArray(f.choices) && f.choices.length) {
      f.choices.filter(Boolean).forEach((c) => addOpt(String(c), String(c)));
      return out;
    }
    const m = /([A-G][#b]?)\s+vs\.?\s+([A-G][#b]?)/i.exec(String(f.problem || '') + ' ' + String(f.fix || ''));
    if (m) {
      addOpt(m[1], 'Use ' + m[1]);
      addOpt(m[2], 'Use ' + m[2]);
      addOpt('both', 'Both fit');
      addOpt('leave', 'Leave as sung');
    }
    return out;
  }
  async function answerQuestion(f, choice) {
    if (!f || R.busy || R.deciding || !R.data || !R.data.dir) return;
    const curEntry = R.data.decisions && R.data.decisions[f.id];
    const curNote = curEntry && typeof curEntry === 'object' ? String(curEntry.note || '') : '';
    const same = curNote === choice.value;
    const decision = same ? 'clear' : (choice.value === 'leave' ? 'skip' : 'approve');
    R.deciding = true;
    try {
      const e = await api.post('/api/dawreview/decide', { dir: R.data.dir, id: f.id, decision, note: same ? '' : choice.value });
      if (same) delete R.data.decisions[f.id];
      else R.data.decisions[f.id] = e;
      HX.toast(same ? 'Cleared answer' : ('Selected: ' + choice.label), 1800);
    } catch (err) {
      HX.toast(err.message || String(err), 3200);
    } finally {
      R.deciding = false;
    }
    draw();
  }
  const isTuneAlignItem = (f) => !!(f && (
    f.separate_workflow === 'tune_align' ||
    f.tool === 'tune' || f.tool === 'vocalign' || f.tool === 'timing' ||
    (f.edit && (f.edit.op === 'timing' || f.edit.op === 'tune'))
  ));
  function openFindingInTuneAlign(f, opener) {
    if (!f) return;
    const t = trackOf(f);
    if (!t) {
      HX.toast && HX.toast('Could not find track “' + (f.engine_track || f.track || '') + '” in the open session.', 3600);
      return;
    }
    const audioClips = (t.clips || []).filter((c) => c && c.kind === 'audio');
    let clip = null;
    if (audioClips.length) {
      const targetBeat = f.at_s != null && HX.secToBeats ? HX.secToBeats(f.at_s) : null;
      const unmuted = audioClips.filter((c) => !c.muted);
      const pool = unmuted.length ? unmuted : audioClips;
      if (targetBeat != null && Number.isFinite(targetBeat)) {
        clip = pool.find((c) => targetBeat >= (c.start || 0) && targetBeat <= (c.start || 0) + (c.length || 0))
          || pool.slice().sort((a, b) => Math.abs((a.start || 0) - targetBeat) - Math.abs((b.start || 0) - targetBeat))[0];
      } else {
        clip = pool[0];
      }
    }
    if (HX.setView) HX.setView('arrange');
    if (S && S.ui) {
      S.ui.trackId = t.id;
      if (clip) S.ui.clipId = clip.id;
    }
    if (f.at_s != null && HX.secToBeats && HX.locate) {
      try { HX.locate(HX.secToBeats(Math.max(0, f.at_s - 1))); } catch (_) {}
    }
    if (clip && HX.tuneAlign && HX.tuneAlign.open) {
      HX.tuneAlign.open(t, clip, opener);
    } else {
      HX.toast && HX.toast('Opened ' + t.name + ' in Arrange — select an audio clip and click Tune… to open Tune & Align.', 4200);
    }
  }
  const canApproveItem = (f) => !isTuneAlignItem(f) && !['blocked', 'question', 'info'].includes(f.handling);
  const isScalableItem = (f) => f.scalable !== false && canApproveItem(f) && !(f.edit && f.edit.op === 'mpe-discrete');
  const groupKeyOf = (f) => f.group_key || ((f.tool || 'other') + ':' + (f.kind || f.tool || 'item'));
  const GROUP_TITLES = {
    'voices:harmony-over-lead': 'Harmony Over Lead Vocal',
    'voices:harmony_over_lead': 'Harmony Over Lead Vocal',
    'harmony:over-lead': 'Harmony Over Lead Vocal',
    'vocallevel:*': 'Vocal Line Level Jumps',
    'vocal:level': 'Vocal Line Level Jumps',
    'clips:cut': 'Comp Cut Level Jumps',
    'edges:cut': 'Comp Cut Level Jumps',
    'clips:spike': 'Audio Spikes & Bursts',
    'clips:burst': 'Audio Spikes & Bursts',
    'clips:dip': 'Audio Spikes & Bursts',
    'edges:click': 'Clip Edge Clicks & Fades',
    'edges:fade': 'Clip Edge Clicks & Fades',
    'clips:edge': 'Clip Edge Clicks & Fades',
    'devices:comp': 'Compressor Settings',
    'devices:ace-comp': 'Compressor Settings',
    'sidechain:comp': 'Compressor Settings',
    'tune:*': 'Pitch & Tuning',
    'timing:stack': 'Vocal Stack Timing',
    'timing:vocal': 'Vocal Stack Timing',
    'timing:downbeat': 'Downbeat Timing',
    'timing:beat': 'Beat & Pocket Timing',
    'timing:pocket': 'Beat & Pocket Timing',
    'timing:*': 'Beat & Pocket Timing',
    'voices:*': 'Harmony Balance',
    'harmony:*': 'Harmony Balance',
    'sibilance:*': 'Sibilance & De-Essing',
    'deess:*': 'Sibilance & De-Essing',
    'breaths:*': 'Vocal Breaths',
    'cliplevel:quiet': 'Quiet Recordings',
    'cliplevel:hot': 'Hot Recordings',
    'automation:*': 'Automation & Mix Intent',
    'masking:*': 'Frequency Masking',
    'mask:*': 'Frequency Masking',
    'duck:*': 'Sidechain & Ducking',
    'sidechain:*': 'Sidechain & Ducking',
    'smooth:*': 'Resonance Smoothing',
    'dehiss:*': 'Noise Floor & Hiss',
    'noise:*': 'Noise Floor & Hiss',
    'measure:*': 'Loudness & True Peak',
    'qc:*': 'Loudness & True Peak',
    'translate:*': 'Loudness & True Peak',
    'name:*': 'Track Names',
    'order:*': 'Track Order',
    'tidy:*': 'Track Cleanup',
    'refs:*': 'Missing Audio Files',
    'mpe:*': 'MPE Expression Curves',
  };
  function groupTitleOf(f) {
    if (f.group_title) return cleanText(f.group_title);
    const tool = String(f.tool || 'other').toLowerCase(), kind = String(f.kind || f.tool || 'item').toLowerCase();
    const hit = GROUP_TITLES[tool + ':' + kind] || GROUP_TITLES[tool + ':*'] || GROUP_TITLES[kind + ':*'];
    if (hit) return hit;
    const raw = cleanText(f.kind && f.kind !== f.tool ? f.kind : (f.tool || 'Other Findings')).replace(/[_-]+/g, ' ').trim();
    return raw ? raw.charAt(0).toUpperCase() + raw.slice(1) : 'Other Findings';
  }
  function amountOf(f) {
    if (R.amounts[f.id] != null) return R.amounts[f.id];
    const e = R.data && R.data.decisions && R.data.decisions[f.id];
    if (e && typeof e === 'object' && e.amount != null) return +e.amount;
    const gk = groupKeyOf(f);
    if (R.groupAmounts[gk] != null) return R.groupAmounts[gk];
    return f.default_amount != null ? +f.default_amount : R.globalAmount;
  }
  function scaledDeltaText(f, amt) {
    const s = clampAmt(amt) / 100;
    const fmtDb = (v) => {
      const r = Math.round(v * 10) / 10;
      return (r > 0 ? '+' : r < 0 ? '−' : '') + Math.abs(r).toFixed(1) + ' dB';
    };
    if (f.change_db != null) return fmtDb(+f.change_db * s);
    if (f.edit && f.edit.db != null) return fmtDb(-Math.abs(+f.edit.db) * s);
    if (f.edit && f.edit.size != null) {
      const baseAmt = f.edit.amount != null ? +f.edit.amount : 0.5;
      return fmtDb(-Math.abs(+f.edit.size * baseAmt) * s);
    }
    if (f.edit && f.edit.gain_db != null) return fmtDb(+f.edit.gain_db * s);
    if (f.eq && f.eq.gain_db != null) return fmtDb(+f.eq.gain_db * s);
    if (f.edit && f.edit.seconds != null) return Math.round(+f.edit.seconds * 1000 * s) + ' ms';
    if (f.edit && f.edit.ms != null) return Math.round(+f.edit.ms * s) + ' ms';
    return '';
  }
  function buildGroups(L) {
    const map = new Map();
    L.forEach((f, idx) => {
      const key = groupKeyOf(f);
      let g = map.get(key);
      if (!g) {
        g = { key, title: groupTitleOf(f), items: [], openCount: 0, approvedCount: 0, skippedCount: 0, approvableItems: [], scalable: false, maxSevRank: 2 };
        map.set(key, g);
      }
      const item = { f, idx };
      g.items.push(item);
      const st = statusOf(f);
      if (st === 'open') g.openCount++;
      else if (st === 'approved' || st === 'changed') g.approvedCount++;
      else if (st === 'skipped') g.skippedCount++;
      if (canApproveItem(f) && !R.applied[f.id]) g.approvableItems.push(item);
      if (!isTuneAlignItem(f) && (f.handling === 'written' || f.handling === 'file') && !R.applied[f.id]) {
        if (!g.fixableItems) g.fixableItems = [];
        g.fixableItems.push(item);
      }
      const sr = sevRank(f);
      if (sr < g.maxSevRank) g.maxSevRank = sr;
    });
    const groups = Array.from(map.values());
    groups.forEach((g) => {
      if (!g.fixableItems) g.fixableItems = [];
      g.total = g.items.length;
      g.sev = g.maxSevRank === 0 ? 'high' : g.maxSevRank === 1 ? 'med' : 'low';
      g.scalable = g.approvableItems.some((x) => isScalableItem(x.f));
    });
    groups.sort((a, b) => {
      const af = a.fixableItems.length > 0 ? 0 : (a.approvableItems.length > 0 ? 1 : 2);
      const bf = b.fixableItems.length > 0 ? 0 : (b.approvableItems.length > 0 ? 1 : 2);
      if (af !== bf) return af - bf;
      if (af === 0 && b.total !== a.total) return b.total - a.total;
      if (a.maxSevRank !== b.maxSevRank) return a.maxSevRank - b.maxSevRank;
      return b.total - a.total;
    });
    return groups;
  }
  function groupAmountOf(g) {
    if (R.groupAmounts[g.key] != null) return R.groupAmounts[g.key];
    const first = g.approvableItems.find((x) => isScalableItem(x.f));
    return first ? amountOf(first.f) : R.globalAmount;
  }
  function makeStrengthControl({ amount, compact, previewFn, onCommit }) {
    const cur = clampAmt(amount);
    const wrap = h('div.rv-strength' + (compact ? '.compact' : ''), { onclick: (e) => e.stopPropagation() });
    const btns = [['Low', 35], ['Med', 65], ['High', 100]].map(([lbl, val]) => {
      const b = h('button' + (cur === val ? '.on' : ''), {
        type: 'button',
        'data-info': lbl + ' strength (' + val + '%)',
        onclick: (e) => {
          e.stopPropagation();
          slider.value = String(val);
          syncBtns(val);
          valEl.textContent = previewFn(val);
          onCommit(val, true);
        },
      }, lbl);
      b._strVal = val;
      return b;
    });
    const syncBtns = (v) => btns.forEach((b) => b.classList && b.classList.toggle('on', b._strVal === v));
    const seg = h('div.seg.rv-str-seg', null, btns);
    const valEl = h('span.rv-str-val.mono', null, previewFn(cur));
    const slider = h('input.rv-str-slider', {
      type: 'range', min: '5', max: '100', step: '5', value: String(cur),
      'aria-label': 'Fix strength percentage',
      oninput: (e) => {
        e.stopPropagation();
        const v = clampAmt(e.target.value);
        syncBtns(v);
        valEl.textContent = previewFn(v);
        onCommit(v, false);
      },
      onchange: (e) => {
        e.stopPropagation();
        onCommit(clampAmt(e.target.value), true);
      },
    });
    add(wrap, seg, slider, valEl);
    return wrap;
  }
  function fmtEdit(ed) {
    if (!ed || typeof ed !== 'object') return ed ? String(ed) : '';
    const op = String(ed.op || ed.type || ed.action || '').replace(/_/g, ' ');
    const parts = [];
    if (op) parts.push(op);
    if (ed.ms != null) parts.push(ed.ms + ' ms');
    if (ed.db != null) parts.push((ed.db > 0 ? '+' : '') + ed.db + ' dB');
    if (ed.gain_db != null) parts.push((ed.gain_db > 0 ? '+' : '') + ed.gain_db + ' dB');
    if (ed.cents != null) parts.push((ed.cents > 0 ? '+' : '') + ed.cents + ' cents');
    if (ed.bar != null) parts.push('at bar ' + ed.bar);
    else if (ed.at != null) parts.push('at ' + ed.at);
    if (parts.length) return parts.join(' ');
    return Object.keys(ed).map((k) => k.replace(/_/g, ' ') + ' ' + ed[k]).join(', ');
  }

  function finishScan(dir) {
    return async (ok) => {
      if (!ok) { R.err = 'The scan did not finish: ' + (R.log.slice(-3).join(' · ') || 'see the log'); return draw(); }
      if (HX.markSaved) HX.markSaved();   // the scan saved the session first
      R.st = await api.get('/api/dawreview/state').catch(() => R.st);
      const d = dir || (R.st && R.st.dir);
      if (d) await loadFindings(d).catch((e) => (R.err = e.message));
      HX.toast(list().length + (list().length === 1 ? ' finding' : ' findings'));
      HX.emit('review', { what: 'scanned', dir: d || '' });
      draw(); select(R.cur);
      if (R.autoApply) {
        const autoReady = list().filter((f) => !isTuneAlignItem(f) && !R.applied[f.id] && !isLiveApplied(f) && (f.handling === 'written' || f.handling === 'file') && isGroupIncluded(groupKeyOf(f)) && decOf(f) !== 'skip' && decOf(f) !== 'change');
        if (autoReady.length) {
          HX.toast('Auto-applying ' + autoReady.length + ' fix' + (autoReady.length === 1 ? '' : 'es') + '…', 2600);
          await applyAll();
        }
      }
    };
  }

  /* ── state from the app ── */
  async function refresh(force) {
    if (R.loading || R.busy) return;
    if (!force && R.st && R.data) return draw();
    R.loading = true;
    try {
      R.st = await api.get('/api/dawreview/state');
      if (R.st && R.st.live_applied) R.liveApplied = R.st.live_applied;
      /* clear only an error a refresh set: a failed scan / apply stays up (Dismiss) across the engine's reconnect */
      if (!R.st.connected) { R.err = R.st.error; R.errSt = true; } else if (R.errSt) { R.err = ''; R.errSt = false; }
      /* a reload mid-scan: resume only a Review scan of this session (a Songs scan is also kind 'scan') */
      const j = R.st.connected ? await api.get('/api/job?since=0').catch(() => null) : null;
      const mine = !!(j && R.st.session && j.title === 'Review: ' + R.st.session.split(/[\\/]/).pop());
      if (j && j.status === 'running' && j.kind === 'scan' && mine) {
        R.busy = 'scan'; R.job = j; R.loading = false;
        draw();
        follow(j.id, finishScan(j.dir), j);   /* resume from the log this poll already pulled, not since=0 again */
        return;
      }
      if (R.st.scanned) await loadFindings(R.st.dir); else { R.data = null; markers(); }
    } catch (e) { R.err = e.message; R.errSt = true; }
    R.loading = false;
    draw();
  }
  async function loadFindings(dir) {
    const keep = R.data && list()[R.cur] && list()[R.cur].id;
    R.data = await api.get('/api/dawreview/findings?' + qs({ dir }));
    stopAB(); R.abNote = null;   /* the pair may have been rebuilt, or its finding may be gone: never leave a preview playing with nothing on screen to stop it */
    _rpOnNewScan();
    R.applied = {}; (R.data.applied || []).forEach((id) => (R.applied[id] = true));   /* from the scan's fix-log.md */
    R.liveApplied = (R.data && R.data.live_applied) || {};
    R.ev = {};
    if (R.data.intake && R.data.intake.strength && R.intakeDir !== dir) { R.intakeDir = dir; R.globalAmount = clampAmt(R.data.intake.strength); }   /* fixes start at the strength the intake's polish asked for */
    R.ab = await api.get('/api/dawreview/abstate?' + qs({ dir })).catch(() => null);
    const i = keep ? list().findIndex((f) => f.id === keep) : -1;
    const firstFixableOpen = list().findIndex((f) => statusOf(f) === 'open' && (f.handling === 'written' || f.handling === 'file'));
    R.cur = i >= 0 ? i : (firstFixableOpen >= 0 ? firstFixableOpen : Math.max(0, list().findIndex((f) => statusOf(f) === 'open')));
    markers();
  }
  /* a decision or a finding was written by the guided page: read them again (what is being typed there stays) */
  async function reload() {
    if (R.loading || R.busy || !R.data) return;
    const dir = R.data.dir;
    await loadFindings(dir).catch(() => {});
    const at = document.activeElement;
    if (!(root && at && at !== document.body && root.contains(at) && /^(INPUT|TEXTAREA)$/.test(at.tagName) && at.value)) draw();
  }
  /* the findings as markers on the Arrangement's lanes and ruler (the same fields the mock findings carry) */
  function markers() {
    S.findings = list().filter((f) => f.at_s != null).map((f) => { const t = trackOf(f); return { id: f.id, at: HX.secToBeats(f.at_s), track: t ? t.id : null, status: statusOf(f), sev: sevOf(f) }; });
    S.scanned = !!R.data;
    const b = HX.$('#reviewBadge'); if (b) b.textContent = count('open') || '';
    if (HX.reflowToolbars) HX.reflowToolbars();
    if (HX.arrange) HX.arrange.dirty = true;
  }

  /* ── the app's job runner: poll /api/job (twice a second while it runs, never faster) ── */
  async function follow(id, onDone, resume) {
    /* resume: the job reply a page reload already fetched — keep its log and carry on from its offset */
    let since = resume && resume.id === id ? (resume.total || 0) : 0;
    R.log = resume && resume.id === id && Array.isArray(resume.log) ? resume.log.slice(-400) : [];
    R.pctMax = 0;
    R.scanT0 = Date.now();
    const tick = async () => {
      let j;
      try { j = await api.get('/api/job?since=' + since); } catch (e) { R.err = e.message; R.busy = ''; return draw(); }
      if (!j || j.id !== id) { R.busy = ''; return draw(); }
      since = j.total || 0; if (Array.isArray(j.log)) R.log.push(...j.log); if (R.log.length > 400) R.log.splice(0, R.log.length - 400);
      R.job = j; progress();
      if (j.status === 'running') return setTimeout(tick, 500);
      R.busy = '';
      onDone(j.status === 'done', j);
    };
    tick();
  }
  function pct() {
    const j = R.job; if (!j) return 0;
    if (j.status === 'done') return 100;
    if (R.busy === 'scan') {
      const step = j.step || '';
      const p = j.progress || null;
      const hasBounce = /^Bouncing/.test(step) || R.log.some((l) => /bounced the mix/i.test(l));
      const m = /(\d+)%/.exec(step);
      let raw = 0;
      if (/^Saving/.test(step)) {
        raw = 3;
      } else if (/^Preparing/.test(step)) {
        raw = 5;
      } else if (/^Bouncing/.test(step)) {
        raw = 5 + (m ? +m[1] : 0) * 0.28;
      } else {
        const base = hasBounce ? 33 : 6;
        const span = 96 - base;
        const logDone = R.log.filter((l) => /^\s+\w+\s+\d+ findings?\s+\(/.test(l)).length;
        const done = (p && typeof p.done === 'number') ? Math.max(p.done, logDone) : logDone;
        const total = (p && typeof p.total === 'number' && p.total > 0) ? p.total : STAGES;
        const elapsed = (p && typeof p.elapsed === 'number') ? p.elapsed : Math.max(0, (Date.now() - (R.scanT0 || Date.now())) / 1000);
        const grpFrac = Math.min(1, done / total);
        const remFrac = Math.max(0, 1 - grpFrac);
        /* Smooth continuous creep within remaining work so slow parallel groups never look frozen */
        let extra = 0;
        if (p && typeof p.last_total === 'number' && p.last_total > 0) {
          const timeFrac = Math.min(0.95, elapsed / p.last_total);
          extra = Math.max(0, timeFrac - grpFrac) * 0.85;
        } else {
          const slice = Math.min(remFrac, Math.max(1 / total, remFrac * 0.45));
          extra = slice * (1 - Math.exp(-elapsed / 16)) * 0.88;
        }
        raw = Math.min(96, base + (grpFrac + extra) * span);
      }
      R.pctMax = Math.max(R.pctMax || 0, raw);
      return R.pctMax;
    }
    if (j.status !== 'running') return 100;
    /* apply / A/B builds report no counts: ease toward 90% with time (never backwards, never a jump to 50) */
    const el = Math.max(0, (Date.now() - (R.scanT0 || Date.now())) / 1000);
    R.pctMax = Math.max(R.pctMax || 0, 4 + 86 * (1 - Math.exp(-el / 25)));
    return R.pctMax;
  }
  function scanStageText() {
    const j = R.job;
    if (!j) return 'Starting…';
    const step = j.step || 'Starting…';
    const p = j.progress || null;
    const elapsed = (p && typeof p.elapsed === 'number') ? p.elapsed : Math.round(Math.max(0, (Date.now() - (R.scanT0 || Date.now())) / 1000));
    if (p && p.kind === 'scan' && p.total) {
      const parts = [`Scanning ${p.done}/${p.total} groups`];
      if (p.substep) {
        parts.push(String(p.substep));
      } else if (Array.isArray(p.pending) && p.pending.length) {
        const shown = p.pending.slice(0, 3).join(', ') + (p.pending.length > 3 ? ` +${p.pending.length - 3}` : '');
        parts.push('running: ' + shown);
      }
      if (typeof p.eta === 'number' && p.eta > 0 && !p.over) parts.push(`~${p.eta}s left`);
      else if (elapsed > 0) parts.push(`${elapsed}s`);
      return parts.join(' · ');
    }
    if (elapsed > 0 && j.status === 'running') return `${step} · ${elapsed}s`;
    return step;
  }
  function progress() {
    if (!root) return;
    const bar = root.querySelector('.scanbar i'), lab = root.querySelector('.scanstage'), lg = root.querySelector('.rv-log');
    if (!bar) return draw();
    bar.style.width = pct().toFixed(1) + '%';
    if (lab) lab.textContent = scanStageText();
    if (lg) lg.textContent = R.log.slice(-6).join('\n');
  }

  const SCAN_CATS = [
    {
      id: 'artifacts',
      label: 'Audio Artifacts',
      groups: ['clips', 'recordings', 'noise', 'files'],
      tip: 'Clicks, comp cuts, noise floor, sibilance, breaths & missing files (fast — no mix bounce)',
      subs: [
        { id: 'clips', label: 'Comp Cuts & Clicks', kind: 'group', tip: 'Clip boundaries, zero-crossings & edit clicks' },
        { id: 'recordings', label: 'Sibilance & Breaths', kind: 'group', tip: 'Harsh esses & loud breaths on recorded takes' },
        { id: 'noise', label: 'Noise Floor & Hum', kind: 'group', tip: 'Room hiss, hum & noisy silences' },
        { id: 'files', label: 'Missing Files', kind: 'group', tip: 'Broken or missing audio file references' },
      ],
    },
    {
      id: 'vocals',
      label: 'Pitch & Vocals',
      groups: ['vocals'],
      tip: 'Pitch & tuning across vocals, violins/strings & melodic instruments, plus harmony stack timing & vocal levels',
      subs: [
        { id: 'vocals', label: 'Vocals', kind: 'pitchRole', tip: 'Lead & backing vocal pitch, harmony timing & vocal levels' },
        { id: 'strings', label: 'Strings / Violins', kind: 'pitchRole', tip: 'Violin, viola, cello & bowed string intonation' },
        { id: 'brass', label: 'Brass & Winds', kind: 'pitchRole', tip: 'Horns, trumpet, sax, flute & woodwind intonation' },
        { id: 'guitar', label: 'Guitar', kind: 'pitchRole', tip: 'Acoustic & electric guitar tuning checks' },
        { id: 'bass', label: 'Bass', kind: 'pitchRole', tip: 'Electric, synth & upright bass intonation' },
        { id: 'keys', label: 'Keys & Synth', kind: 'pitchRole', tip: 'Piano, synth & melodic pad tuning' },
        { id: 'all', label: 'All Melodic', kind: 'pitchRole', tip: 'Check pitch on every non-drum melodic track' },
      ],
      hasTrackPicker: true,
    },
    {
      id: 'timing',
      label: 'Drum & Band Timing',
      groups: ['timing'],
      tip: 'Drum pocket & instrument timing nudges (no mix bounce)',
      subs: [
        { id: 'drums', label: 'Drums & Perc', kind: 'timingRole', tip: 'Kick, snare, hats, toms & percussion pocket' },
        { id: 'bass', label: 'Bass', kind: 'timingRole', tip: 'Bass lock to kick & drum groove' },
        { id: 'melodic', label: 'Strings / Keys / Guitar', kind: 'timingRole', tip: 'Optional subtle timing nudges on melodic parts' },
        { id: 'vocals', label: 'Vocals', kind: 'timingRole', tip: 'Vocal & backing stack timing alignment' },
      ],
    },
    {
      id: 'mix',
      label: 'Mix & Devices',
      groups: ['mix', 'devices', 'effects', 'stems'],
      tip: 'Full mix bounce, loudness, compressors, masking & EQ checks',
      subs: [
        { id: 'mix', label: 'Full Mix Bounce & Loudness', kind: 'group', tip: 'Bounced mix LUFS, true peak & translation (uncheck to skip slow bounce)' },
        { id: 'devices', label: 'Devices & Compressors', kind: 'group', tip: 'EQ, compression & plugin parameter checks' },
        { id: 'effects', label: 'Bypassed & FX Chains', kind: 'group', tip: 'Bypassed plugins & disabled FX chains' },
        { id: 'stems', label: 'Stem Masking & Balance', kind: 'group', tip: 'Cross-track frequency fights & phase checks' },
      ],
    },
    {
      id: 'hygiene',
      label: 'Session Hygiene',
      groups: ['names', 'intent', 'structure', 'mpe'],
      tip: 'Track names, order, routing, automation & MPE checks (instant)',
      subs: [
        { id: 'names', label: 'Track Names & Order', kind: 'group', tip: 'Generic names & console track ordering' },
        { id: 'intent', label: 'Routing & Intent', kind: 'group', tip: 'Sends, buses & session routing sanity' },
        { id: 'structure', label: 'Session Structure', kind: 'group', tip: 'Markers, tempo, loop & structure checks' },
        { id: 'mpe', label: 'MIDI & MPE', kind: 'group', tip: 'MIDI clip notes & MPE expression checks' },
      ],
    },
  ];
  function defaultScanOpts() {
    return {
      groups: {
        clips: true, recordings: true, noise: true, files: true,
        mix: false, devices: true, effects: true, stems: true,
        names: true, intent: true, structure: true, mpe: true,
      },
      pitchRoles: { vocals: true, strings: true, brass: false, guitar: false, bass: false, keys: false, all: false },
      pitchTracks: [],
      timingRoles: { drums: true, bass: true, melodic: true, vocals: true },
    };
  }
  function currentScanMode() {
    const cats = R.scanCats || (R.scanCats = loadScanCats());
    const opts = getScanOpts();
    if (cats.mix !== false && opts.groups.mix !== false) {
      const repairOff = cats.artifacts === false && cats.vocals === false && cats.timing === false && cats.hygiene === false;
      return repairOff ? 'quick_mix' : 'mastering';
    }
    return 'quick';
  }
  function scanModeRunLabel(mode) {
    if (mode === 'quick_mix') return 'Quick Mix & Master ';
    if (mode === 'mastering') return 'Full Mastering Scan (Full Bounce) ';
    return 'Initial / Quick Scan ';
  }
  function applyScanMode(mode) {
    const cats = R.scanCats || (R.scanCats = loadScanCats());
    const opts = getScanOpts();
    const def = defaultScanOpts();
    if (mode === 'quick_mix') {
      cats.artifacts = false;
      cats.vocals = false;
      cats.timing = false;
      cats.hygiene = false;
      cats.mix = true;
      Object.assign(opts.groups, def.groups, { mix: true, devices: true, effects: true, stems: true });
    } else {
      SCAN_CATS.forEach((c) => { cats[c.id] = true; });
      Object.assign(opts.groups, def.groups);
      Object.assign(opts.timingRoles, def.timingRoles);
      opts.groups.mix = (mode === 'mastering');
    }
    saveScanCats();
    saveScanOpts();
  }
  function loadScanCats() {
    try {
      const raw = JSON.parse(localStorage.getItem('hx.review.scanCats') || 'null');
      if (raw && typeof raw === 'object') return raw;
    } catch (_) {}
    const all = {};
    SCAN_CATS.forEach((c) => { all[c.id] = true; });
    return all;
  }
  function loadScanOpts() {
    const def = defaultScanOpts();
    try {
      const raw = JSON.parse(localStorage.getItem('hx.review.scanOpts') || 'null');
      if (raw && typeof raw === 'object') {
        if (raw.groups && typeof raw.groups === 'object') Object.assign(def.groups, raw.groups);
        if (raw.pitchRoles && typeof raw.pitchRoles === 'object') Object.assign(def.pitchRoles, raw.pitchRoles);
        if (Array.isArray(raw.pitchTracks)) def.pitchTracks = raw.pitchTracks.filter((x) => typeof x === 'string' && x.trim());
        if (raw.timingRoles && typeof raw.timingRoles === 'object') Object.assign(def.timingRoles, raw.timingRoles);
      }
    } catch (_) {}
    return def;
  }
  function getScanOpts() {
    return R.scanOpts || (R.scanOpts = loadScanOpts());
  }
  function saveScanOpts() {
    try { localStorage.setItem('hx.review.scanOpts', JSON.stringify(getScanOpts())); } catch (_) {}
  }
  function selectedScanGroups() {
    const cats = R.scanCats || (R.scanCats = loadScanCats());
    const opts = getScanOpts();
    const out = [];
    let totalPossible = 0;
    SCAN_CATS.forEach((c) => {
      totalPossible += c.groups.length;
      if (cats[c.id] === false) return;
      if (c.subs && c.subs.some((s) => s.kind === 'group')) {
        c.subs.forEach((s) => {
          if (s.kind === 'group' && opts.groups[s.id] !== false && !out.includes(s.id)) out.push(s.id);
        });
      } else {
        c.groups.forEach((g) => { if (!out.includes(g)) out.push(g); });
      }
    });
    if (!out.length || out.length === totalPossible) return null;
    return out;
  }
  function selectedScanOptions() {
    const cats = R.scanCats || (R.scanCats = loadScanCats());
    const opts = getScanOpts();
    const res = {};
    if (cats.vocals !== false) {
      const pr = Object.keys(opts.pitchRoles).filter((k) => opts.pitchRoles[k]);
      if (pr.length) res.pitch_roles = pr;
      const pt = (opts.pitchTracks || []).filter((x) => typeof x === 'string' && x.trim());
      if (pt.length) res.pitch_tracks = pt;
    }
    if (cats.timing !== false) {
      const tr = Object.keys(opts.timingRoles).filter((k) => opts.timingRoles[k]);
      if (tr.length && tr.length < 4) res.timing_roles = tr;
    }
    return Object.keys(res).length ? res : null;
  }
  function saveScanCats() {
    try { localStorage.setItem('hx.review.scanCats', JSON.stringify(R.scanCats || {})); } catch (_) {}
  }
  function sessionPitchTrackCandidates() {
    const trs = (S && S.session && Array.isArray(S.session.tracks)) ? S.session.tracks : [];
    return trs.filter((t) => t && t.name && !t.isMaster && !t.isReturn && !t.isGroup && t.kind !== 'group' && t.kind !== 'bus');
  }
  function renderScanCatPicker() {
    const cats = R.scanCats || (R.scanCats = loadScanCats());
    const opts = getScanOpts();
    const mode = currentScanMode();
    const openCat = R.openScanSub || null;

    const modeCards = h('div.rv-scan-modes', {
      role: 'radiogroup',
      'aria-label': 'Scan mode',
      style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(128px, 1fr))', gap: '8px', width: '100%', marginBottom: '8px' },
    },
      h('button', {
        type: 'button',
        class: 'btn' + (mode === 'quick_mix' ? ' on' : ''),
        role: 'radio',
        'aria-checked': String(mode === 'quick_mix'),
        style: {
          display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: '2px',
          padding: '8px 10px', textAlign: 'left', height: 'auto', lineHeight: '1.3',
          borderColor: mode === 'quick_mix' ? 'var(--acc)' : 'var(--line2)',
        },
        onclick: () => { applyScanMode('quick_mix'); draw(); },
      },
        h('span', { style: { fontWeight: '700', fontSize: '12px' } }, (mode === 'quick_mix' ? '✓ ' : '') + '🎚 Quick Mix & Master'),
        h('span', { style: { fontSize: '10.5px', opacity: '0.82', fontWeight: '400' } }, 'Skips slow repair work (pitch, timing, clicks, breaths). Jumps straight to mix balance, loudness, EQ & compression.')),
      h('button', {
        type: 'button',
        class: 'btn' + (mode === 'quick' ? ' on' : ''),
        role: 'radio',
        'aria-checked': String(mode === 'quick'),
        style: {
          display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: '2px',
          padding: '8px 10px', textAlign: 'left', height: 'auto', lineHeight: '1.3',
          borderColor: mode === 'quick' ? 'var(--acc)' : 'var(--line2)',
        },
        onclick: () => { applyScanMode('quick'); draw(); },
      },
        h('span', { style: { fontWeight: '700', fontSize: '12px' } }, (mode === 'quick' ? '✓ ' : '') + '⚡ Initial / Quick Scan'),
        h('span', { style: { fontSize: '10.5px', opacity: '0.82', fontWeight: '400' } }, 'No mix bounce · checks artifacts, vocals, timing, devices & hygiene while editing.')),
      h('button', {
        type: 'button',
        class: 'btn' + (mode === 'mastering' ? ' on' : ''),
        role: 'radio',
        'aria-checked': String(mode === 'mastering'),
        style: {
          display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: '2px',
          padding: '8px 10px', textAlign: 'left', height: 'auto', lineHeight: '1.3',
          borderColor: mode === 'mastering' ? 'var(--acc)' : 'var(--line2)',
        },
        onclick: () => { applyScanMode('mastering'); draw(); },
      },
        h('span', { style: { fontWeight: '700', fontSize: '12px' } }, (mode === 'mastering' ? '✓ ' : '') + '✦ Full Mastering Scan'),
        h('span', { style: { fontSize: '10.5px', opacity: '0.82', fontWeight: '400' } }, 'Full review + mix bounce · every repair check plus LUFS, true peak, release QC & translation.')));

    const pills = SCAN_CATS.map((c) => {
      const on = cats[c.id] !== false;
      const isOpen = openCat === c.id;
      let badge = '';
      if (on && c.id === 'vocals') {
        const prCount = opts.pitchRoles.all ? 'All' : String(Object.keys(opts.pitchRoles).filter((k) => k !== 'all' && opts.pitchRoles[k]).length + (opts.pitchTracks ? opts.pitchTracks.length : 0));
        badge = ' (' + prCount + ')';
      } else if (on && c.id === 'timing') {
        const trCount = Object.keys(opts.timingRoles).filter((k) => opts.timingRoles[k]).length;
        if (trCount < 4) badge = ' (' + trCount + '/4)';
      } else if (on && c.subs && c.subs.some((s) => s.kind === 'group')) {
        const activeSubs = c.subs.filter((s) => opts.groups[s.id] !== false).length;
        if (activeSubs < c.subs.length) badge = ' (' + activeSubs + '/' + c.subs.length + ')';
      }
      return h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: '1px' } },
        h('button', {
          type: 'button',
          class: 'btn' + (on ? ' on' : ''),
          style: { padding: '4px 8px', fontSize: '11px', borderRadius: '999px 0 0 999px' },
          title: c.tip,
          'aria-pressed': String(on),
          onclick: () => {
            cats[c.id] = !on;
            if (!SCAN_CATS.some((x) => cats[x.id] !== false)) cats[c.id] = true;
            saveScanCats();
            draw();
          },
        }, (on ? '✓ ' : '') + c.label + badge),
        h('button', {
          type: 'button',
          class: 'btn' + (isOpen ? ' on' : ''),
          style: { padding: '4px 6px', fontSize: '10px', borderRadius: '0 999px 999px 0', borderLeft: '0', opacity: '0.9' },
          title: 'Sub-options for ' + c.label,
          'aria-label': 'Sub-options for ' + c.label,
          'aria-expanded': String(isOpen),
          onclick: () => {
            R.openScanSub = isOpen ? null : c.id;
            draw();
          },
        }, isOpen ? '▴' : '▾'));
    });

    let subDrawer = null;
    if (openCat) {
      const cat = SCAN_CATS.find((c) => c.id === openCat);
      if (cat && cat.subs) {
        const subChips = cat.subs.map((sub) => {
          let active = true;
          if (sub.kind === 'group') active = opts.groups[sub.id] !== false;
          else if (sub.kind === 'pitchRole') active = !!opts.pitchRoles[sub.id];
          else if (sub.kind === 'timingRole') active = !!opts.timingRoles[sub.id];
          return h('button', {
            type: 'button',
            class: 'btn' + (active ? ' on' : ''),
            style: { padding: '3px 8px', fontSize: '10.5px', borderRadius: '6px' },
            title: sub.tip,
            'aria-pressed': String(active),
            onclick: () => {
              if (sub.kind === 'group') {
                opts.groups[sub.id] = !active;
                if (!cat.subs.some((s) => opts.groups[s.id] !== false)) opts.groups[sub.id] = true;
              } else if (sub.kind === 'pitchRole') {
                if (sub.id === 'all') {
                  opts.pitchRoles.all = !active;
                  if (opts.pitchRoles.all) {
                    Object.keys(opts.pitchRoles).forEach((k) => { if (k !== 'all') opts.pitchRoles[k] = false; });
                  }
                } else {
                  opts.pitchRoles.all = false;
                  opts.pitchRoles[sub.id] = !active;
                }
              } else if (sub.kind === 'timingRole') {
                opts.timingRoles[sub.id] = !active;
                if (!cat.subs.some((s) => opts.timingRoles[s.id])) opts.timingRoles[sub.id] = true;
              }
              cats[cat.id] = true;
              saveScanCats();
              saveScanOpts();
              draw();
            },
          }, (active ? '✓ ' : '') + sub.label);
        });
        const drawerItems = [
          h('div', { style: { fontSize: '10.5px', fontWeight: '600', color: 'var(--tx2)', marginBottom: '4px' } },
            cat.id === 'vocals' ? 'Pitch & Tuning · Instrument Families to Check:' : cat.label + ' · Sub-options:'),
          h('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '5px' } }, ...subChips),
        ];
        if (cat.hasTrackPicker) {
          const candidates = sessionPitchTrackCandidates();
          if (candidates.length) {
            const trackChips = candidates.map((t) => {
              const picked = opts.pitchTracks.includes(t.name);
              return h('button', {
                type: 'button',
                class: 'btn' + (picked ? ' on' : ''),
                style: { padding: '2px 7px', fontSize: '10px', borderRadius: '5px' },
                title: 'Explicitly include "' + t.name + '" in pitch correction check',
                'aria-pressed': String(picked),
                onclick: () => {
                  const idx = opts.pitchTracks.indexOf(t.name);
                  if (idx >= 0) opts.pitchTracks.splice(idx, 1);
                  else opts.pitchTracks.push(t.name);
                  cats[cat.id] = true;
                  saveScanCats();
                  saveScanOpts();
                  draw();
                },
              }, (picked ? '✓ ' : '+ ') + t.name);
            });
            drawerItems.push(
              h('div', { style: { fontSize: '10px', color: 'var(--tx3)', marginTop: '7px', marginBottom: '4px' } },
                'Or pick specific tracks in this session (e.g. individual violins):'),
              h('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '4px', maxHeight: '78px', overflowY: 'auto' } }, ...trackChips)
            );
          }
        }
        subDrawer = h('div.rv-scan-subdrawer', {
          style: {
            width: '100%',
            marginTop: '6px',
            padding: '8px 10px',
            borderRadius: '8px',
            background: 'var(--bg0)',
            border: '1px solid var(--line)',
            textAlign: 'left',
          },
        }, ...drawerItems);
      }
    }

    const autoRow = h('label.rv-auto-row', {
      'data-info': 'When on, HypnoDAW automatically approves and applies all checked fix categories right after the scan finishes (unchecked categories stay open for manual review)',
    },
      h('input#rvAutoApplyScanChk', {
        type: 'checkbox',
        checked: !!R.autoApply,
        onchange: (e) => setAutoApply(!!(e && e.target && e.target.checked)),
      }),
      h('span', null, 'Auto-apply selected fix categories after scan'));

    return h('div.rv-scan-cats', {
      style: { display: 'flex', flexWrap: 'wrap', gap: '6px', alignItems: 'center', margin: '6px 0 8px', width: '100%' },
    }, modeCards, ...pills, subDrawer, autoRow);
  }

  /* ── scan ── */
  function scan(skipAsk, mode) {
    HX.setView('review');
    if (R.busy) return HX.toast('Wait for the ' + R.busy + ' to finish');
    if (mode === 'quick' || mode === 'quick_mix' || mode === 'mastering') applyScanMode(mode);
    if (!skipAsk) { R.confirm = 'scan'; return draw(); }
    const IKP = HX.reviewIntake ? HX.reviewIntake.payload(currentScanMode) : null;   /* the intake's answers (null: no intake) */
    if (IKP && IKP.mode) applyScanMode(IKP.mode);
    if (IKP && IKP.askFirst) setAutoApply(false);       /* "work with me": nothing is applied until it is approved */
    R.confirm = null; R.err = ''; R.busy = 'scan'; R.job = null; R.log = []; draw();   /* busy at once: a double click starts one scan */
    const only = selectedScanGroups();
    const options = selectedScanOptions();
    const payload = { save: true, scan_mode: currentScanMode() };
    if (only && only.length) payload.only = only;
    if (options) payload.options = options;
    if (IKP) { payload.intake = IKP.intake; if (IKP.mode) payload.scan_mode = IKP.mode; }
    Promise.resolve(HX.endAuditions && HX.endAuditions('scanning')).catch(() => {}).then(() => api.post('/api/dawreview/scan', payload)).then((r) => {   /* ended Hear it first: never saved, never bounced; only reached after "Save and scan" */
      R.busy = 'scan'; R.job = null; draw();
      HX.log('mcp', 'HypnoMix review · scan ' + r.session.split(/[\\/]/).pop() + (only ? ' --only ' + only.join(' ') : ' --mix'));
      follow(r.job, finishScan(r.dir));
    }).catch((e) => { R.busy = ''; R.err = e.status === 409 && e.body && e.body.error === 'unsaved' ? 'The session has changes that are not saved. Press Scan again and choose Save and scan.' : e.message; draw(); });
  }

  /* ── select: the playhead goes to the finding, its track is selected ── */
  function select(i) {
    const L = list(); if (!L.length) return;
    stopAB(); unflip();
    R.abNote = null; if (R.blind) R.blind.on = null;   /* A is back in the engine: neither X nor Y is lit any more */
    R.cur = HX.clamp(i, 0, L.length - 1); R.note = false;
    const f = L[R.cur], t = trackOf(f);
    if (t) HX.select(t.id);
    if (f.at_s != null) { const b = HX.secToBeats(f.at_s); HX.locate(b); HX.scrollToBeat && HX.scrollToBeat(b); }
    draw();
    const row = root && root.querySelector('.rv-row.on');
    if (row && row.scrollIntoView) row.scrollIntoView({ block: 'nearest' });
    else {
      const grp = root && root.querySelector('.rv-group.has-cur');
      if (grp && grp.scrollIntoView) grp.scrollIntoView({ block: 'nearest' });
    }
  }

  /* ── decisions: approve / skip / change, saved at once (clicking the same one again clears it) ── */
  async function decide(decision, note, explicitAmount) {
    const f = list()[R.cur]; if (!f || R.busy || R.deciding) return;   /* one decision at a time: fast keys never act twice on one finding */
    if (decision === 'approve' && isTuneAlignItem(f)) return HX.toast('Pitch & timing fixes open per track in Tune & Align — excluded from Apply All.', 3400);
    if (decision === 'approve' && (f.handling === 'blocked' || f.handling === 'question' || f.handling === 'info')) return HX.toast(f.handling_text, 3200);
    const same = decOf(f) === decision && note === undefined;
    R.deciding = true;
    try {
      const payload = { dir: R.data.dir, id: f.id, decision: same ? 'clear' : decision, note: note || '' };
      if (!same && isScalableItem(f)) payload.amount = explicitAmount != null ? clampAmt(explicitAmount) : amountOf(f);
      const e = await api.post('/api/dawreview/decide', payload);
      if (same) delete R.data.decisions[f.id]; else R.data.decisions[f.id] = e;
    } catch (e) { return HX.toast(e.message, 3200); } finally { R.deciding = false; }
    markers();
    if (!same) HX.emit('review', { what: 'decided', status: decision });
    const next = list().findIndex((g, k) => k > R.cur && statusOf(g) === 'open');
    if (!same && next >= 0) select(next); else draw();
  }
  let globalAmtTimer = null;
  function setItemAmount(f, amt, redraw) {
    amt = clampAmt(amt);
    R.amounts[f.id] = amt;
    R.itemOverrides[f.id] = true;
    const curDec = R.data && R.data.decisions && R.data.decisions[f.id];
    if (curDec && typeof curDec === 'object' && curDec.decision === 'approve') curDec.amount = amt;
    if (decOf(f) === 'approve' && R.data && R.data.dir) {
      if (itemAmtTimers[f.id]) clearTimeout(itemAmtTimers[f.id]);
      itemAmtTimers[f.id] = setTimeout(() => {
        delete itemAmtTimers[f.id];
        const e = R.data && R.data.decisions && R.data.decisions[f.id];
        api.post('/api/dawreview/decide', {
          dir: R.data.dir, id: f.id, decision: 'approve',
          note: (e && typeof e === 'object' && e.note) || '', amount: amt,
        }).then((res) => { if (res && R.data && R.data.decisions) R.data.decisions[f.id] = res; }).catch(() => {});
      }, 180);
    }
    if (redraw) draw();
  }
  function setGroupAmount(g, amt, redraw) {
    amt = clampAmt(amt);
    R.groupAmounts[g.key] = amt;
    const approvedIds = [];
    g.items.forEach(({ f }) => {
      if (!isScalableItem(f)) return;
      delete R.itemOverrides[f.id];
      R.amounts[f.id] = amt;
      const curDec = R.data && R.data.decisions && R.data.decisions[f.id];
      if (curDec && typeof curDec === 'object' && curDec.decision === 'approve') curDec.amount = amt;
      if (decOf(f) === 'approve' && !R.applied[f.id]) approvedIds.push(f.id);
    });
    if (approvedIds.length && R.data && R.data.dir) {
      if (grpAmtTimers[g.key]) clearTimeout(grpAmtTimers[g.key]);
      grpAmtTimers[g.key] = setTimeout(() => {
        delete grpAmtTimers[g.key];
        decideBatch(approvedIds, 'approve', amt, false);
      }, 180);
    }
    if (redraw) draw();
  }
  function syncGlobalStrengthDOM(amt) {
    if (!root || !root.querySelector) return;
    const gVal = root.querySelector('#rvGlobalStrengthVal');
    if (gVal) gVal.textContent = amt + '%';
    const gSlider = root.querySelector('#rvGlobalStrengthSlider');
    if (gSlider && String(gSlider.value) !== String(amt)) gSlider.value = String(amt);
    if (root.querySelectorAll) {
      root.querySelectorAll('.rv-global-str button').forEach((b) => {
        if (b && b.classList) b.classList.toggle('on', b._strVal === amt);
      });
      root.querySelectorAll('.rv-group-ctls .rv-str-slider').forEach((s) => { s.value = String(amt); });
      root.querySelectorAll('.rv-group-ctls .rv-str-val').forEach((v) => { v.textContent = amt + '%'; });
      root.querySelectorAll('.rv-group-ctls .rv-str-seg button').forEach((b) => {
        if (b && b.classList) b.classList.toggle('on', b._strVal === amt);
      });
      const detS = root.querySelector('.rv-fx-strength .rv-str-slider');
      const detV = root.querySelector('.rv-fx-strength .rv-str-val');
      const curF = list()[R.cur];
      if (detS && curF && isScalableItem(curF)) {
        detS.value = String(amt);
        if (detV) {
          const delta = scaledDeltaText(curF, amt);
          detV.textContent = delta ? (amt + '% (' + delta + ')') : (amt + '% of full fix');
        }
        root.querySelectorAll('.rv-fx-strength .rv-str-seg button').forEach((b) => {
          if (b && b.classList) b.classList.toggle('on', b._strVal === amt);
        });
      }
    }
  }
  function setGlobalAmount(amt, commit) {
    amt = clampAmt(amt);
    R.globalAmount = amt;
    R.groupAmounts = {};
    R.itemOverrides = {};
    Object.keys(itemAmtTimers).forEach((k) => { clearTimeout(itemAmtTimers[k]); delete itemAmtTimers[k]; });
    Object.keys(grpAmtTimers).forEach((k) => { clearTimeout(grpAmtTimers[k]); delete grpAmtTimers[k]; });
    const approvedIds = [];
    list().forEach((f) => {
      if (!isScalableItem(f) || R.applied[f.id]) return;
      const gk = groupKeyOf(f);
      R.groupAmounts[gk] = amt;
      R.amounts[f.id] = amt;
      const curDec = R.data && R.data.decisions && R.data.decisions[f.id];
      if (curDec && typeof curDec === 'object' && curDec.decision === 'approve') curDec.amount = amt;
      if (decOf(f) === 'approve') approvedIds.push(f.id);
    });
    if (commit === false) {
      syncGlobalStrengthDOM(amt);
      return;
    }
    if (approvedIds.length && R.data && R.data.dir) {
      if (globalAmtTimer) clearTimeout(globalAmtTimer);
      globalAmtTimer = setTimeout(() => {
        globalAmtTimer = null;
        decideBatch(approvedIds, 'approve', amt, false);
      }, 150);
    }
    draw();
  }
  async function decideBatch(ids, decision, amount, andApply) {
    if (!ids || !ids.length || R.busy || R.deciding) return;
    const perItem = amount === 'perItem';
    const byId = perItem ? new Map(list().map((f) => [f.id, f])) : null;
    R.deciding = true;
    try {
      let res;
      try {
        let body;
        if (perItem && decision !== 'clear') {
          body = {
            dir: R.data.dir,
            items: ids.map((id) => {
              const f = byId.get(id);
              const it = { id, decision };
              if (f && isScalableItem(f)) it.amount = clampAmt(amountOf(f));
              return it;
            }),
          };
        } else {
          body = { dir: R.data.dir, ids, decision };
          if (amount != null && !perItem && decision !== 'clear') body.amount = clampAmt(amount);
        }
        res = await api.post('/api/dawreview/decide_batch', body);
      } catch (err) {
        if (!err || err.status !== 404) throw err;
        const entries = {};
        for (const id of ids) {
          const f = byId ? byId.get(id) : null;
          const b = { dir: R.data.dir, id, decision, note: '' };
          if (perItem && decision !== 'clear' && f && isScalableItem(f)) b.amount = clampAmt(amountOf(f));
          else if (amount != null && !perItem && decision !== 'clear') b.amount = clampAmt(amount);
          const e = await api.post('/api/dawreview/decide', b);
          if (decision !== 'clear') entries[id] = e;
        }
        res = { entries };
      }
      if (!R.data.decisions) R.data.decisions = {};
      if (decision === 'clear') {
        ids.forEach((id) => delete R.data.decisions[id]);
      } else if (res && res.entries) {
        Object.keys(res.entries).forEach((id) => { R.data.decisions[id] = res.entries[id]; });
      } else if (res && res.decisions) {
        R.data.decisions = res.decisions;
      } else {
        ids.forEach((id) => {
          const f = byId ? byId.get(id) : null;
          const effAmt = perItem ? (f && isScalableItem(f) ? clampAmt(amountOf(f)) : undefined) : (amount != null ? clampAmt(amount) : undefined);
          R.data.decisions[id] = { decision, amount: effAmt };
        });
      }
      if (amount != null && !perItem && decision !== 'clear') {
        ids.forEach((id) => { R.amounts[id] = clampAmt(amount); });
      }
    } catch (e) {
      HX.toast && HX.toast(e.message, 3200);
      return;
    } finally {
      R.deciding = false;
    }
    markers();
    if (decision !== 'clear') HX.emit('review', { what: 'decided', status: decision });
    if (andApply && approvedN() > 0) R.confirm = 'apply';
    draw();
  }

  /* ── live in-place apply & undo (zero engine restart) ── */
  const canApplyLive = (f) => !isTuneAlignItem(f) && f.handling === 'written' && f.tool !== 'tune' && !R.applied[f.id];
  const isLiveDirty = (f) => { const ls = liveStrengthOf(f); return ls != null && Math.round(amountOf(f)) !== ls; };
  function refreshEngineAfterLive(trackNames) {
    if (HX.liveEngine && HX.liveEngine.refresh) HX.liveEngine.refresh().catch(() => {});
    if (HX.refreshRegions) {
      const tids = (trackNames || []).map((nm) => {
        const t = HX.trackByName && HX.trackByName(nm);
        return t ? t.id : null;
      }).filter(Boolean);
      if (tids.length) HX.refreshRegions(tids).catch(() => {});
      else HX.refreshRegions().catch(() => {});
    }
  }
  async function applyLive(ids, explicitStrength) {
    if (R.busy || !R.data) return;
    R.confirm = null; R.err = ''; R.busy = 'liveapply'; draw();
    try {
      const payload = { dir: R.data.dir };
      if (ids && ids.length) payload.ids = ids;
      if (explicitStrength != null) payload.strength = clampAmt(explicitStrength);
      const r = await api.post('/api/dawreview/apply_live', payload);
      R.liveApplied = (r && r.live_applied) || R.liveApplied || {};
      if (r && r.decisions && R.data) R.data.decisions = r.decisions;
      const appN = (r && r.applied && r.applied.length) || 0;
      const skipN = (r && r.skipped && r.skipped.length) || 0;
      const errN = (r && r.errors && r.errors.length) || 0;
      if (errN) R.err = r.errors.map((e) => e.id + ': ' + e.reason).join(' · ');
      if (appN) {
        R.liveSnapSaved = false;
        const tracks = [...new Set((r.applied || []).map((x) => x.track).filter(Boolean))];
        refreshEngineAfterLive(tracks);
        HX.toast('Applied ' + appN + ' fix' + (appN === 1 ? '' : 'es') + ' live' + (skipN ? ' (' + skipN + ' skipped)' : ''), 3200);
        HX.emit('review', { what: 'applied', live: true });
      } else if (skipN && !errN) {
        HX.toast(r.skipped[0].reason || 'No live-compatible fixes selected', 3200);
      }
      markers();
    } catch (e) {
      R.err = e.message;
    } finally {
      R.busy = '';
      draw();
    }
  }
  async function undoLive(ids, all) {
    if (R.busy || !R.data) return;
    R.confirm = null; R.err = ''; R.busy = 'liveundo'; draw();
    try {
      const payload = { dir: R.data.dir };
      if (all) payload.all = true;
      else if (ids && ids.length) payload.ids = ids;
      const r = await api.post('/api/dawreview/undo_live', payload);
      R.liveApplied = (r && r.live_applied) || {};
      const unN = (r && r.undone && r.undone.length) || 0;
      if (r && r.errors && r.errors.length) R.err = r.errors.map((e) => e.id + ': ' + e.reason).join(' · ');
      if (unN) {
        R.liveSnapSaved = false;
        refreshEngineAfterLive([]);
        HX.toast('Undid ' + unN + ' live fix' + (unN === 1 ? '' : 'es'), 2800);
        HX.emit('review', { what: 'undone', live: true });
      }
      markers();
    } catch (e) {
      R.err = e.message;
    } finally {
      R.busy = '';
      draw();
    }
  }

  /* ── apply: one new snapshot beside the original, then (after a click) open it in the engine ── */
  /* what Apply acts on: approved fixes it can write (region and mixer edits) or make (repaired recordings) */
  const appliable = (f) => !isTuneAlignItem(f) && decOf(f) === 'approve' && !R.applied[f.id] && !isLiveApplied(f) && (f.handling === 'written' || f.handling === 'file');
  function approvedN() { return list().filter(appliable).length; }
  function parseFailedItems(lines) {
    const items = [], failedIds = new Set();
    let inFail = false;
    (lines || []).forEach((raw) => {
      const s = String(raw || '').trim();
      if (/^FAILED \(not done\):?$/i.test(s)) { inFail = true; return; }
      if (inFail) {
        if (s.startsWith('- ')) {
          const item = s.slice(2).trim();
          if (item) {
            items.push(item);
            const m = item.match(/^([\w.:-]+):\s/);
            if (m) failedIds.add(m[1]);
          }
        } else if (s) {
          inFail = false;
        }
      }
    });
    return { items, failedIds };
  }
  async function apply(opts) {
    if (R.busy || !R.data) return;                    /* a second click (or Enter) while the first is still being sent */
    const staleOk = !opts || opts.stale_ok !== false;
    R.confirm = null; R.err = '';
    const dir = R.data.dir;
    const ids = list().filter(appliable).map((f) => f.id);
    R.busy = 'apply'; R.job = null; R.pctMax = 0; R.scanT0 = Date.now(); draw();   /* busy at once; the bar starts empty, not at the last job's 100% */
    try {
      const r = await api.post('/api/dawreview/apply', { dir, stale_ok: staleOk });
      HX.log('mcp', 'hypnomix fix --approved --out "' + r.out.split(/[\\/]/).pop() + '"');
      follow(r.job, async (ok) => {
        if (!R.data || R.data.dir !== dir) return draw();   /* another session was opened while it ran: its findings are not these */
        const wroteSnap = R.log.some((l) => /^check\s+structure OK/.test(l));
        const wroteFilesOnly = !wroteSnap && R.log.some((l) => /only the repaired copies above were written|^history:\s+v\d+/.test(l));
        const { items: failedItems, failedIds } = parseFailedItems(R.log);
        if (!wroteSnap && !wroteFilesOnly) {
          const reason = failedItems.join(' · ') || (R.job && R.job.reason) || R.log.filter((l) => l.trim()).slice(-3).join(' · ') || 'see the log';
          R.err = (ok ? 'Nothing was written: ' : 'Apply failed: ') + reason;
          return draw();
        }
        ids.forEach((id) => { if (!failedIds.has(id)) R.applied[id] = true; });
        R.liveSnapSaved = true;
        const snapName = r.out.split(/[\\/]/).pop().replace(/\.ardour$/, '');
        if (wroteSnap) {
          R.lastOut = r.out; R.confirm = 'open';
          if (HX.refreshSnapshots) HX.refreshSnapshots().catch(() => {});   // the new snapshot file is in the folder: the Snapshots list says so
          HX.toast('Saved snapshot ' + snapName + (failedItems.length ? ' (' + failedItems.length + ' skipped)' : ''), 4000);
        } else {
          const okCount = ids.filter((id) => !failedIds.has(id)).length;
          HX.toast('Applied ' + (okCount || 'approved') + ' audio repair' + (okCount === 1 ? '' : 's') + (failedItems.length ? ' (' + failedItems.length + ' skipped)' : ''), 4000);
        }
        if (failedItems.length) {
          R.err = 'Snapshot saved, but ' + failedItems.length + ' fix' + (failedItems.length === 1 ? '' : 'es') + ' could not be applied: ' + failedItems.join(' · ');
        }
        HX.emit('review', { what: 'applied' });
        await loadFindings(dir).catch(() => {});
        draw();
      });
    } catch (e) { R.busy = ''; R.err = e.message; draw(); }
  }
  /* Why Apply All is greyed out: '' when it has work, else one plain sentence naming what the findings are instead
     (hand fixes / info, unticked categories, protected manual edits, rejected, already applied) */
  function applyAllWhy(L) {
    if (!L || !L.length) return '';
    const fixable = (f) => !isTuneAlignItem(f) && (f.handling === 'written' || f.handling === 'file');
    const done = (f) => !!(R.applied[f.id] || isLiveApplied(f));
    let manual = 0, tuneAlign = 0, excluded = 0, prot = 0, rejected = 0, applied = 0, noted = 0, open = 0;
    L.forEach((f) => {
      if (done(f)) applied++;
      else if (isTuneAlignItem(f)) tuneAlign++;
      else if (!fixable(f)) manual++;
      else if (!isGroupIncluded(groupKeyOf(f))) excluded++;
      else if (_rpIsProtected(f)) prot++;
      else if (decOf(f) === 'skip') rejected++;
      else if (decOf(f) === 'change') noted++;
      else if (decOf(f) !== 'approve') open++;
    });
    const n = (k, one, many) => k + ' ' + (k === 1 ? one : many);
    const parts = [];
    if (tuneAlign) parts.push(n(tuneAlign, 'pitch/timing item is', 'pitch/timing items are') + ' handled per track in Tune & Align');
    if (manual) parts.push(n(manual, 'finding is', 'findings are') + ' a hand fix or info only');
    if (excluded) parts.push(n(excluded, 'fix is', 'fixes are') + ' in categories you unticked');
    if (prot) parts.push(n(prot, 'fix would', 'fixes would') + ' undo your own manual edits, so it is protected');
    if (rejected) parts.push(n(rejected, 'fix was', 'fixes were') + ' rejected');
    if (noted) parts.push(n(noted, 'fix has', 'fixes have') + ' your change note instead of an approval');
    if (open) parts.push(n(open, 'fix is', 'fixes are') + ' not approved yet (press Approve to include ' + (open === 1 ? 'it' : 'them') + ')');
    if (applied) parts.push(n(applied, 'fix is', 'fixes are') + ' already applied');
    return 'Nothing for Apply All to do automatically' + (parts.length ? ': ' + parts.join(' · ') : '') + '.';
  }
  async function applyAll() {
    if (R.busy || R.deciding || !R.data) return;      /* a decision is still being saved: approving on top of it would be dropped */
    R.confirm = null; R.err = '';
    const L = list();
    const inScope = (f) => isGroupIncluded(groupKeyOf(f)) && !_rpIsProtected(f);
    let curLiveReady = L.filter((f) => inScope(f) && decOf(f) === 'approve' && canApplyLive(f) && (!isLiveApplied(f) || isLiveDirty(f)));
    let curOffline = L.filter((f) => inScope(f) && appliable(f) && !canApplyLive(f));
    /* open = no decision yet. A fix you rejected, or sent back with a note, stays as you left it */
    const curOpenFixable = L.filter((f) => !isTuneAlignItem(f) && inScope(f) && !R.applied[f.id] && !isLiveApplied(f) && (f.handling === 'written' || f.handling === 'file') && !decOf(f));
    let justApproved = null;
    if (!curLiveReady.length && !curOffline.length && !Object.keys(R.liveApplied || {}).length && curOpenFixable.length) {
      justApproved = new Set(curOpenFixable.map((f) => f.id));
      await decideBatch(curOpenFixable.map((f) => f.id), 'approve', 'perItem', false);
      if (!R.data) return;
      curLiveReady = list().filter((f) => inScope(f) && decOf(f) === 'approve' && canApplyLive(f) && (!isLiveApplied(f) || isLiveDirty(f)));
      curOffline = list().filter((f) => inScope(f) && appliable(f) && !canApplyLive(f));
    }
    const recsN = HX.reviewRecs ? HX.reviewRecs.pending(R.data) : 0;
    const dirtyApprovedIds = curLiveReady.filter((f) => R.amounts[f.id] != null && !(justApproved && justApproved.has(f.id))).map((f) => f.id);   /* the ones approved a moment ago were sent with their amounts already */
    if (dirtyApprovedIds.length) {
      await decideBatch(dirtyApprovedIds, 'approve', 'perItem', false);
    }
    if (!R.data || R.busy) return;
    R.busy = 'liveapply'; draw();
    let appliedLiveN = 0;
    let iterativeSummary = '';
    try {
      if (curLiveReady.length) {
        let r = null;
        if (curLiveReady.length >= 2) {
          try {
            const rounds = (HX.reviewIntake && HX.reviewIntake.criticRounds) ? HX.reviewIntake.criticRounds() : 3;
            HX.toast(rounds === 1 ? 'Applying the fixes, then measuring the mix once…' : 'Applying the fixes and measuring the mix after each step, up to ' + rounds + ' times…', 4000);
            r = await api.post('/api/dawreview/apply_all_iterative', {
              dir: R.data.dir,
              ids: curLiveReady.map((f) => f.id),
              max_rounds: rounds,
              preserve_vibe: true,
            });
            if (r && r.ok) {
              R.lastIterative = r;
              if (r.summary) iterativeSummary = r.summary;
              appliedLiveN = (r.applied && r.applied.length) || (r.applied_ids && r.applied_ids.length) || 0;
            } else if (r && r.ok === false) {
              const failed = new Error(r.error || 'Could not apply the fixes step by step');
              /* the rounds ran and said no (unmeasured or put back): never re-apply the fixes through the single pass */
              failed.noFallback = !r.unsupported;
              throw failed;
            }
          } catch (iterErr) {
            const st = iterErr && iterErr.status;
            const isUnsupported = !(iterErr && iterErr.noFallback) && (st === 404 || st === 405 || st === 501 || !!(iterErr && iterErr.unsupported));
            if (!isUnsupported) throw iterErr;
            r = null;
          }
        }
        if (!r) {
          r = await api.post('/api/dawreview/apply_live', { dir: R.data.dir, ids: curLiveReady.map((f) => f.id) });
          appliedLiveN = (r && r.applied && r.applied.length) || 0;
        }
        R.liveApplied = (r && r.live_applied) || R.liveApplied || {};
        if (r && r.decisions && R.data) R.data.decisions = r.decisions;
        if (r && r.errors && r.errors.length) R.err = r.errors.map((e) => e.id + ': ' + e.reason).join(' · ');
        if (appliedLiveN) {
          const tracks = [...new Set(((r && r.applied) || []).map((x) => x.track).filter(Boolean))];
          refreshEngineAfterLive(tracks);
        }
        markers();
      }
      let recsAdded = 0;                 /* the ticked Recommended plug-ins go in with the fixes (own snapshot + Undo in the card) */
      if (recsN && HX.reviewRecs) {
        try {
          const rr = await HX.reviewRecs.applyQuiet(R.data);
          recsAdded = (rr.added || []).length;
          if ((rr.skipped || []).length) R.err = (R.err ? R.err + ' · ' : '') + rr.skipped.length + ' plug-in' + (rr.skipped.length === 1 ? '' : 's') + ' left out: ' + (rr.skipped[0].reason || '');
        } catch (e) { R.err = 'Could not add the recommended plug-ins: ' + e.message; }
      }
      const remOffline = list().filter((f) => inScope(f) && appliable(f));
      const protectedApprovedOffline = list().filter((f) => _rpIsProtected(f) && appliable(f));
      if (protectedApprovedOffline.length) {
        await decideBatch(protectedApprovedOffline.map((f) => f.id), 'clear', undefined, false);
      }
      if (remOffline.length) {
        if (HX.api && HX.api.inApp) await api.post('/api/daw/save', {}).catch(() => {});
        else if (HX.mcp && HX.mcp.save) await HX.mcp.save().catch(() => {});
        if (HX.markSaved) HX.markSaved();
        R.liveSnapSaved = true;
        R.busy = '';
        await apply({ stale_ok: true });
        return;
      }
      if (HX.api && HX.api.inApp) await api.post('/api/daw/save', {}).catch(() => {});
      if (HX.mcp && HX.mcp.connected && HX.mcp.quickSnapshot) {
        await HX.mcp.quickSnapshot(false);
      } else {
        await api.post('/api/daw/save', {});
      }
      if (HX.markSaved) HX.markSaved();
      R.liveSnapSaved = true;
      if (HX.refreshSnapshots) await HX.refreshSnapshots().catch(() => {});
      const totalDone = appliedLiveN || Object.keys(R.liveApplied || {}).length;
      const recsBit = recsAdded ? (' (+' + recsAdded + ' plug-in' + (recsAdded === 1 ? '' : 's') + ')') : '';
      HX.toast(iterativeSummary ? (iterativeSummary + recsBit) : ('Applied ' + totalDone + ' fix' + (totalDone === 1 ? '' : 'es') + (recsAdded ? ' and ' + recsAdded + ' plug-in' + (recsAdded === 1 ? '' : 's') : '') + ' & saved snapshot'), 4600);
      HX.emit('review', { what: 'applied', live: true });
    } catch (e) {
      R.err = e.message;
    } finally {
      if (R.busy === 'liveapply') R.busy = '';
      draw();
    }
  }
  async function openSnap() {
    const path = R.lastOut; R.confirm = null; R.busy = 'open'; draw();
    try {
      if (!(await HX.guardedPost('/api/daw/open', { path }, 'Opening the new snapshot closes this one.', { before: () => { HX.reopening = true; } }))) { R.busy = ''; HX.reopening = false; return draw(); }   // null: cancelled at Save / Don't save / Cancel
      await HX.connectEngine();
      R.opened = path.split(/[\\/]/).pop();
      HX.toast('Opened ' + R.opened.replace(/\.ardour$/, ''), 3000);
    } catch (e) { R.err = 'Could not open the snapshot: ' + e.message; }
    HX.reopening = false; R.busy = '';
    refresh(true);
  }

  /* ── A/B: where `hypnomix ab` can build a pair for a HypnoDAW session (repaired recordings, tuning) ── */
  const abRow = (f) => (R.data && R.data.ab && R.data.ab[f.id]) || null;
  function buildAB(id) {
    const f = id ? list().find((x) => x && x.id === id) : list()[R.cur];
    if (!f || !R.data) return HX.toast('Pick a finding first: there is nothing to build an A/B for yet', 2600);
    if (R.busy) return HX.toast('Wait for the current job to finish first', 2400);
    const dir = R.data.dir;
    stopAB(); R.abNote = null;
    R.busy = 'ab'; R.job = null; R.pctMax = 0; R.scanT0 = Date.now(); draw();   /* busy at once: a double click builds one pair, and the bar starts empty */
    api.post('/api/dawreview/ab', { dir, id: f.id }).then((r) => {
      follow(r.job, async (ok) => {
        if (!ok) R.err = 'The A/B pair could not be built: ' + R.log.slice(-2).join(' · ');
        if (!R.data || R.data.dir !== dir) return draw();   /* another session was opened while it was built */
        await loadFindings(dir).catch(() => {});
        draw();
      });
    }).catch((e) => { R.busy = ''; HX.toast(e.message, 3200); draw(); });
  }
  /* pause and let go of the clips (src cleared), so a long review never keeps every A/B pair decoded in memory */
  function releaseAudio(a) {
    if (!a) return;
    try { a.pause(); } catch (_) { /* already gone */ }
    try { a.removeAttribute('src'); a.load(); } catch (_) { /* not a media element in tests */ }
  }
  function stopAB() {
    if (R.abPlay) {
      const p = R.abPlay;
      R.abPlay = null;
      (p.off || []).forEach((un) => { try { un(); } catch (_) { /* a stand-in without removeEventListener */ } });   /* its late events mean nothing now */
      releaseAudio(p.a);
      releaseAudio(p.b);
      releaseAudio(p.c);
    }
  }
  /* A/B/C of one player, and the words under the buttons: what is happening to the side you asked for */
  const abEl = (p, s) => (s === 'C' && p.c ? p.c : (s === 'B' ? p.b : p.a));
  function abStatus(f) {
    const p = f && R.abPlay && R.abPlay.id === f.id ? R.abPlay : null;
    if (!p) return (f && R.abNote && R.abNote.id === f.id) ? { text: R.abNote.text, warn: true, rebuild: !!R.abNote.rebuild } : { text: '' };
    if (p.state === 'blocked') return { text: 'Playback was blocked: press ' + p.side + ' again to hear it', warn: true };
    if (p.state === 'interrupted') return { text: 'Playback was interrupted: press ' + p.side + ' to carry on', warn: true };
    if (p.state === 'paused' || abEl(p, p.side).paused) return { text: 'Paused on ' + p.side + ': press it again to carry on' };
    return { text: p.state === 'loading' ? 'Loading ' + p.side + '…' : 'Playing ' + p.side };
  }
  /* the buttons and the status line follow the player without drawing the whole view again (a long list stays still) */
  function syncAB() {
    const f = R.data && list()[R.cur];
    const box = f && root && typeof root.querySelector === 'function' ? root.querySelector('.rv-ab-player') : null;
    if (!box || typeof box.querySelector !== 'function' || box.getAttribute('data-ab') !== String(f.id)) return;
    const p = R.abPlay && R.abPlay.id === f.id ? R.abPlay : null;
    ['A', 'B', 'C'].forEach((s) => {
      const btn = box.querySelector('.seg button.' + s.toLowerCase());
      if (!btn) return;
      const on = !!(p && p.side === s && !abEl(p, s).paused);
      btn.classList.toggle('on', on); btn.setAttribute('aria-pressed', String(on));
    });
    const st = box.querySelector('.rv-ab-status'), now = abStatus(f);
    if (st) { st.textContent = now.text; st.classList.toggle('is-warn', !!now.warn); }
  }
  /* a clip that will not load or play (not built yet, deleted by a rescan) says so once, and offers to build it again.
     `p` is the player it happened to: a late error from a pair that was already let go never stops the one playing now */
  function abFailed(p, why) {
    if (!p || R.abPlay !== p) return;
    stopAB();
    R.abNote = { id: p.id, text: 'The preview could not play' + (why ? ': ' + why : ''), rebuild: true };
    HX.toast('The A/B preview could not play' + (why ? ': ' + why : '') + '. Try Build A/B again.', 3600);
    draw();
  }
  /* the system refused to start it (no recent click it accepts, or its audio was taken away): the pair is fine, so it is
     kept, and the same button starts it */
  function abBlocked(p, el) {
    if (!p || R.abPlay !== p || abEl(p, p.side) !== el) return;
    p.state = 'blocked';
    HX.toast('Playback was blocked: press ' + p.side + ' again to hear it', 3200);
    syncAB();
  }
  function playAB(f, side) {
    const row = f ? abRow(f) : null;
    if (!f || !R.data || !row || !row.a) { HX.toast('No A/B preview yet: build it first', 2600); return; }
    if (!row.b) { HX.toast('The A/B preview is only half built: build it again', 3000); return; }
    if (side === 'C' && !row.c) side = 'B';
    if (!R.abPlay || R.abPlay.id !== f.id) {
      stopAB();
      const src = (n) => '/audio?' + qs({ dir: R.data.dir, f: n });
      const audA = new Audio(src(row.a));
      const audB = new Audio(src(row.b));
      const audC = row.c ? new Audio(src(row.c)) : null;
      const np = { id: f.id, a: audA, b: audB, c: audC, side: 'A', state: 'loading', off: [] };
      R.abPlay = np;
      const mine = (a) => R.abPlay === np && abEl(np, np.side) === a;
      const onEnd = () => { if (R.abPlay === np) { stopAB(); draw(); } };
      const onErr = () => abFailed(np, 'the audio file is missing or unreadable');
      [audA, audB, audC].forEach((a) => {
        if (!a) return;
        /* the system can stop a clip by itself (another app takes the output, the window is put away, a call comes in):
           the button and the words follow what the clip is really doing */
        const onPlaying = () => { if (mine(a)) { np.state = 'playing'; syncAB(); } };
        const onWaiting = () => { if (mine(a) && !a.paused) { np.state = 'loading'; syncAB(); } };
        const onPause = () => { if (!mine(a) || !a.paused || a.ended) return; if (np.state !== 'paused' && np.state !== 'blocked') np.state = 'interrupted'; syncAB(); };
        a.addEventListener('ended', onEnd); a.addEventListener('error', onErr);
        a.addEventListener('playing', onPlaying); a.addEventListener('waiting', onWaiting); a.addEventListener('pause', onPause);
        np.off.push(() => { a.removeEventListener('ended', onEnd); a.removeEventListener('error', onErr); a.removeEventListener('playing', onPlaying); a.removeEventListener('waiting', onWaiting); a.removeEventListener('pause', onPause); });
      });
    }
    R.abNote = null;
    const p = R.abPlay;
    const from = abEl(p, p.side), to = abEl(p, side);
    if (from !== to) {
      /* the other side carries on from the same spot, playing or paused: the same words are compared, not the start again */
      const targetT = from.currentTime;
      if (typeof targetT === 'number' && isFinite(targetT)) {
        if (to.readyState >= 1) {
          try { to.currentTime = targetT; } catch (_) {}
        } else {
          to.addEventListener('loadedmetadata', () => { try { to.currentTime = targetT; } catch (_) {} }, { once: true });
        }
      }
      p.side = side;
      from.pause();
      startAB(p, to);
    } else if (to.paused) {
      p.side = side;
      startAB(p, to);
    } else { p.state = 'paused'; to.pause(); }
    p.side = side; draw();
    HX.emit('review', { what: 'ab', side });
  }

  function startAB(p, el) {
    p.state = el.readyState >= 3 ? 'playing' : 'loading';
    let pr;
    try { pr = el.play(); } catch (e) { return abFailed(p, e && e.message); }
    if (pr && typeof pr.catch === 'function') {
      pr.catch((e) => {
        if (e && e.name === 'AbortError') return;      // paused or switched before it started: not a failure
        if (e && e.name === 'NotAllowedError') return abBlocked(p, el);
        abFailed(p, e && e.message);
      });
    }
  }

  /* ── A/B of clip and mixer fixes on the engine (the A/B snapshot from `hypnomix abset`) ── */
  const abItem = (f) => (R.ab && R.ab.built && R.ab.items && R.ab.items[f.id]) || null;
  function buildABSession() {
    if (R.busy || !R.data) return;
    const dir = R.data.dir;
    R.err = ''; R.busy = 'abset'; R.job = null; R.pctMax = 0; R.scanT0 = Date.now(); draw();   /* busy at once: a double click builds one session */
    api.post('/api/dawreview/abset', { dir }).then((r) => {
      follow(r.job, async (ok) => {
        if (!ok) R.err = 'The A/B session could not be built: ' + R.log.filter((l) => l.trim()).slice(-2).join(' · ');
        if (!R.data || R.data.dir !== dir) return draw();   /* another session was opened while it was built */
        R.ab = await api.get('/api/dawreview/abstate?' + qs({ dir })).catch(() => null);
        draw();
      });
    }).catch((e) => { R.busy = ''; HX.toast(e.message, 3200); draw(); });
  }
  async function openABSession() {
    const path = R.ab && R.ab.session; R.confirm = null; if (!path) return;
    R.busy = 'open'; draw();
    try {
      await unflip();
      if (!(await HX.guardedPost('/api/daw/open', { path }, 'Opening the A/B session closes this one.', { before: () => { HX.reopening = true; } }))) { R.busy = ''; HX.reopening = false; return draw(); }   // null: cancelled at Save / Don't save / Cancel
      await HX.connectEngine();
      HX.toast('Opened the A/B session: every finding plays A (as it is) until you press B', 3200);
    } catch (e) { R.err = 'Could not open the A/B session: ' + e.message; }
    HX.reopening = false; R.busy = '';
    refresh(true);
  }
  /* one finding is flipped at a time; the master fader goes back to where it was when it is put back to A.
     Every switch runs after the one before (one chain), so two never overlap (fast keys, a click and a key, a Save);
     the master's level to come back to is read from the engine when a flip starts from A, never from the view's own
     copy, which a refresh can fill with the turned-down value. A switch that fails half-way puts A back.
     A goes back before a Save or a scan (HX.onEnd), when the view leaves Review, and when the page closes. */
  let chain = Promise.resolve();
  function queue(fn) { const p = chain.then(fn); chain = p.catch(() => {}); return p; }
  const flipCalls = (it, side) => { const v = side === 'B' ? it.b : it.a; return it.kind === 'playlist'
    ? [['ab_use_playlist', { track_id: it.trackId, playlist_id: side === 'B' ? it.b_playlist_id : it.a_playlist_id }]]
    : [['track_set_fader_db', { id: it.trackId, db: HX.clamp(v.fader_db, -193, 6) }], ['track_set_pan', { id: it.trackId, position: HX.clamp((1 - v.pan) / 2, 0, 1) }], ['track_set_mute', { id: it.trackId, value: !!v.mute }]]; };
  async function masterNow(master) {
    try { const ti = await HX.mcp.trackInfo(master.id); const db = ti && ti.fader && ti.fader.db; if (db != null && isFinite(db)) return Math.max(-193, db); } catch (e) {}
    return master.faderDb;
  }
  /* R.want: the side last asked for, so B pressed again before the first switch is done means A (the key toggles it) */
  function flip(f, side) { R.want = { id: f.id, side }; return queue(() => doFlip(f, side)); }
  function unflip() { R.want = null; return queue(doUnflip); }
  async function doFlip(f, side) {
    const it = abItem(f); if (!it || !it.kind || !(R.ab && R.ab.open)) return;
    const M = HX.mcp, master = S.session.master;
    if (R.flip && R.flip.id !== f.id) await doUnflip();
    if (!R.flip) R.flip = { id: f.id, side: 'A', base: master ? await masterNow(master) : 0 };
    const m = +it.match_db || 0;
    /* the louder side is turned down by the difference, so the change is heard, not the level */
    const trim = side === 'B' ? -Math.max(0, m) : Math.min(0, m);
    try {
      for (const [name, args] of flipCalls(it, side)) await M.call(name, args);
      if (master) { await M.setFaderDb(master.id, R.flip.base + trim); HX.liveEngine && HX.liveEngine.touch && HX.liveEngine.touch(master.id); }
      R.flip.side = side;
    } catch (e) {
      HX.toast('A/B: ' + e.message + ' · A is put back', 3600);
      R.want = null;
      await doUnflip();
    }
    draw();
  }
  async function doUnflip() {
    const fl = R.flip; if (!fl) return;
    R.flip = null;
    const f = list().find((x) => x.id === fl.id), it = f && abItem(f), M = HX.mcp, master = S.session.master;
    if (!it || !HX.mcp.connected) return;
    try {
      for (const [name, args] of flipCalls(it, 'A')) await M.call(name, args);
      if (master) { await M.setFaderDb(master.id, fl.base); master.faderDb = fl.base; HX.liveEngine && HX.liveEngine.touch && HX.liveEngine.touch(master.id); }
    } catch (e) { HX.toast('A/B: putting A back: ' + e.message, 3600); }
  }
  /* the page is closing: there is no time to wait, so the calls that put A back go out as they are (kept alive) */
  function unflipNow() {
    const fl = R.flip; if (!fl || !HX.mcp.connected) return;
    const f = list().find((x) => x.id === fl.id), it = f && abItem(f), master = S.session.master;
    if (!it || !HX.mcp.beacon) return;
    for (const [name, args] of flipCalls(it, 'A')) HX.mcp.beacon(name, args);
    if (master) HX.mcp.beacon('track_set_fader_db', { id: master.id, db: HX.clamp(fl.base, -193, 6) });
    R.flip = null; R.want = null;
  }
  /* always through the chain: a switch asked for a moment ago (not started yet) is put back too */
  HX.onEnd(() => unflip().then(() => draw()));
  window.addEventListener('pagehide', unflipNow);
  function blindStart(f) {
    const xIsB = Math.random() < 0.5;
    R.blind = { id: f.id, X: xIsB ? 'B' : 'A', Y: xIsB ? 'A' : 'B', on: null, picked: null };
    draw();
  }
  async function blindPick(f, which) {
    const b = R.blind; if (!b || b.id !== f.id) return;
    b.picked = which;
    try { await api.post('/api/dawreview/blind', { dir: R.data.dir, id: f.id, picked: which, was: b[which] }); }
    catch (e) { HX.toast('Not saved: ' + e.message, 3200); }
    draw();
  }
  function engineAB(f) {
    const box = h('div.rv-actions'), note = (t) => h('span.tool.mono', { style: { color: 'var(--tx3)', fontSize: 'var(--fs-xs)' } }, t);
    const ab = R.ab;
    if (!ab || !ab.built || !ab.exists) {
      add(box, h('button.btn.rv-ab-build', { disabled: !!R.busy, onclick: buildABSession, 'data-info': 'hypnomix abset: ONE new snapshot beside the original where every proposed fix can be switched A / B here, level-matched (the open session is not touched)' }, 'Build A/B session'),
        note('every clip and mixer fix as a switchable B, in a new snapshot'));
      return box;
    }
    const it = abItem(f);
    if (!it || !it.kind) { add(box, note(it && it.note ? it.note : 'not in the A/B session (built before this finding: build it again)')); return box; }
    if (!ab.open) {
      add(box, h('button.btn', { disabled: !!R.busy, onclick: () => { R.confirm = 'abopen'; draw(); }, 'data-info': 'The engine opens ' + ab.session.split(/[\\/]/).pop() + ' (it plays exactly like the original until you press B)' }, 'Open A/B session'),
        note((it.kind === 'playlist' ? 'a fixed copy of ' + it.track + '’s playlist' : it.track + '’s fader, pan, mute') + ', B ' + HX.fmtDb(abLevel(it).d, true) + ' dB' + (abLevel(it).capped ? ' (matched by ' + abLevel(it).m + ' dB at most)' : '')));
      return box;
    }
    const side = R.flip && R.flip.id === f.id ? R.flip.side : 'A', bl = R.blind && R.blind.id === f.id ? R.blind : null;
    if (bl) {
      const on = (w) => bl.on === w;
      add(box, h('div.seg', { 'data-info': 'Blind: X and Y are A and B in a random order. Listen, then choose.' },
        h('button.a' + (on('X') ? '.on' : ''), { onclick: () => { bl.on = 'X'; flip(f, bl.X); } }, 'X'),
        h('button.b' + (on('Y') ? '.on' : ''), { onclick: () => { bl.on = 'Y'; flip(f, bl.Y); } }, 'Y')));
      if (!bl.picked) add(box, h('button.btn', { onclick: () => blindPick(f, 'X') }, 'I prefer X'), h('button.btn', { onclick: () => blindPick(f, 'Y') }, 'I prefer Y'));
      else add(box, note('you chose ' + bl.picked + ': it was ' + (bl[bl.picked] === 'B' ? 'B (fixed)' : 'A (as it is)') + ' · saved in blind.json'),
        h('button.btn.ghost', { onclick: () => { R.blind = null; draw(); } }, 'Done'));
      return box;
    }
    add(box, h('div.seg', { 'data-info': 'A = as it is, B = with the fix; switched in the engine while it plays, level-matched on the master · B' },
      h('button.a' + (side === 'A' ? '.on' : ''), { onclick: () => flip(f, 'A') }, 'A  original'),
      h('button.b' + (side === 'B' ? '.on' : ''), { onclick: () => flip(f, 'B') }, 'B  fixed')),
      h('button.btn', { onclick: () => blindStart(f), 'data-info': 'Hear X and Y without knowing which is the fix, choose, then see' }, 'Blind'),
      note(abLevelText(it) + ' · P plays from the spot'));
    return box;
  }
  /* the measured difference (level_db when the match was capped), and how much the master takes back
     (match_db, at most 12 dB: abset_ardour.MAX_MATCH_DB) */
  function abLevel(it) {
    const m = +it.match_db || 0, capped = !!it.match_capped && it.level_db != null;
    return { d: capped ? +it.level_db : m, m: Math.abs(m), capped };
  }
  function abLevelText(it) {
    const l = abLevel(it), side = l.d >= 0 ? 'B' : 'A', by = HX.fmtDb(Math.abs(l.d));
    if (l.capped) return side + ' is ' + by + ' dB louder: turned down on the master by ' + l.m + ' dB, the most it is, while you listen';
    return side + ' is ' + by + ' dB louder: turned down on the master while you listen';
  }
  HX.abLevelText = abLevelText;

  function renderRow(f, i) {
    const t = trackOf(f), st = statusOf(f), amt = amountOf(f);
    const live = isLiveApplied(f);
    const protMatch = _rpMatchFinding(f);
    const curEntry = R.data && R.data.decisions && R.data.decisions[f.id];
    const qAns = (f.handling === 'question' || f.applies === 'answer') && curEntry && typeof curEntry === 'object' ? String(curEntry.note || '') : '';
    const pillText = live
      ? ('✓ Applied (' + liveStrengthOf(f) + '%)')
      : protMatch
        ? '🔒 User edit'
        : qAns
          ? ('✓ ' + (qAns === 'both' ? 'Both' : qAns === 'leave' ? 'As sung' : qAns))
          : (st === 'approved' && isScalableItem(f) && amt < 100 ? st + ' @' + amt + '%' : st);
    const rowSlider = isScalableItem(f)
      ? h('div.rv-row-str', {
          onclick: (e) => e.stopPropagation(),
          style: { gridColumn: '1 / -1', display: 'flex', alignItems: 'center', gap: '6px', paddingTop: '3px', paddingLeft: '24px' },
        },
          makeStrengthControl({
            amount: amt,
            compact: true,
            previewFn: (v) => {
              const d = scaledDeltaText(f, v);
              return d ? (v + '% (' + d + ')') : (v + '%');
            },
            onCommit: (v, redraw) => setItemAmount(f, v, redraw),
          }))
      : null;
    return h('div.rv-row' + (i === R.cur ? '.on' : ''), { onclick: () => select(i) },
      h('span.n', null, String(i + 1).padStart(2, '0')), h('i.sev.' + sevOf(f)),
      h('div.ti', null, h('b', null, problemWords(f)), h('small', null, fixWords(f))),
      h('span.tk', null, h('i', { style: { background: t ? t.color : 'var(--line2)' } }), f.engine_track || f.track || ''),
      h('span.at', null, fmtAt(f.at_s)),
      h('span.pill.' + st + (protMatch ? '.rv-protected-pill' : ''), live ? { style: { color: 'var(--ok)', borderColor: 'var(--ok)' } } : (protMatch ? { title: 'Ignored by Apply All to protect your manual edit: ' + protMatch.label } : null), pillText),
      rowSlider);
  }

  /* ── render ── */
  function closeLiveMore() {
    if (!R.moreOpen) return;
    R.moreOpen = false;
    const m = root && root.querySelector && root.querySelector('.rv-more-menu');
    const b = root && root.querySelector && root.querySelector('.rv-more-btn');
    if (m) { m.hidden = true; if (m.classList) m.classList.remove('open'); }
    if (b && b.classList) { b.classList.remove('on'); if (b.setAttribute) b.setAttribute('aria-expanded', 'false'); }
  }
  HX.closeLiveMore = closeLiveMore;
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('pointerdown', (e) => {
      if (!R.moreOpen) return;
      if (e && e.target && e.target.closest && e.target.closest('.rv-more-wrap')) return;
      closeLiveMore();
    });
    document.addEventListener('keydown', (e) => {
      if (HX.modalOpen() || (HX.noEngineScreen && HX.noEngineScreen())) return;
      if (e && e.key === 'Escape') closeLiveMore();
    });
  }
  HX.on('view', () => closeLiveMore());
  function reviewWaveSvg() {
    if (typeof document === 'undefined' || !document.createElementNS) {
      return h('svg', { viewBox: '0 0 24 24', width: '36', height: '36', fill: 'none', stroke: 'currentColor', 'aria-hidden': 'true' });
    }
    const ns = 'http://www.w3.org/2000/svg';
    const s = document.createElementNS(ns, 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('width', '36');
    s.setAttribute('height', '36');
    s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', '1.6');
    s.setAttribute('stroke-linecap', 'round');
    s.setAttribute('stroke-linejoin', 'round');
    s.setAttribute('aria-hidden', 'true');
    ['M3 12h2.5l2-6.5 3 13 2.5-9 2 5.5 1.8-3H21', 'M4 5h3', 'M17 5h3', 'M4 19h3', 'M17 19h3'].forEach((d) => {
      const p = document.createElementNS(ns, 'path');
      p.setAttribute('d', d);
      s.appendChild(p);
    });
    return s;
  }
  HX.reviewWaveSvg = reviewWaveSvg;

  /* The way into a scan, one box for both layouts: what a scan does and its button, then the questions, then how far it is. */
  function scanBox() {
    const box = h('div.rv-empty.hx-empty', { style: { maxWidth: '460px' } });
    add(box, h('div.hx-empty-ico', null, reviewWaveSvg()));
    if (R.busy === 'scan') add(box, h('h3.hx-empty-title', null, 'Scanning ' + (R.st && R.st.session ? R.st.session.split(/[\\/]/).pop().replace(/\.ardour$/, '') : '')), h('div.scanbar', null, h('i', { style: { width: pct().toFixed(1) + '%' } })), h('span.scanstage', null, scanStageText()),
      h('pre.rv-log.mono', { style: { textAlign: 'left', fontSize: '10.5px', color: 'var(--tx3)', whiteSpace: 'pre-wrap', margin: 0, maxWidth: '440px', minHeight: '6em' } }, R.log.slice(-6).join('\n')));
    else if (R.confirm === 'scan') {
      const curMode = currentScanMode();
      const btnLabel = (R.st && R.st.dirty ? 'Save & ' : 'Run ') + scanModeRunLabel(curMode);
      const IK = HX.reviewIntake ? HX.reviewIntake.panel({ redraw: draw, start: () => scan(true), cancel: () => { R.confirm = null; draw(); }, picker: renderScanCatPicker, busy: !!R.busy }) : null;
      const dirtyNote = R.st && R.st.dirty ? h('p.hx-empty-sub', { style: { color: 'var(--warn)' } }, 'The session has unsaved changes: they are saved first.') : null;
      if (IK && IK.simple) { box.style.maxWidth = '540px'; add(box, IK.el, dirtyNote); }
      else {
        if (IK) box.style.maxWidth = '700px';
        add(box, IK ? null : h('h3.hx-empty-title', null, 'Choose scan type'), IK ? null : h('p.hx-empty-sub', null, 'Use Quick Mix & Master to skip slow repair checks and jump straight to mix & master fixes, Initial / Quick Scan while editing, or Full Mastering Scan for the complete review.'),
          IK ? IK.el : renderScanCatPicker(),
          dirtyNote,
          h('div.rv-actions.hx-empty-acts', null,
            h('button.btn.primary', { type: 'button', onclick: () => scan(true) }, btnLabel, h('kbd', null, '⏎')),
            h('button.btn', { type: 'button', onclick: () => { R.confirm = null; draw(); } }, 'Cancel')));
      }
    }
    else if (R.opened && R.st && R.st.session && (R.st.session.endsWith('/' + R.opened) || R.st.session.endsWith('\\' + R.opened))) add(box, h('h3.hx-empty-title', null, R.opened.replace(/\.ardour$/, '') + ' is open'), h('p.hx-empty-sub', null, 'The engine is on the new snapshot with your approved fixes; the original snapshot is unchanged. Run Quick Mix & Master for fast sound fixes, Quick Scan to verify edits, or Full Mastering Scan for the complete check.'),
      h('div.hx-empty-acts', null,
        h('button.btn.ai', { type: 'button', onclick: () => scan(false, 'quick_mix') }, '🎚 Quick Mix & Master'),
        h('button.btn', { type: 'button', onclick: () => scan(false, 'quick') }, '⚡ Initial / Quick Scan'),
        h('button.btn', { type: 'button', onclick: () => scan(false, 'mastering') }, '✦ Full Mastering Scan')));
    else add(box, h('h3.hx-empty-title', null, 'Find what needs fixing'), h('p.hx-empty-sub', null, HX.reviewIntake && HX.reviewIntake.simple()
      ? 'A scan measures your song. Then you go through the most useful fixes one at a time. Nothing changes until you approve it.'
      : 'Run Quick Mix & Master to skip slow repair checks and jump straight to mix & master fixes, Initial / Quick Scan (no mix bounce) while editing, or Full Mastering Scan for every repair + mastering check.'),
      R.loading ? h('span.stat', null, 'Reading…') : (HX.reviewIntake && HX.reviewIntake.simple()) ? h('div.hx-empty-acts', null,
        h('button.btn.primary.rvi-big', { type: 'button', onclick: () => scan(false) }, 'Improve the mix (measured checks)')) : h('div.hx-empty-acts', null,
        h('button.btn.ai', { type: 'button', onclick: () => scan(false, 'quick_mix') }, '🎚 Quick Mix & Master'),
        h('button.btn', { type: 'button', onclick: () => scan(false, 'quick') }, '⚡ Initial / Quick Scan'),
        h('button.btn', { type: 'button', onclick: () => scan(false, 'mastering') }, '✦ Full Mastering Scan')));
    return box;
  }

  /* The guided page's own way into a scan: shown until this song has one, and while one is asked for or runs */
  function guidedStartBox() {
    if (R.data && R.busy !== 'scan' && R.confirm !== 'scan' && !R.err) return null;
    const err = R.err ? h('div.rv-confirm', { role: 'alert', style: { borderColor: 'var(--bad)', background: 'transparent' } }, h('span', null, R.err), h('button.btn.ghost', { type: 'button', onclick: () => { R.err = ''; draw(); } }, 'Dismiss')) : null;
    if (R.data && R.busy !== 'scan' && R.confirm !== 'scan') return err;
    const box = scanBox();
    if (err) box.prepend(err);
    return box;
  }

  /* The guided page: approving a card is a decision, this puts the approved fixes in the song (or takes them out again) */
  function guidedApplyBar() {
    if (!R.data || R.busy === 'scan' || R.confirm === 'scan') return null;
    const say = (words, ...acts) => h('div.gr-apply#grApply', { role: 'status' }, h('span.gr-apply-copy', null, words), acts.length ? h('span.gr-try-acts', null, acts) : null);
    const btn = (label, go, pri) => h('button.btn.sm' + (pri ? '.primary' : ''), { type: 'button', disabled: !!R.busy, onclick: go }, label);
    const word = { apply: 'Saving a new version of your song…', open: 'Opening the new version…', ab: 'Making the A/B…', liveapply: 'Putting the fixes in your song…', liveundo: 'Taking the fixes out…' }[R.busy];
    if (word) return say(word);
    if (R.confirm === 'open' && R.lastOut) {
      return say('Saved as a new version beside your song: ' + R.lastOut.split(/[\\/]/).pop().replace(/\.ardour$/, '') + '.',
        btn('Open it', () => openSnap(), true), btn('Not now', () => { R.confirm = null; draw(); }));
    }
    const mine = list().filter((f) => isGroupIncluded(groupKeyOf(f)) && !_rpIsProtected(f) && decOf(f) === 'approve');
    const live = mine.filter((f) => canApplyLive(f) && (!isLiveApplied(f) || isLiveDirty(f)));
    const files = mine.filter((f) => appliable(f) && !canApplyLive(f));
    const inSong = Object.keys(R.liveApplied || {}).length;
    const n = (k, one, many) => k + ' ' + (k === 1 ? one : many);
    const words = [], acts = [];
    if (live.length) {
      words.push(n(live.length, 'approved fix is', 'approved fixes are') + ' not in your song yet.');
      acts.push(btn(live.length === 1 ? 'Put it in the song' : 'Put them in the song', () => applyLive(live.map((f) => f.id)), true));
    } else if (files.length) {
      words.push(n(files.length, 'approved repair goes', 'approved repairs go') + ' into a new version beside your song. This one stays as it is.');
      acts.push(btn('Save new version', () => apply(), true));
    }
    if (inSong) {
      words.push(n(inSong, 'fix is', 'fixes are') + ' in your song.');
      acts.push(btn(inSong === 1 ? 'Take it out' : 'Take them out', () => undoLive(null, true)));
    }
    return words.length ? say(words.join(' '), ...acts) : null;
  }

  function draw() { root = root || HX.$('#viewReview'); if (root && S.ui.view === 'review') render(root); }
  function render(el) {
    _rpMemo = new Map();
    try { return renderNow(el); } finally { _rpMemo = null; }
  }
  function renderNow(el) {
    ensureReviewPolishStyles();
    root = el;
    if (HX.guidedReview && HX.guidedReview.shouldRenderGuided()) {
      HX.guidedReview.renderInto(el, {
        dir: R.data && R.data.dir ? R.data.dir : '',
        songName: (R.data && R.data.song) || (S.session && S.session.name) || 'Current song',
        findingsCount: list().length,
        startBox: guidedStartBox(),
        applyBar: guidedApplyBar(),
        asking: R.busy === 'scan' || R.confirm === 'scan',
        scan: () => scan(false),
        redraw: draw,
        playAB: (fid, side) => {
          const f = list().find((x) => x && x.id === fid);
          if (f) playAB(f, side);
        },
        stopAB: () => stopAB(),
      });
      return;
    }
    const prevListScroll = (el.querySelector && el.querySelector('.rv-list')) ? el.querySelector('.rv-list').scrollTop : 0;
    const prevDetailScroll = (el.querySelector && el.querySelector('.rv-detail')) ? el.querySelector('.rv-detail').scrollTop : 0;
    const prevRootScroll = el.scrollTop || 0;
    root = el; el.innerHTML = '';
    const L = list(), nApp = approvedN();
    const groups = L.length ? buildGroups(L) : [];
    const fixableOpen = L.filter((f) => !isTuneAlignItem(f) && isGroupIncluded(groupKeyOf(f)) && !_rpIsProtected(f) && !R.applied[f.id] && !isLiveApplied(f) && (f.handling === 'written' || f.handling === 'file') && decOf(f) !== 'approve');
    const rejectableOpen = L.filter((f) => !R.applied[f.id] && !isLiveApplied(f) && decOf(f) !== 'skip');
    const liveReady = L.filter((f) => isGroupIncluded(groupKeyOf(f)) && !_rpIsProtected(f) && decOf(f) === 'approve' && canApplyLive(f) && (!isLiveApplied(f) || isLiveDirty(f)));
    const offlineOnly = L.filter((f) => isGroupIncluded(groupKeyOf(f)) && !_rpIsProtected(f) && appliable(f) && !canApplyLive(f));
    const liveAppliedCount = Object.keys(R.liveApplied || {}).length;
    const actionableApproved = liveReady.length + offlineOnly.length;
    /* what Apply All approves by itself: fixes with no decision yet (a rejected or noted one stays as you left it) */
    const applyAllOpen = fixableOpen.filter((f) => !decOf(f));
    const recsPending = HX.reviewRecs ? HX.reviewRecs.pending(R.data) : 0;    /* the ticked Recommended plug-ins: Apply All adds them too */
    const applyAllCount = recsPending + (actionableApproved > 0
      ? actionableApproved
      : (applyAllOpen.length > 0 && liveAppliedCount === 0
        ? applyAllOpen.length
        : (liveAppliedCount > 0 && !R.liveSnapSaved ? liveAppliedCount : 0)));
    const snapCount = nApp || liveAppliedCount;
    const applyWhy = (!applyAllCount && L.length) ? applyAllWhy(L) : '';
    const nOpen = count('open'), nApproved = count('approved'), nChanged = count('changed'), nSkipped = count('skipped'), nApplied = count('applied');
    const busyWord = { scan: 'Scanning…', apply: 'Writing the snapshot…', open: 'Opening the snapshot…', ab: 'Building A/B…', abset: 'Building the A/B session…', liveapply: 'Applying live…', liveundo: 'Undoing live…' }[R.busy];
    const moreMenu = h('div.rv-more-menu' + (R.moreOpen ? '.open' : ''), { role: 'menu', 'aria-label': 'More review actions', hidden: !R.moreOpen },
      h('button.rv-more-item#rvApplyLive', {
        type: 'button', role: 'menuitem',
        disabled: !liveReady.length || !!R.busy,
        onclick: (e) => { e.stopPropagation(); R.moreOpen = false; applyLive(liveReady.map((f) => f.id)); },
        'data-info': 'Apply Approved Live (' + liveReady.length + ') — apply approved fixes into the running engine without saving a snapshot',
      }, 'Apply Approved Live (' + liveReady.length + ')'),
      h('button.rv-more-item#rvSaveCopy', {
        type: 'button', role: 'menuitem',
        disabled: !snapCount || !!R.busy,
        onclick: (e) => { e.stopPropagation(); R.moreOpen = false; apply({ stale_ok: true }); },
        'data-info': 'Write the approved fixes into ONE new snapshot beside the original',
      }, 'Save Snapshot…' + (snapCount ? ' (' + snapCount + ')' : '')),
      h('button.rv-more-item.rv-undo-all-live#rvUndoLive', {
        type: 'button', role: 'menuitem',
        disabled: !liveAppliedCount || !!R.busy,
        onclick: (e) => { e.stopPropagation(); R.moreOpen = false; undoLive(null, true); },
        'data-info': 'Undo All Live (' + liveAppliedCount + ') — undo all live-applied changes in place without restarting the engine',
      }, 'Undo Live' + (liveAppliedCount ? ' (' + liveAppliedCount + ')' : '')),
      h('button.rv-more-item#rvAutoApplyToggle', {
        type: 'button', role: 'menuitemcheckbox',
        'aria-checked': String(!!R.autoApply),
        onclick: (e) => { e.stopPropagation(); R.moreOpen = false; setAutoApply(!R.autoApply); HX.toast('Auto-apply after scan: ' + (R.autoApply ? 'On' : 'Off'), 2200); },
        'data-info': 'Toggle automatic review: when On, scans automatically apply all checked fix categories (unchecked categories stay open for manual review)',
      }, (R.autoApply ? '✓ ' : '') + 'Auto-apply after scan: ' + (R.autoApply ? 'On' : 'Off')),
      h('button.rv-more-item#rvBuild', {
        type: 'button', role: 'menuitem',
        disabled: !L.length || !!R.busy,
        onclick: (e) => {
          e.stopPropagation();
          R.moreOpen = false;
          const curF = L[R.cur];
          if (curF && (curF.handling === 'file' || curF.tool === 'tune')) buildAB(curF.id);
          else buildABSession();
        },
        'data-info': 'Build a level-matched A/B comparison snapshot for switching fixes in place',
      }, 'Build A/B'));
    const moreBtn = h('button.btn.rv-btn.rv-more-btn' + (R.moreOpen ? '.on' : ''), {
      type: 'button',
      'aria-haspopup': 'menu',
      'aria-expanded': String(!!R.moreOpen),
      'data-info': 'More review actions (Save Snapshot…, Undo Live, Build A/B)',
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        if (HX.closeReviewLocalMenu) HX.closeReviewLocalMenu();
        R.moreOpen = !R.moreOpen;
        moreMenu.hidden = !R.moreOpen;
        moreMenu.classList.toggle('open', R.moreOpen);
        moreBtn.classList.toggle('on', R.moreOpen);
        if (moreBtn.setAttribute) moreBtn.setAttribute('aria-expanded', String(R.moreOpen));
      },
    }, 'More ▾', (liveAppliedCount > 0 || nApp > 0) ? h('span.rv-more-dot', { 'aria-hidden': 'true' }) : null);
    el.append(h('div.rv-bar', null, h('span.t', null, 'Review'),
      L.length ? h('div.seg.rv-view-seg', { role: 'group', 'aria-label': 'Review list layout' },
        h('button' + (R.viewMode === 'grouped' ? '.on' : ''), { type: 'button', onclick: () => { R.viewMode = 'grouped'; draw(); } }, 'Grouped · ' + groups.length),
        h('button' + (R.viewMode === 'list' ? '.on' : ''), { type: 'button', onclick: () => { R.viewMode = 'list'; draw(); } }, 'List · ' + L.length)) : null,
      L.length ? h('div.stat', null,
        h('span', null, h('b', null, String(nOpen)), 'open'),
        nApproved > 0 ? h('span.a', null, h('b', null, String(nApproved)), 'approved') : null,
        nChanged > 0 ? h('span.c', null, h('b', null, String(nChanged)), 'changed') : null,
        nSkipped > 0 ? h('span.s', null, h('b', null, String(nSkipped)), 'skipped') : null,
        (nApplied || liveAppliedCount) ? h('span', { style: liveAppliedCount ? { color: 'var(--ok)' } : null }, h('b', null, String(liveAppliedCount || nApplied)), liveAppliedCount ? 'live' : 'applied') : null)
        : h('span.stat', null, R.busy === 'scan' ? 'Scanning…' : R.data ? 'No findings' : 'Not scanned yet'),
      h('div.right', null,
        busyWord ? h('span.stat', null, busyWord) : null,
        L.length ? h('div.rv-global-strength-wrap', { role: 'group', 'aria-label': 'System-wide fix strength' },
          h('div.seg.rv-global-str', { role: 'group', 'aria-label': 'Default strength preset' },
            [['Low', 35], ['Med', 65], ['High', 100]].map(([lbl, v]) => {
              const b = h('button' + (R.globalAmount === v ? '.on' : ''), { type: 'button', disabled: !!R.busy, onclick: () => setGlobalAmount(v, true), 'data-info': 'Override all clips & groups to ' + lbl + ' strength (' + v + '%)' }, lbl);
              b._strVal = v;
              return b;
            })),
          h('input.rv-str-slider.rv-global-slider#rvGlobalStrengthSlider', {
            type: 'range', min: '5', max: '100', step: '5', value: String(R.globalAmount),
            disabled: !!R.busy,
            'aria-label': 'System-wide fix strength slider',
            'data-info': 'System-wide fix strength (' + R.globalAmount + '%) — drag to override all group & clip settings',
            oninput: (e) => setGlobalAmount(e.target.value, false),
            onchange: (e) => setGlobalAmount(e.target.value, true),
          }),
          h('span.rv-global-str-val.mono#rvGlobalStrengthVal', null, R.globalAmount + '%')) : null,
        L.length ? h('button.btn.rv-approve-all#rvApproveAll', { type: 'button', disabled: !fixableOpen.length || !!R.busy, onclick: () => decideBatch(fixableOpen.map((f) => f.id), 'approve', 'perItem', false), 'data-info': 'Approve all ' + fixableOpen.length + ' fixable items (respecting per-clip & per-group strength overrides)' }, 'Approve (' + fixableOpen.length + ')') : null,
        L.length ? h('button.btn.rv-reject-all#rvRejectAll', { type: 'button', disabled: !rejectableOpen.length || !!R.busy, onclick: () => decideBatch(rejectableOpen.map((f) => f.id), 'skip', undefined, false), 'data-info': 'Reject / skip remaining open items' }, 'Reject') : null,
        h('button.btn.primary.rv-apply-all#rvApplyAll', { type: 'button', disabled: !applyAllCount || !!R.busy, onclick: () => applyAll(), title: applyWhy || null, 'aria-describedby': applyWhy ? 'rvApplyWhy' : null, 'data-info': applyWhy || ('Apply All (' + applyAllCount + ') — one click: apply approved fixes live, save session & create snapshot') }, 'Apply All (' + applyAllCount + ')'),
        (R.data && R.data.scan_mode === 'quick') ? h('button.btn.ai.rv-master-scan-btn', { type: 'button', disabled: !!R.busy, onclick: () => scan(false, 'quick_mix'), 'data-info': 'Jump straight to mixing & mastering fixes (LUFS, true peak, EQ, compression) without re-running slow repair checks' }, '🎚 Quick Mix & Master') : null,
        h('button.btn.rv-scan-btn', { type: 'button', disabled: !!R.busy, onclick: () => scan(), 'data-info': 'Choose Quick Mix & Master (fast mix/master fixes), Initial / Quick Scan (no mix bounce), or Full Mastering Scan' }, R.data ? 'Rescan' : 'Scan'),
        HX.guidedReview ? HX.guidedReview.buildAdvancedToggleBtn() : null,
        h('div.rv-more-wrap', null, moreBtn, moreMenu))));
    if (HX.guidedReview) {
      const tryBanner = HX.guidedReview.buildTryNoteBanner();
      if (tryBanner) el.append(tryBanner);
    }
    if (applyWhy && !R.busy) el.append(h('div.rv-apply-why#rvApplyWhy', { role: 'note', title: applyWhy }, applyWhy));
    if (HX.listener) el.append(HX.listener.bar({ dir: (R.data && R.data.dir) || '' }));
    if (R.lastIterative && R.lastIterative.ok) {
      const it = R.lastIterative;
      const bm = it.before_metrics || {};
      const am = it.after_metrics || {};
      const fmtDelta = (lbl, b, a, unit) => (b != null && a != null) ? (lbl + ' ' + Number(b).toFixed(1) + ' → ' + Number(a).toFixed(1) + unit) : '';
      const metricBits = [
        fmtDelta('LUFS', bm.integrated_lufs, am.integrated_lufs, ''),
        fmtDelta('Peak', bm.true_peak_dbtp, am.true_peak_dbtp, ' dBTP'),
        fmtDelta('Dynamics', bm.crest_factor_db, am.crest_factor_db, ' dB'),
      ].filter(Boolean).join(' · ');
      const genreBit = it.genre ? ('Genre: ' + it.genre + (it.genre_auto_reason ? ' (auto-detected)' : '')) : '';
      const measuredPass = !!(it.measured_pass || it.release_ready);
      const honestHeadline = measuredPass
        ? (it.release_ready && it.used_listener ? 'Listening Critic + Measured: Release-Ready' : 'Measured: Pass — no regressions')
        : (it.summary || 'Applied and measured');
      const headlineText = (it.summary && (it.summary.indexOf('Listening Critic + Measured:') === 0 || it.summary.indexOf('Measured: Pass') === 0))
        ? it.summary
        : (measuredPass && it.summary ? (honestHeadline + ' — ' + it.summary.replace(/^Release-Ready\b\s*(?:after\s+\d+\s+listening\s+rounds?:?)?\s*/i, '')) : honestHeadline);
      const scorecardList = Array.isArray(it.scorecard) ? it.scorecard : [];
      const scorecardRow = scorecardList.length
        ? h('div.rv-scorecard-pills', { style: { display: 'flex', flexWrap: 'wrap', gap: '5px', marginTop: '4px' } },
            ...scorecardList.map((sc) => {
              const unmeasured = sc.ok == null;
              return h('span', {
                style: {
                  fontSize: '10.5px',
                  padding: '2px 7px',
                  borderRadius: '999px',
                  border: '1px solid ' + (unmeasured ? 'rgba(139,148,158,0.45)' : sc.ok ? 'rgba(63,185,80,0.45)' : 'rgba(248,81,73,0.55)'),
                  background: unmeasured ? 'rgba(139,148,158,0.10)' : sc.ok ? 'rgba(63,185,80,0.10)' : 'rgba(248,81,73,0.10)',
                  color: unmeasured ? 'var(--tx2)' : sc.ok ? 'var(--tx1)' : 'var(--bad, #f85149)',
                },
              }, unmeasured ? (sc.label + ': n/a (not measured)') : (sc.label + ': ' + sc.before + ' → ' + sc.after));
            }))
        : null;
      el.append(h('div.rv-confirm#rvIterativeBanner', {
        style: {
          borderColor: measuredPass ? 'var(--ok, #3fb950)' : 'var(--accent, #58a6ff)',
          background: 'rgba(63, 185, 80, 0.08)',
          display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '8px',
        },
      },
        h('div', { style: { display: 'flex', flexDirection: 'column', gap: '2px' } },
          h('strong', { style: { color: measuredPass ? 'var(--ok, #3fb950)' : 'var(--tx1)' } }, headlineText),
          h('span', { style: { fontSize: '11px', color: 'var(--tx2)' } }, [genreBit, metricBits].filter(Boolean).join(' · ')),
          scorecardRow),
        h('div', { style: { display: 'flex', gap: '6px', flexWrap: 'wrap' } },
          Object.keys(R.liveApplied || {}).length ? h('button.btn#rvUndoIterative', {
            type: 'button',
            onclick: () => { R.lastIterative = null; undoLive(Object.keys(R.liveApplied || {})); },
          }, 'Undo All Fixes') : null,
          h('button.btn.ghost#rvTweakInChat', {
            type: 'button',
            onclick: () => {
              const btn = document.getElementById('btnAssistant') || document.querySelector('[data-panel="assistant"]');
              if (btn) btn.click();
            },
          }, 'Tweak in AI Chat'),
          h('button.btn.ghost', { type: 'button', onclick: () => { R.lastIterative = null; draw(); } }, 'Dismiss'))));
    }

    const err = R.err ? h('div.rv-confirm', { style: { borderColor: 'var(--bad)', background: 'transparent' } }, h('span', null, R.err), h('button.btn.ghost', { onclick: () => { R.err = ''; draw(); } }, 'Dismiss')) : null;
    /* the server folds the silent-bounce line into clip_warning when there is no clipping line: show it once, in its own banner */
    const silentMsg = R.data && R.data.silent_warning ? String(R.data.silent_warning) : '';
    const clipMsg = R.data && R.data.clip_warning && R.data.clip_warning !== silentMsg ? String(R.data.clip_warning).replace(/^warning:\s*/i, '').replace(/^./, (c) => c.toUpperCase()) : '';
    const clipWarn0 = clipMsg ? h('div.rv-confirm', { style: { borderColor: 'var(--warn)', background: 'transparent' } }, h('span', { style: { color: 'var(--warn)' } }, clipMsg)) : null;
    const silentWarn = silentMsg ? h('div.rv-confirm.rv-silent-warn', { role: 'alert', style: { borderColor: 'var(--bad)', background: 'transparent', flexDirection: 'column', alignItems: 'flex-start', gap: '4px' } },
      h('strong', { style: { color: 'var(--bad)' } }, 'The mix bounce is silent — the mix findings below can’t be trusted'),
      h('span', { style: { color: 'var(--tx2)' } }, silentMsg.replace(/^warning:\s*/i, '')),
      h('span', { style: { color: 'var(--tx2)' } }, 'Check before you scan again: no track is soloed by mistake · the Master track is not muted or turned all the way down · no Audio Unit plug-in on the Master is waiting to be authorized (an unlicensed plug-in can output silence).')) : null;
    /* plug-ins the engine held off (loaded switched off) did nothing in the bounce: said once, plainly, above the findings */
    const renderLines = R.data && Array.isArray(R.data.render_warnings) ? R.data.render_warnings.filter(Boolean) : [];
    const renderWarn = renderLines.length ? h('div.rv-confirm.rv-render-warn', { role: 'alert', style: { borderColor: 'var(--warn)', background: 'transparent', flexDirection: 'column', alignItems: 'flex-start', gap: '4px' } },
      ...renderLines.map((t) => h('span', { style: { color: 'var(--warn)' } }, String(t)))) : null;
    const tasteLines = (R.data && Array.isArray(R.data.taste_notes) && HX.tasteUsed ? R.data.taste_notes : []).map((n) => HX.tasteUsed(n, () => refresh(true)));
    const clipWarn = (silentWarn || clipWarn0 || renderWarn) ? h('div.rv-warns', null, silentWarn, clipWarn0, renderWarn) : null;
    if (R.busy === 'scan' || (!L.length && (R.confirm === 'scan' || !R.data))) {
      const box = scanBox();
      if (err) box.prepend(err);
      el.append(h('div', { style: { flex: 1, display: 'flex' } }, box));
      return;
    }
    if (!L.length) {
      el.append(h('div', { style: { flex: 1, display: 'flex' } },
        h('div.rv-empty.hx-empty', null, err, clipWarn, HX.reviewRecs ? HX.reviewRecs.card(R.data, { draw }) : null,
          h('div.hx-empty-ico', null, reviewWaveSvg()),
          h('h3.hx-empty-title', null, 'Nothing to fix'),
          h('p.hx-empty-sub', null, 'The scan found nothing in this session.'),
          h('div.hx-empty-acts', null,
            h('button.btn.ai', { type: 'button', onclick: () => scan(false, 'quick_mix') }, '🎚 Quick Mix & Master'),
            h('button.btn', { type: 'button', onclick: () => scan(false, 'quick') }, '⚡ Initial / Quick Scan'),
            h('button.btn', { type: 'button', onclick: () => scan(false, 'mastering') }, '✦ Full Mastering Scan')))));
      return;
    }

    el.append(summaryCard(scanSummary(L), R, draw));
    const protectBanner = _rpBuildBanner(L, {
      onRedraw: () => draw(),
      onSkip: (items) => decideBatch(items.map((f) => f.id), 'skip', undefined, false),
    });
    if (protectBanner) el.append(protectBanner);
    const recsCard = HX.reviewRecs && HX.reviewRecs.card(R.data, { draw });       /* Quick Mix & Master: the plug-in checklist (review_recs.js) */
    if (recsCard) el.append(recsCard);

    const lst = h('div.rv-list');
    if (R.viewMode === 'list') {
      L.forEach((f, i) => lst.append(renderRow(f, i)));
    } else {
      groups.forEach((g) => {
        const hasCur = g.items.some((x) => x.idx === R.cur);
        const expanded = R.openGroups[g.key] !== undefined ? !!R.openGroups[g.key] : (hasCur && g.items.length <= 12);
        const gAmt = groupAmountOf(g);
        const allApproved = g.approvableItems.length > 0 && g.approvableItems.every((x) => decOf(x.f) === 'approve');
        const allSkipped = g.items.every((x) => decOf(x.f) === 'skip');
        const liveInGroup = g.items.filter((x) => isLiveApplied(x.f));
        const liveFixableInGroup = g.fixableItems.filter((x) => canApplyLive(x.f) && (!isLiveApplied(x.f) || isLiveDirty(x.f)));
        const isTuneAlignGroup = g.items.length > 0 && g.items.every((x) => isTuneAlignItem(x.f));
        const handlingTag = isTuneAlignGroup ? 'Tune & Align'
          : g.approvableItems.some((x) => canApplyLive(x.f)) ? 'Live fix'
          : g.approvableItems.some((x) => x.f.handling === 'written') ? 'Snapshot fix'
          : g.approvableItems.some((x) => x.f.handling === 'file') ? 'Audio file fix' : 'Info / Manual';
        const parts = [];
        if (liveInGroup.length === g.total && g.total > 0) parts.push('All applied');
        else if (g.openCount === g.total) parts.push('All open');
        else if (g.skippedCount === g.total) parts.push('All skipped');
        else {
          if (g.approvedCount) parts.push(g.approvedCount + ' approved');
          if (liveInGroup.length) parts.push(liveInGroup.length + ' applied');
          if (g.openCount) parts.push(g.openCount + ' open');
          if (g.skippedCount) parts.push(g.skippedCount + ' skipped');
        }
        const included = isGroupIncluded(g.key);
        if (!included && g.fixableItems.length > 0) parts.push('manual review');
        parts.push(handlingTag);

        const head = h('div.rv-group-head', {
          onclick: () => {
            R.openGroups[g.key] = !expanded;
            if (!hasCur) {
              const firstOpen = g.items.find((x) => statusOf(x.f) === 'open') || g.items[0];
              if (firstOpen) return select(firstOpen.idx);
            }
            draw();
          },
        },
          g.fixableItems.length > 0 ? h('input.rv-grp-chk', {
            type: 'checkbox',
            checked: included,
            disabled: !!R.busy,
            'aria-label': 'Include ' + g.title + ' in Apply All',
            'data-info': included
              ? g.title + ' is included in Approve All / Apply All / Auto-Apply — uncheck to review manually'
              : g.title + ' is excluded from Apply All (manual review) — check to include',
            onclick: (e) => { e.stopPropagation(); toggleGroupIncluded(g.key); },
          }) : null,
          h('span.rv-grp-chev', null, expanded ? '▾' : '▸'),
          h('i.sev.' + g.sev),
          h('div.rv-grp-ti', null, h('b', null, g.title), h('small', null, parts.join(' · '))),
          g.total > 1 ? h('button.rv-grp-one-pill' + (expanded ? '.on' : ''), {
            type: 'button',
            'data-info': expanded ? 'Hide individual items' : 'Inspect items 1-by-1',
            onclick: (e) => { e.stopPropagation(); R.openGroups[g.key] = !expanded; draw(); },
          }, expanded ? 'Hide ▴' : '1-by-1') : null,
          h('span.rv-grp-cnt.mono', null, String(g.total)));

        let ctls = null;
        const canApplyGrp = g.fixableItems.length > 0 && (liveFixableInGroup.length > 0 || !liveInGroup.length);
        const grpHasItemOverride = g.items.some(({ f }) => !!R.itemOverrides[f.id]);
        if (isTuneAlignGroup) {
          const firstItem = g.items.find((x) => statusOf(x.f) === 'open') || g.items[0];
          const btns = h('div.rv-grp-btns', null,
            h('button.btn.sm.ai.rv-grp-tunealign', {
              type: 'button', disabled: !!R.busy,
              'data-info': 'Open this track in Tune & Align (pitch & timing are edited per track, never batch-applied by Apply All)',
              onclick: (e) => { e.stopPropagation(); if (firstItem) openFindingInTuneAlign(firstItem.f, e.currentTarget); },
            }, 'Tune & Align…'),
            h('button.btn.sm.ghost.rv-grp-skip', {
              type: 'button', disabled: !!R.busy,
              onclick: (e) => {
                e.stopPropagation();
                const ids = g.items.filter((x) => !R.applied[x.f.id]).map((x) => x.f.id);
                decideBatch(ids, allSkipped ? 'clear' : 'skip', undefined, false);
              },
            }, allSkipped ? 'Skipped' : 'Skip'));
          ctls = h('div.rv-group-ctls', null, btns);
        } else if (g.approvableItems.length > 0 || g.total > 1 || liveInGroup.length > 0) {
          const btns = h('div.rv-grp-btns', null,
            g.approvableItems.length > 0 ? h('button.btn.sm.rv-grp-approve' + (allApproved ? '.is-approved' : '.primary'), {
              type: 'button', disabled: !!R.busy,
              onclick: (e) => {
                e.stopPropagation();
                decideBatch(g.approvableItems.map((x) => x.f.id), allApproved ? 'clear' : 'approve', g.scalable ? (grpHasItemOverride ? 'perItem' : gAmt) : undefined, false);
              },
            }, allApproved ? '✓ Approved' : 'Approve') : null,
            canApplyGrp ? h('button.btn.sm.ai.rv-grp-apply', {
              type: 'button', disabled: !!R.busy,
              onclick: async (e) => {
                e.stopPropagation();
                if (liveFixableInGroup.length > 0) {
                  if (grpHasItemOverride && g.scalable) {
                    await decideBatch(liveFixableInGroup.map((x) => x.f.id), 'approve', 'perItem', false);
                    applyLive(liveFixableInGroup.map((x) => x.f.id));
                  } else {
                    applyLive(liveFixableInGroup.map((x) => x.f.id), g.scalable ? gAmt : undefined);
                  }
                } else {
                  decideBatch(g.fixableItems.map((x) => x.f.id), 'approve', g.scalable ? (grpHasItemOverride ? 'perItem' : gAmt) : undefined, true);
                }
              },
            }, 'Apply') : null,
            liveInGroup.length > 0 ? h('button.btn.sm.rv-grp-undo', {
              type: 'button', disabled: !!R.busy,
              onclick: (e) => {
                e.stopPropagation();
                undoLive(liveInGroup.map((x) => x.f.id), false);
              },
            }, '↩ Undo Group (' + liveInGroup.length + ')') : null,
            h('button.btn.sm.ghost.rv-grp-skip', {
              type: 'button', disabled: !!R.busy,
              onclick: (e) => {
                e.stopPropagation();
                const ids = g.items.filter((x) => !R.applied[x.f.id]).map((x) => x.f.id);
                decideBatch(ids, allSkipped ? 'clear' : 'skip', undefined, false);
              },
            }, allSkipped ? 'Skipped' : 'Skip'));
          ctls = h('div.rv-group-ctls', null,
            g.scalable ? makeStrengthControl({ amount: gAmt, compact: true, previewFn: (v) => v + '%', onCommit: (v, redraw) => setGroupAmount(g, v, redraw) }) : null,
            btns);
        }

        const itemsEl = expanded ? h('div.rv-group-items', null, g.items.map(({ f: itemF, idx }) => renderRow(itemF, idx))) : null;
        lst.append(h('div.rv-group' + (hasCur ? '.has-cur' : '') + (!included && g.fixableItems.length > 0 ? '.is-manual' : ''), null, head, ctls, itemsEl));
      });
    }
    const f = L[R.cur] || L[0], det = h('div.rv-detail');
    const curGroup = groups.find((g) => g.items.some((x) => x.idx === R.cur)) || null;
    if (err) det.append(err);
    if (clipWarn) det.append(clipWarn);
    tasteLines.forEach((x) => x && det.append(x));
    /* live apply / undo report no steps: a moving bar says it is working (the word alone looked stuck on a long list) */
    if (R.busy === 'liveapply' || R.busy === 'liveundo') det.append(h('div.rv-confirm.rv-live-busy', { role: 'status' }, h('span', null, busyWord), h('div.scanbar.rv-indet', null, h('i', { style: { width: '35%' } }))));
    if (R.busy === 'apply' || R.busy === 'ab' || R.busy === 'abset' || R.busy === 'open') {
      const canStop = R.busy !== 'open';
      const tailLines = (R.log || []).filter((l) => l && l.trim()).slice(-2).join('\n');
      det.append(h('div.rv-confirm', { style: { flexWrap: 'wrap', gap: '6px 10px' } },
        h('span', null, busyWord + ' ', h('span.scanstage.mono', { style: { color: 'var(--tx3)' } }, scanStageText())),
        h('div.scanbar', null, h('i', { style: { width: pct().toFixed(0) + '%' } })),
        canStop ? h('button.btn', {
          type: 'button',
          style: { marginLeft: 'auto', fontSize: '11px', padding: '2px 8px' },
          onclick: () => api.post('/api/stop', {}).then(() => HX.toast('Stopping…', 1800)).catch(() => {}),
        }, 'Cancel') : null,
        h('pre.rv-log.mono', {
          style: { flexBasis: '100%', textAlign: 'left', fontSize: '10.5px', color: 'var(--tx3)', whiteSpace: 'pre-wrap', margin: '2px 0 0', maxHeight: '3.2em', overflow: 'hidden' },
        }, tailLines)));
    }
    if (R.st && R.st.ab_tracks && Object.keys(R.st.ab_tracks).length) {
      R.trackAbSide = R.trackAbSide || {};
      const tNames = Object.keys(R.st.ab_tracks);
      const pills = tNames.map((tn) => {
        const curSide = R.trackAbSide[tn] || 'B';
        const flip = (side) => {
          api.post('/api/dawreview/track_ab', { dir: R.st.dir, track: tn, side }).then(() => {
            R.trackAbSide[tn] = side;
            HX.toast(`${tn}: switched to ${side === 'A' ? 'Original (Before Fix)' : 'Fixed'} playlist`, 1800);
            draw();
          }).catch((e) => HX.toast('Track A/B failed: ' + (e.message || e), 2600));
        };
        return h('span', {
          style: { display: 'inline-flex', alignItems: 'center', gap: '4px', padding: '2px 6px', borderRadius: '6px', background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.12)', fontSize: '11px' },
        },
          h('strong', { style: { marginRight: '2px' } }, tn),
          h('button', { type: 'button', class: 'btn' + (curSide === 'A' ? ' on' : ''), style: { padding: '2px 6px', fontSize: '10.5px' }, onclick: () => flip('A'), title: 'Switch this track back to its pre-fix playlist in-session' }, 'A · Orig'),
          h('button', { type: 'button', class: 'btn' + (curSide === 'B' ? ' on' : ''), style: { padding: '2px 6px', fontSize: '10.5px' }, onclick: () => flip('B'), title: 'Switch this track to its fixed playlist in-session' }, 'B · Fix'));
      });
      det.append(h('div.rv-confirm.rv-track-ab', { style: { flexWrap: 'wrap', gap: '6px' } },
        h('span', { style: { fontSize: '11px', opacity: '0.85' } }, 'In-Session Track A/B & Undo:'),
        ...pills));
    }
    if (R.confirm === 'scan') {
      const curMode = currentScanMode();
      const btnLabel = (R.st && R.st.dirty ? 'Save & ' : 'Run ') + scanModeRunLabel(curMode);
      const IK = HX.reviewIntake ? HX.reviewIntake.panel({ redraw: draw, start: () => scan(true), cancel: () => { R.confirm = null; draw(); }, picker: renderScanCatPicker, busy: !!R.busy }) : null;
      det.append(h('div.rv-confirm', { style: { flexDirection: 'column', alignItems: 'flex-start', gap: '6px' } },
        IK ? null : h('span', null, 'Choose Quick Mix & Master (skips slow repair checks), Initial / Quick Scan (no mix bounce), or Full Mastering Scan:' + (R.st && R.st.dirty ? ' Unsaved changes are saved first.' : '')),
        IK ? IK.el : renderScanCatPicker(),
        IK && IK.simple ? null : h('div', { style: { display: 'flex', gap: '8px' } },
          h('button.btn.primary', { onclick: () => scan(true) }, btnLabel, h('kbd', null, '⏎')),
          h('button.btn', { onclick: () => { R.confirm = null; draw(); } }, 'Cancel'))));
    }
    if (R.confirm === 'apply') {
      const n = approvedN(), out = R.st && R.st.out;
      det.append(h('div.rv-confirm', null, h('span', null, 'Write ' + n + ' approved fix' + (n > 1 ? 'es' : '') + ' into a new snapshot “' + (out || '').replace(/\.ardour$/, '') + '” in the session folder? The open session is not changed.' + (R.st && R.st.dirty ? ' Changes made since the scan are not in it.' : '')),
        h('button.btn.primary', { onclick: apply }, 'Write snapshot ', h('kbd', null, '⏎')), h('button.btn', { onclick: () => { R.confirm = null; draw(); } }, 'Cancel')));
    }
    if (R.confirm === 'open') {
      det.append(h('div.rv-confirm', null, h('span', null, 'Wrote “' + R.lastOut.split(/[\\/]/).pop().replace(/\.ardour$/, '') + '”. Open it in the engine? The engine restarts on it and the view reads it again.'),
        h('button.btn.primary', { onclick: openSnap }, 'Open snapshot'), h('button.btn', { onclick: () => { R.confirm = null; draw(); } }, 'Stay here')));
    }
    if (R.confirm === 'abopen' && R.ab) {
      det.append(h('div.rv-confirm', null, h('span', null, 'Open “' + R.ab.session.split(/[\\/]/).pop().replace(/\.ardour$/, '') + '” in the engine? It closes ' + (S.session.name || 'this session') + ': what you have not saved there is not kept. The A/B session plays exactly like the original until you press B.'),
        h('button.btn.primary', { onclick: openABSession }, 'Open A/B session'), h('button.btn', { onclick: () => { R.confirm = null; draw(); } }, 'Stay here')));
    }
    const t = trackOf(f);
    det.append(h('h2', null, problemWords(f)),
      h('div.meta', null, h('span', null, 'Track ', h('b', null, f.engine_track || f.track || '—')), h('span', null, 'At ', h('b', null, f.where || fmtAt(f.at_s))), h('span', null, 'Check ', h('b', null, f.tool + (f.kind && f.kind !== f.tool ? ' · ' + f.kind : ''))), h('span', null, 'Severity ', h('b', null, f.severity)), h('span', null, 'Status ', h('b', null, statusOf(f))), f.clipped_bounce ? h('span', { style: { color: 'var(--warn)' } }, 'Measured on a clipped file') : null));
    const canApprove = canApproveItem(f);
    const fLive = isLiveApplied(f);
    const fDirty = isLiveDirty(f);
    const fCanLive = canApplyLive(f);
    const fTuneAlign = isTuneAlignItem(f);
    const rvMainActs = h('div.rv-actions.rv-main', null,
      h('button.btn', { disabled: f.at_s == null, onclick: () => { const b = HX.secToBeats(Math.max(0, f.at_s - 2)); HX.locate(b); HX.play(); }, 'data-info': f.at_s == null ? 'Whole-song finding: no single spot to play' : 'Play from two seconds before · P' }, '▶  Play here ', h('kbd', null, 'P')),
      h('div.hx-bar-spacer', { 'aria-hidden': 'true' }),
      fTuneAlign ? h('button.btn.primary#rvOpenTuneAlign', { type: 'button', disabled: !!R.busy, onclick: (e) => openFindingInTuneAlign(f, e.currentTarget), 'data-info': 'Review and edit pitch or timing per clip in Tune & Align (never run by Apply All)' }, 'Open in Tune & Align…') : null,
      fLive ? h('span.pill.applied.rv-live-badge', { style: { color: 'var(--ok)', borderColor: 'var(--ok)' } }, '✓ Applied (' + liveStrengthOf(f) + '%)') : null,
      (fLive && fDirty) ? h('button.btn.primary.rv-live-update', { disabled: !!R.busy, onclick: () => applyLive([f.id], amountOf(f)), 'data-info': 'Re-apply this fix live at the updated strength without restarting' }, '↻ Update Live') : null,
      fLive ? h('button.btn.rv-live-undo', { disabled: !!R.busy, onclick: () => undoLive([f.id], false), 'data-info': 'Undo this live fix immediately without restarting the engine' }, '↩ Undo') : null,
      (!fLive && fCanLive) ? h('button.btn.ai.rv-live-apply', { disabled: !!R.busy, onclick: () => applyLive([f.id], amountOf(f)), 'data-info': 'Apply this fix directly into the running engine without restarting' }, 'Apply Live') : null,
      !fTuneAlign ? h('button.btn.primary', { disabled: !canApprove || !!R.busy, onclick: () => decide('approve'), 'data-info': canApprove ? 'Approve this fix (click again to undo)' : f.handling_text }, 'Approve ', h('kbd', null, 'Y')) : null,
      h('button.btn', { disabled: !!R.busy, onclick: () => decide('skip') }, 'Skip ', h('kbd', null, 'N')),
      h('button.btn' + (R.note ? '.ai' : ''), { disabled: !!R.busy, onclick: () => { R.note = !R.note; draw(); } }, 'Change ', h('kbd', null, 'C')));
    det.append(rvMainActs);
    const cv = h('canvas'), sp = h('canvas.rv-spec', { role: 'img', tabindex: '0', 'aria-label': 'Track spectrum' });
    det.append(cv, sp);
    const fx = h('div.rv-fix', null,
      h('div.fx', null, h('span.label', null, 'Proposed fix'), h('span.what' + (/\n/.test(String(f.fix || '')) ? '.report' : ''), null, fixWords(f) || '—')),
      h('div.fx', null, h('span.tool', null, f.handling_text + (f.edit ? ' · ' + fmtEdit(f.edit) : ''))));
    const qChoices = questionChoices(f);
    if (qChoices.length) {
      const curEntry = R.data && R.data.decisions && R.data.decisions[f.id];
      const curAns = curEntry && typeof curEntry === 'object' ? String(curEntry.note || '') : '';
      fx.append(h('div.fx.rv-fx-choices', { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px' } },
        h('span.label', null, 'Choose option'),
        ...qChoices.map((ch) => {
          const picked = curAns === ch.value;
          return h('button', {
            type: 'button',
            class: 'btn sm' + (picked ? ' primary on' : ''),
            disabled: !!R.busy || !!R.deciding,
            'aria-pressed': String(picked),
            onclick: () => answerQuestion(f, ch),
          }, (picked ? '✓ ' : '') + ch.label);
        })));
    }
    if (isScalableItem(f)) {
      const curAmt = amountOf(f);
      const previewFn = (v) => {
        const delta = scaledDeltaText(f, v);
        return delta ? (v + '% (' + delta + ')') : (v + '% of full fix');
      };
      fx.append(h('div.fx.rv-fx-strength', null,
        h('span.label', null, 'Strength'),
        makeStrengthControl({ amount: curAmt, compact: false, previewFn, onCommit: (v, redraw) => setItemAmount(f, v, redraw) })));
    }
    if (curGroup && curGroup.approvableItems.length > 1) {
      const gAmt = groupAmountOf(curGroup);
      const curLive = curGroup.items.filter((x) => isLiveApplied(x.f));
      const curLiveTodo = curGroup.approvableItems.filter((x) => canApplyLive(x.f) && (!isLiveApplied(x.f) || isLiveDirty(x.f)));
      fx.append(h('div.fx.rv-fx-groupbar', null,
        h('span.label', null, 'Group (' + curGroup.items.length + ')'),
        h('button.btn.sm.primary', { type: 'button', disabled: !!R.busy, onclick: () => decideBatch(curGroup.approvableItems.map((x) => x.f.id), 'approve', curGroup.scalable ? gAmt : undefined, false) }, 'Approve all ' + curGroup.approvableItems.length + ' in ' + curGroup.title),
        curLiveTodo.length > 0 ? h('button.btn.sm.ai', { type: 'button', disabled: !!R.busy, onclick: () => applyLive(curLiveTodo.map((x) => x.f.id), curGroup.scalable ? gAmt : undefined) }, 'Apply Group') : null,
        curLive.length > 0 ? h('button.btn.sm', { type: 'button', disabled: !!R.busy, onclick: () => undoLive(curLive.map((x) => x.f.id), false) }, '↩ Undo Group (' + curLive.length + ')') : null,
        h('button.btn.sm', { type: 'button', disabled: !!R.busy, onclick: () => decideBatch(curGroup.approvableItems.map((x) => x.f.id), 'approve', curGroup.scalable ? gAmt : undefined, true) }, 'Save snapshot…'),
        h('button.btn.sm', { type: 'button', disabled: !!R.busy, onclick: () => decideBatch(curGroup.items.filter((x) => !R.applied[x.f.id]).map((x) => x.f.id), 'skip', undefined, false) }, 'Skip group')));
    }
    const notes = (f.flagged_notes || []).slice(0, 8);
    if (notes.length) fx.append(h('div.fx', null, h('span.tool', null, 'flagged: ' + notes.map((n) => n.time + ' ' + n.sung + ' ' + (n.cents > 0 ? '+' : '') + n.cents + ' c').join(' · ') + ((f.flagged_notes || []).length > 8 ? ' …' : ''))));
    const e = R.data.decisions[f.id];
    if (e && e.note) fx.append(h('div.fx', null, h('span.label', null, 'Your note'), h('span', null, e.note)));
    if (R.note) {
      const ta = h('textarea', { rows: 2, placeholder: 'What should change? (Settings like fade-ms=20 or amount=0.3 tune the fix when you approve with the note.)', style: { width: '100%', font: 'inherit', background: 'var(--bg1)', color: 'var(--tx0)', border: '1px solid var(--line2)', borderRadius: 'var(--r2)', padding: '6px' } }, (e && e.note) || '');
      ta.addEventListener('keydown', (ev) => { ev.stopPropagation(); if (ev.key === 'Escape') { R.note = false; draw(); } });
      fx.append(ta, h('div.fx', null,
        h('button.btn.ai', { onclick: () => decide('change', ta.value.trim() || 'change requested') }, 'Save as a change'),
        f.handling === 'written' ? h('button.btn', { onclick: () => decide('approve', ta.value.trim()) }, 'Approve with this note') : null,
        h('button.btn.ghost', { onclick: () => { R.note = false; draw(); } }, 'Cancel')));
      requestAnimationFrame(() => ta.focus());
    }
    det.append(fx);
    det.append(abBox(f));
    if (R.data.fix_log && count('applied')) det.append(h('details', null, h('summary.label', null, 'What Apply wrote (fix log)'), h('pre.mono', { style: { whiteSpace: 'pre-wrap', fontSize: '10.5px', color: 'var(--tx2)' } }, R.data.fix_log.split('\n## fix run').pop().slice(-2400))));
    det.append(h('div.label', { style: { marginTop: 'auto' } }, 'J / K  next / previous · Y approve · N skip · C change with a note' + (hasAB(f) ? ' · B A/B' : '') + (f.at_s != null ? ' · P play here' : '')));
    el.append(h('div.rv-split', null, lst, det));
    if (prevListScroll) lst.scrollTop = prevListScroll;
    if (prevDetailScroll) det.scrollTop = prevDetailScroll;
    if (prevRootScroll) el.scrollTop = prevRootScroll;
    if (HX.bindToolbarOverflow) HX.bindToolbarOverflow(rvMainActs, { keepFirst: 1, label: 'More' });
    evidence(cv, sp, f);
  }
  /* B has something to flip or play: an A/B item in the engine's session, or a before / after pair */
  const hasAB = (f) => { const it = abItem(f), row = abRow(f); return !!((it && it.kind) || (row && row.a)); };
  function abBox(f) {
    const row = abRow(f);
    if (f.handling === 'written') return engineAB(f);
    /* a built pair is a player: the class and the finding's id let the buttons follow the clip without a full draw */
    const box = row && row.a ? h('div.rv-actions.rv-ab-player', { 'data-ab': String(f.id) }) : h('div.rv-actions');
    const dim = { style: { color: 'var(--tx3)', fontSize: 'var(--fs-xs)' } };
    const st = abStatus(f);
    const status = h('span.rv-ab-status' + (st.warn ? '.is-warn' : ''), { role: 'status', 'aria-live': 'polite' }, st.text);
    const again = st.rebuild ? h('button.btn.rv-ab-build', { type: 'button', disabled: !!R.busy, onclick: buildAB, 'data-info': 'Build this before / after pair again (the old files are replaced)' }, 'Build A/B again') : null;
    const p = R.abPlay && R.abPlay.id === f.id ? R.abPlay : null;
    const on = (s) => !!(p && p.side === s && !abEl(p, s).paused);
    const side = (s, text) => h('button.' + s.toLowerCase() + (on(s) ? '.on' : ''), { type: 'button', 'aria-pressed': String(on(s)), onclick: () => playAB(f, s) }, text);
    if (row && row.a && row.c) {
      add(box,
        h('div.seg', { 'data-info': 'A = dry (as sung), B = option 1, C = option 2 (level-matched, synced playback)' },
          side('A', row.label_a || 'A · Dry'), side('B', row.label_b || 'B · Note 1'), side('C', row.label_c || 'C · Note 2')),
        h('span.tool.mono', dim, row.seconds + ' s · level-matched' + (row.note ? ' · ' + row.note : '')), status, again);
    } else if (row && row.a) {
      add(box, h('div.seg', { 'data-info': 'A = as it is, B = with the fix (level-matched) · B' }, side('A', 'A  original'), side('B', 'B  fixed')),
        h('span.tool.mono', dim, row.seconds + ' s, B matched ' + row.matched_db + ' dB' + (row.note ? ' · ' + row.note : '')), status, again);
    } else if (f.handling === 'question' || f.applies === 'answer' || f.tool === 'tune') {
      add(box, h('button.btn.rv-ab-build', { disabled: !!R.busy, onclick: buildAB, 'data-info': 'Build a level-matched A/B/C preview: A = Dry (as sung), B = Note option 1, C = Note option 2' }, R.busy === 'ab' ? 'Building…' : 'Build A/B/C Preview'),
        row && row.note ? h('span.tool.mono', dim, row.note) : null);
    } else if (f.handling === 'file') {
      add(box, h('button.btn.rv-ab-build', { disabled: !!R.busy, onclick: buildAB, 'data-info': 'hypnomix ab: a short before / after pair of this fix, level-matched' }, R.busy === 'ab' ? 'Building…' : 'Build A/B'),
        row && row.note ? h('span.tool.mono', dim, row.note) : null);
    } else return h('span');
    return box;
  }

  /* ── evidence: the level and spectrum of the finding's track (and of the bounced mix) around the spot, from the scan ── */
  async function evidence(cv, sp, f) {
    let ev = R.ev[f.id];
    if (!ev) {
      paint(cv, null, 'Reading the evidence…');
      paintSpectrum(sp, null, 'Reading the spectrum…');
      /* every draw while it loads (a key, a progress tick) used to ask the app again: now they all wait for the one reply */
      const cache = R.ev, wait = R.evWait || (R.evWait = {}), wk = R.data.dir + '\n' + f.id;
      if (!wait[wk]) wait[wk] = Promise.resolve(api.get('/api/dawreview/evidence?' + qs({ dir: R.data.dir, id: f.id }))).then((r) => { delete wait[wk]; return r; }, (e) => { delete wait[wk]; throw e; });
      try { ev = await wait[wk]; if (R.ev === cache) R.ev[f.id] = ev; }
      catch (e) { ev = { curves: [], spectrum: null, note: e.message }; }
      if (!R.data || list()[R.cur] !== f) return;
    }
    requestAnimationFrame(() => { paint(cv, ev); paintSpectrum(sp, ev); });
  }
  function fmtHz(hz) { return hz >= 1000 ? (Math.round(hz / 100) / 10).toString().replace(/\.0$/, '') + ' kHz' : Math.round(hz) + ' Hz'; }
  function spectrumSummary(ev) {
    const sp = ev && ev.spectrum;
    if (!sp || !sp.freqs || !sp.freqs.length || !sp.curves || !sp.curves.length) return 'No spectrum for this finding';
    const tr = sp.curves[0], mx = sp.curves.length > 1 ? sp.curves[1] : null;
    if (!tr.values || !tr.values.length) return 'No spectrum for this finding';
    let best = 0;
    for (let i = 1; i < tr.values.length; i++) if (tr.values[i] > tr.values[best]) best = i;
    const fc = sp.freqs[best], lo = fc / Math.pow(2, 1 / 12), hi = fc * Math.pow(2, 1 / 12);
    const span = fmtHz(lo) + '–' + fmtHz(hi);
    let txt = 'Spectrum: strongest at ' + span;
    if (mx && mx.values && mx.values[best] != null) {
      const diff = Math.round(tr.values[best] - mx.values[best]);
      txt += diff > 0 ? ', ' + diff + ' dB over the mix' : diff < 0 ? ', ' + Math.abs(diff) + ' dB under the mix' : ', matching the mix';
    }
    if (ev.band && ev.band.length === 2) txt += ' · problem band ' + fmtHz(ev.band[0]) + '–' + fmtHz(ev.band[1]);
    return txt;
  }
  function paintSpectrum(cv, ev, msg) {
    if (!cv) return;
    const summary = ev ? spectrumSummary(ev) : (msg || 'Track spectrum');
    cv.setAttribute && cv.setAttribute('aria-label', summary);
    if (!cv.isConnected) return;
    const w = cv.clientWidth, hh = cv.clientHeight, ctx = HX.fitCanvas(cv, w, hh);
    const C = { g: HX.css('--grid2'), t3: HX.css('--tx3'), ai: HX.css('--ai'), bad: HX.css('--bad') };
    ctx.clearRect(0, 0, w, hh);
    ctx.font = '9.5px ' + HX.css('--mono'); ctx.fillStyle = C.t3;
    const sp = ev && ev.spectrum;
    if (!sp || !sp.freqs || !sp.freqs.length || !sp.curves || !sp.curves.length) { ctx.fillText(msg || 'No spectrum for this finding', 10, hh / 2); return; }
    const pad = 30, pw = w - pad - 8, ph = hh - 26, lo = -72, hi = 0;
    const lMin = Math.log10(20), lMax = Math.log10(20000);
    const xAt = (hz) => pad + ((Math.log10(HX.clamp(hz, 20, 20000)) - lMin) / (lMax - lMin)) * pw;
    const yAt = (v) => 8 + (1 - (HX.clamp(v, lo, hi) - lo) / (hi - lo)) * ph;
    ctx.strokeStyle = C.g; ctx.lineWidth = 1;
    [-12, -36, -60].forEach((v) => { const y = Math.round(yAt(v)) + 0.5; ctx.beginPath(); ctx.moveTo(pad, y); ctx.lineTo(w - 8, y); ctx.stroke(); ctx.fillText(String(v), 4, y + 3); });
    [[100, '100'], [1000, '1k'], [10000, '10k']].forEach(([hz, lab]) => {
      const x = Math.round(xAt(hz)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, 8); ctx.lineTo(x, 8 + ph); ctx.stroke();
      ctx.fillText(lab, x - ctx.measureText(lab).width / 2, hh - 6);
    });
    if (ev.band && ev.band.length === 2) {
      const x0 = xAt(ev.band[0]), x1 = Math.max(x0 + 2, xAt(ev.band[1]));
      ctx.fillStyle = C.bad || C.ai; ctx.globalAlpha = 0.16; ctx.fillRect(x0, 8, x1 - x0, ph); ctx.globalAlpha = 1;
    }
    sp.curves.slice().reverse().forEach((c, k, arr) => {
      const main = k === arr.length - 1, n = Math.min(sp.freqs.length, (c.values || []).length); if (!n) return;
      ctx.beginPath();
      for (let i = 0; i < n; i++) { const x = xAt(sp.freqs[i]), y = yAt(c.values[i]); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
      ctx.strokeStyle = main ? C.ai : C.t3; ctx.lineWidth = main ? 1.5 : 1; ctx.setLineDash(main ? [] : [3, 3]); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = main ? C.ai : C.t3; ctx.fillText(c.label, w - 8 - ctx.measureText(c.label).width, 18 + (arr.length - 1 - k) * 12);
    });
  }
  function paint(cv, ev, msg) {
    if (!cv.isConnected) return;
    const w = cv.clientWidth, hh = cv.clientHeight, ctx = HX.fitCanvas(cv, w, hh);
    const C = { g: HX.css('--grid2'), t3: HX.css('--tx3'), t1: HX.css('--tx1'), ai: HX.css('--ai'), bad: HX.css('--bad') };
    ctx.clearRect(0, 0, w, hh);
    ctx.font = '9.5px ' + HX.css('--mono'); ctx.fillStyle = C.t3;
    if (!ev || !ev.curves || !ev.curves.length) { ctx.fillText(msg || (ev && ev.note) || 'No evidence for this finding', 10, hh / 2); return; }
    const pad = 30, pw = w - pad - 8, ph = hh - 26, lo = -66, hi = 0;
    const yAt = (v) => 8 + (1 - (HX.clamp(v, lo, hi) - lo) / (hi - lo)) * ph;
    const xAt = (s) => pad + ((s - ev.t0) / Math.max(0.001, ev.t1 - ev.t0)) * pw;
    ctx.strokeStyle = C.g; ctx.lineWidth = 1;
    [-12, -24, -36, -48, -60].forEach((v) => { const y = Math.round(yAt(v)) + 0.5; ctx.beginPath(); ctx.moveTo(pad, y); ctx.lineTo(w - 8, y); ctx.stroke(); ctx.fillText(String(v), 4, y + 3); });
    if (ev.span) { const x0 = xAt(ev.span[0]), x1 = Math.max(x0 + 2, xAt(ev.span[1])); ctx.fillStyle = C.ai; ctx.globalAlpha = 0.12; ctx.fillRect(x0, 8, x1 - x0, ph); ctx.globalAlpha = 1; }
    ev.curves.slice().reverse().forEach((c, k, arr) => {
      const main = k === arr.length - 1, n = c.values.length; if (!n) return;
      ctx.beginPath(); c.values.forEach((v, i) => { const x = pad + (i / Math.max(1, n - 1)) * pw, y = yAt(v); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
      ctx.strokeStyle = main ? C.ai : C.t3; ctx.lineWidth = main ? 1.5 : 1; ctx.setLineDash(main ? [] : [3, 3]); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = main ? C.ai : C.t3; ctx.fillText(c.label, w - 8 - ctx.measureText(c.label).width, 18 + (arr.length - 1 - k) * 12);
    });
    ctx.fillStyle = C.t3;
    ctx.fillText(HX.timeStr(ev.t0).replace(/\.\d+$/, '') + ' – ' + HX.timeStr(ev.t1).replace(/\.\d+$/, '') + ' · ' + (ev.note || '') + (ev.span ? ' · shaded: the finding' : ' · whole song'), pad, hh - 6);
  }

  /* ── keys while the Review view is up (connected) ── */
  function key(e) {
    const k = e.key.toLowerCase();
    if (e.key === 'Enter' && R.confirm === 'scan') { e.preventDefault(); return scan(true); }
    if (e.key === 'Enter' && R.confirm === 'apply') { e.preventDefault(); return apply(); }
    if (e.key === 'Escape' && R.confirm) { R.confirm = null; return draw(); }
    if (!list().length) { if (k === 'j' || k === 'k') { e.preventDefault(); e.stopImmediatePropagation(); } return; }   // J / K are the findings' keys here: never the metronome
    const f = list()[R.cur];
    const map = { j: () => select(R.cur + 1), arrowdown: () => select(R.cur + 1), k: () => select(R.cur - 1), arrowup: () => select(R.cur - 1), y: () => decide('approve'), n: () => decide('skip'), c: () => { R.note = !R.note; draw(); },
      b: () => { const it = abItem(f), bl = R.blind && R.blind.id === f.id ? R.blind : null;
        if (it && it.kind && R.ab.open && !bl) return flip(f, R.want && R.want.id === f.id && R.want.side === 'B' ? 'A' : 'B');
        if (it && it.kind && R.ab.open && bl) { bl.on = bl.on === 'X' ? 'Y' : 'X'; return flip(f, bl[bl.on]); }   /* a blind test stays blind: B swaps X and Y */
        const row = abRow(f); if (row && row.a) return playAB(f, R.abPlay && R.abPlay.side === 'A' ? 'B' : 'A');
        /* nothing to switch yet: say which one step is missing and put it under the next key press */
        if (it && it.kind && R.ab && !R.ab.open && !R.busy) { R.confirm = 'abopen'; draw(); return HX.toast('The A/B session is built but not open: choose Open A/B session to hear B', 3400); }
        const mk = root && typeof root.querySelector === 'function' ? root.querySelector('.rv-ab-build') : null;
        if (mk && !mk.disabled) { if (mk.focus) mk.focus(); return HX.toast('No A/B yet for this finding: press ' + (mk.textContent || 'Build A/B') + ' (it has the focus now, so Enter builds it)', 3600); }
        HX.toast('No A/B for this finding' + (f.handling === 'written' ? ': build and open the A/B session first' : '')); },
      p: () => { if (f.at_s != null) { HX.locate(HX.secToBeats(Math.max(0, f.at_s - 2))); HX.play(); } else HX.toast('Whole-song finding: nothing to play here'); },
      a: () => decide('approve'), s: () => decide('skip') };
    if (map[k]) { e.preventDefault(); e.stopImmediatePropagation(); map[k](); }
  }

  HX.realReview = { render, scan, select, key, applyAll, applyLive, undoLive, buildAB, reload,
    hasAB: (id) => { const row = abRow({ id }); return !!(row && row.a && row.b); },
    noAB: (id) => { const row = abRow({ id }); return !!(row && !row.a && row.note); },      /* it was tried: this kind of fix has no before and after */
    openInTuneAlign: (id, opener) => openFindingInTuneAlign(list().find((x) => x && x.id === id), opener),
    paintSpectrum, spectrumSummary, refresh: (force) => refresh(force), leave: () => { R.moreOpen = false; stopAB(); if (R.flip || R.want) unflip().then(() => draw()); }, reset: () => { stopAB(); R.abNote = null; R.evWait = {}; R.flip = null; R.blind = null; R.ab = null; R.st = null; R.data = null; R.confirm = null; R.moreOpen = false; R.err = ''; R.openGroups = {}; R.amounts = {}; R.groupAmounts = {}; R.itemOverrides = {}; R.liveApplied = {}; R.liveSnapSaved = false; } };
})();

/* Hypnomix · the review loop as a view: Scan → findings → A/B → Approve / Skip / Change →
   Apply approved writes ONE new snapshot beside the original (mirrors gtk2_ardour/hypnomix_panel.cc).
   On the mock session the scan and its findings are scripted. Connected to the engine inside the app, the view
   runs the real loop on the engine's session (HX.realReview, below; the server side is hypnomix/app/dawreview.py). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  const _rpIsProtected = (f) => !!(HX.reviewProtection && HX.reviewProtection.isFindingProtected(f));
  const _rpMatchFinding = (f) => (HX.reviewProtection ? HX.reviewProtection.matchFinding(f) : null);
  const _rpOnNewScan = () => { if (HX.reviewProtection) HX.reviewProtection.onNewScan(); };
  const _rpBuildBanner = (items, opts) => (HX.reviewProtection ? HX.reviewProtection.buildBanner(items, opts) : null);
  let root, cur = 0, editing = false, confirm = null, scanning = false,
    viewMode = 'grouped', openGroups = {}, groupPct = {}, itemPct = {}, mockItemOverrides = {}, globalPct = 100, mockLiveApplied = {}, mockSnapSaved = false,
    mockMoreOpen = false;
  const mockIsLiveApplied = (f) => !!(f && mockLiveApplied[f.id]);
  const mockLiveStrength = (f) => (f && mockLiveApplied[f.id] && mockLiveApplied[f.id].strength) || mockPctOf(f);
  const mockIsLiveDirty = (f) => mockIsLiveApplied(f) && mockLiveApplied[f.id].strength !== mockPctOf(f);

  HX.mountReview = function () { root = HX.$('#viewReview'); render(); };
  const real = () => HX.mcp.connected && HX.api.inApp;

  const count = (st) => S.findings.filter((f) => (Array.isArray(st) ? st.includes(f.status) : f.status === st)).length;
  const barStr = (b) => 'bar ' + (Math.floor(b / 4) + 1) + (b % 4 ? '.' + (Math.floor(b % 4) + 1) : '');
  const trackOf = (f) => HX.track(f.track) || { name: '?', color: '#888' };
  const mockClampPct = (v) => Math.round(HX.clamp(Number.isFinite(+v) ? +v : 100, 5, 100));
  const mockGroupKey = (f) => (f.kind === 'mask' || f.kind === 'res') ? 'maskres' : (f.kind || 'other');
  const MOCK_GROUP_TITLES = {
    vocallevel: 'Vocal Level Rides',
    harmony: 'Harmony Balance',
    edge: 'Comp Edges',
    tune: 'Pitch & Tuning',
    stack: 'Stack Timing',
    maskres: 'Frequency Masking & Resonance',
    hiss: 'Noise Floor',
    peak: 'True Peak & Loudness',
  };
  const mockGroupTitle = (key) => MOCK_GROUP_TITLES[key] || key;
  const mockPctOf = (f) => (itemPct[f.id] != null ? itemPct[f.id] : (f.orig ? mockClampPct((f.fix.amount / f.orig) * 100) : 100));
  const mockSevRank = (f) => (f.sev === 'high' ? 0 : f.sev === 'med' ? 1 : 2);
  function mockBuildGroups() {
    const map = new Map();
    S.findings.forEach((f, idx) => {
      const key = mockGroupKey(f);
      let g = map.get(key);
      if (!g) {
        g = { key, title: mockGroupTitle(key), items: [], openCount: 0, approvedCount: 0, skippedCount: 0, approvableItems: [], maxSevRank: 2 };
        map.set(key, g);
      }
      const item = { f, idx };
      g.items.push(item);
      if (f.status === 'open') g.openCount++;
      else if (f.status === 'approved' || f.status === 'changed') g.approvedCount++;
      else if (f.status === 'skipped') g.skippedCount++;
      if (f.status !== 'applied') g.approvableItems.push(item);
      const sr = mockSevRank(f);
      if (sr < g.maxSevRank) g.maxSevRank = sr;
    });
    const groups = Array.from(map.values());
    groups.forEach((g) => {
      g.total = g.items.length;
      g.sev = g.maxSevRank === 0 ? 'high' : g.maxSevRank === 1 ? 'med' : 'low';
    });
    groups.sort((a, b) => (a.maxSevRank !== b.maxSevRank ? a.maxSevRank - b.maxSevRank : b.total - a.total));
    return groups;
  }
  function mockGroupPctOf(g) {
    if (groupPct[g.key] != null) return groupPct[g.key];
    return g.items.length ? mockPctOf(g.items[0].f) : globalPct;
  }
  function makeMockStrength({ amount, compact, previewFn, onCommit }) {
    const curV = mockClampPct(amount);
    const wrap = h('div.rv-strength' + (compact ? '.compact' : ''), { onclick: (e) => e.stopPropagation() });
    const btns = [['Low', 35], ['Med', 65], ['High', 100]].map(([lbl, val]) => {
      const b = h('button' + (curV === val ? '.on' : ''), {
        type: 'button',
        'data-info': lbl + ' strength (' + val + '%)',
        onclick: (e) => {
          e.stopPropagation();
          slider.value = String(val);
          syncBtns(val);
          valEl.textContent = previewFn(val);
          onCommit(val, true);
        },
      }, lbl);
      b._strVal = val;
      return b;
    });
    const syncBtns = (v) => btns.forEach((b) => b.classList && b.classList.toggle('on', b._strVal === v));
    const seg = h('div.seg.rv-str-seg', null, btns);
    const valEl = h('span.rv-str-val.mono', null, previewFn(curV));
    const slider = h('input.rv-str-slider', {
      type: 'range', min: '5', max: '100', step: '5', value: String(curV),
      'aria-label': 'Fix strength percentage',
      oninput: (e) => {
        e.stopPropagation();
        const v = mockClampPct(e.target.value);
        syncBtns(v);
        valEl.textContent = previewFn(v);
        onCommit(v, false);
      },
      onchange: (e) => {
        e.stopPropagation();
        onCommit(mockClampPct(e.target.value), true);
      },
    });
    wrap.append(seg, slider, valEl);
    return wrap;
  }
  function setMockItemPct(f, pct, cv, whatAmtEl, redraw, fromGroupOrGlobal) {
    pct = mockClampPct(pct);
    itemPct[f.id] = pct;
    if (!fromGroupOrGlobal) mockItemOverrides[f.id] = true;
    const wasB = f.ab === 'B';
    if (wasB) setABsilent(f, 'A');
    f.fix.amount = Math.round((f.orig * pct / 100) * 10) / 10;
    if (wasB) setABsilent(f, 'B');
    if (f.status === 'approved' && f.fix.amount !== f.orig) f.status = 'changed';
    else if (f.status === 'changed' && f.fix.amount === f.orig) f.status = 'approved';
    if (whatAmtEl) whatAmtEl.textContent = fmtAmt(f);
    if (redraw) render();
    else if (cv) drawEvidence(cv, f);
  }
  function setMockGroupPct(g, pct, redraw) {
    pct = mockClampPct(pct);
    groupPct[g.key] = pct;
    g.items.forEach(({ f }) => {
      delete mockItemOverrides[f.id];
      setMockItemPct(f, pct, null, null, false, true);
    });
    if (redraw) render();
  }
  function setMockGlobalPct(pct, commit) {
    pct = mockClampPct(pct);
    globalPct = pct;
    groupPct = {};
    mockItemOverrides = {};
    S.findings.forEach((f) => {
      groupPct[mockGroupKey(f)] = pct;
      setMockItemPct(f, pct, null, null, false, true);
    });
    if (commit === false && root && root.querySelector) {
      const gVal = root.querySelector('#rvGlobalStrengthVal');
      if (gVal) gVal.textContent = pct + '%';
      const gSlider = root.querySelector('#rvGlobalStrengthSlider');
      if (gSlider && String(gSlider.value) !== String(pct)) gSlider.value = String(pct);
      if (root.querySelectorAll) {
        root.querySelectorAll('.rv-global-str button').forEach((b) => {
          if (b && b.classList) b.classList.toggle('on', b._strVal === pct);
        });
        root.querySelectorAll('.rv-group-ctls .rv-str-slider').forEach((s) => { s.value = String(pct); });
        root.querySelectorAll('.rv-group-ctls .rv-str-val').forEach((v) => { v.textContent = pct + '%'; });
        root.querySelectorAll('.rv-group-ctls .rv-str-seg button').forEach((b) => {
          if (b && b.classList) b.classList.toggle('on', b._strVal === pct);
        });
        const detS = root.querySelector('.rv-fx-strength .rv-str-slider');
        const detV = root.querySelector('.rv-fx-strength .rv-str-val');
        const curF = S.findings[cur];
        if (detS && curF) {
          detS.value = String(pct);
          if (detV) detV.textContent = pct + '% · ' + (Math.round((curF.orig * pct / 100) * 10) / 10) + ' ' + curF.fix.unit;
          root.querySelectorAll('.rv-fx-strength .rv-str-seg button').forEach((b) => {
            if (b && b.classList) b.classList.toggle('on', b._strVal === pct);
          });
        }
      }
      return;
    }
    render();
  }
  function mockDecideBatch(items, st, pct, andApply) {
    if (!items || !items.length) return;
    items.forEach(({ f }) => {
      if (f.status === 'applied') return;
      if (st === 'approved') {
        const effP = pct === 'perItem' ? mockPctOf(f) : (pct != null ? mockClampPct(pct) : mockPctOf(f));
        itemPct[f.id] = effP;
        f.fix.amount = Math.round((f.orig * effP / 100) * 10) / 10;
      }
      f.status = st === 'approved' && f.fix.amount !== f.orig ? 'changed' : st;
    });
    HX.emit('findings');
    if (st !== 'open') HX.emit('review', { what: 'decided', status: st });
    if (andApply && count(['approved', 'changed']) > 0) confirm = 'apply';
    render();
  }
  function applyMockLive(itemsOrIds, overridePct) {
    const arr = (itemsOrIds || []).map((x) => (typeof x === 'string' ? S.findings.find((f) => f.id === x) : (x && x.f ? x.f : x))).filter(Boolean);
    if (!arr.length) return;
    arr.forEach((f) => {
      if (mockLiveApplied[f.id]) {
        (mockLiveApplied[f.id].ops || []).slice().reverse().forEach((o) => HX.setLocal(o, o.before));
      }
      if (overridePct != null) {
        const p = mockClampPct(overridePct);
        itemPct[f.id] = p;
        f.fix.amount = Math.round((f.orig * p / 100) * 10) / 10;
      }
      const ops = fixOps(f, f.fix.amount);
      ops.forEach((o) => HX.setLocal(o, o.after));
      f._ops = null;
      f.ab = 'A';
      mockLiveApplied[f.id] = { strength: mockPctOf(f), ops };
      f.status = 'applied';
    });
    mockSnapSaved = false;
    HX.emit('preview');
    HX.emit('findings');
    HX.emit('review', { what: 'liveapplied', count: arr.length });
    HX.toast && HX.toast('Applied ' + arr.length + ' fix' + (arr.length === 1 ? '' : 'es') + ' live (no restart)');
    render();
  }
  function applyMockAll() {
    leave(S.findings[cur]);
    let todo = S.findings.filter((f) => !_rpIsProtected(f) && (f.status === 'approved' || f.status === 'changed') && (!mockIsLiveApplied(f) || mockIsLiveDirty(f)));
    const openItems = S.findings.filter((f) => !_rpIsProtected(f) && f.status !== 'applied' && f.status !== 'approved' && f.status !== 'changed' && f.status !== 'skipped');
    if (!todo.length && !Object.keys(mockLiveApplied).length && openItems.length) {
      openItems.forEach((f) => {
        const p = mockPctOf(f);
        itemPct[f.id] = p;
        f.fix.amount = Math.round((f.orig * p / 100) * 10) / 10;
        f.status = f.fix.amount !== f.orig ? 'changed' : 'approved';
      });
      todo = openItems.slice();
    }
    todo.forEach((f) => {
      if (mockLiveApplied[f.id]) {
        (mockLiveApplied[f.id].ops || []).slice().reverse().forEach((o) => HX.setLocal(o, o.before));
      }
      const ops = fixOps(f, f.fix.amount);
      ops.forEach((o) => HX.setLocal(o, o.after));
      f._ops = null;
      f.ab = 'A';
      mockLiveApplied[f.id] = { strength: mockPctOf(f), ops };
      f.status = 'applied';
    });
    const totalDone = todo.length || Object.keys(mockLiveApplied).length;
    if (!totalDone) return;
    const snapName = nextSnap();
    ensureSnapshots().push({ name: snapName, when: 'just now', fixes: totalDone });
    S._lastSnap = snapName;
    mockSnapSaved = true;
    confirm = null;
    HX.emit('preview');
    HX.emit('findings');
    HX.emit('snapshots');
    HX.emit('review', { what: 'applied', live: true });
    HX.toast && HX.toast('Applied ' + totalDone + ' fix' + (totalDone === 1 ? '' : 'es') + ' & saved snapshot ' + snapName);
    render();
  }
  function undoMockLive(itemsOrIds, all) {
    const ids = all
      ? Object.keys(mockLiveApplied)
      : (itemsOrIds || []).map((x) => (typeof x === 'string' ? x : (x && x.f ? x.f.id : (x && x.id)))).filter((id) => !!mockLiveApplied[id]);
    if (!ids.length) return;
    ids.forEach((id) => {
      const entry = mockLiveApplied[id];
      if (entry && entry.ops) entry.ops.slice().reverse().forEach((o) => HX.setLocal(o, o.before));
      delete mockLiveApplied[id];
      const f = S.findings.find((x) => x.id === id);
      if (f && f.status === 'applied') f.status = (mockPctOf(f) < 100 && f.fix.amount !== f.orig) ? 'changed' : 'approved';
    });
    mockSnapSaved = false;
    HX.emit('preview');
    HX.emit('findings');
    HX.emit('review', { what: 'liveundone', count: ids.length });
    HX.toast && HX.toast('Undid ' + ids.length + ' live fix' + (ids.length === 1 ? '' : 'es'));
    render();
  }

  /* finding → the ops it will make (only the ones the engine can do directly; the rest go through the bridge) */
  function fixOps(f, amount) {
    const t = HX.track(f.track); if (!t) return [];
    const x = f.fix;
    if (x.param === 'clipGain') {
      const c = t.clips.find((c) => c.name === x.clip); if (!c) return [];
      const base = c.gainDb;
      return [{ trackId: t.id, param: 'clipGain', key: c.id, before: base, after: Math.round((base + amount) * 10) / 10 }];
    }
    if (x.param === 'device') {
      const di = t.devices.findIndex((d) => d.name === x.device); if (di < 0) return [];
      const pi = t.devices[di].params.findIndex((p) => p.n === x.p); const p = t.devices[di].params[pi];
      const base = p.v;
      const after = x.p === 'Hi-Mid' ? base + amount : amount;
      return [Object.assign({ trackId: t.id, param: 'devParam', key: [di, pi], before: base, after: Math.round(after * 100) / 100 }, t.devices[di].real ? { pluginIndex: t.devices[di].index } : null)];
    }
    return [];
  }
  HX.fixOps = fixOps;
  function setAB(f, ab) {
    if (f.ab === ab) return;
    setABsilent(f, ab);
    HX.log('mock', 'A/B ' + ab + ' · ' + f.title + (f.fix.param === 'clipGain' || f.fix.param === 'device' ? '' : ' (bridge fix: evidence only)'));
    HX.emit('review', { what: 'ab', side: ab });
    render();
  }
  function leave(f) { if (f && f.ab === 'B') setAB(f, 'A'); editing = false; }

  function select(i) {
    if (!S.findings.length) return;
    const prev = S.findings[cur];
    i = HX.clamp(i, 0, S.findings.length - 1);
    if (i !== cur) leave(prev);
    cur = i;
    const f = S.findings[cur];
    HX.select(f.track);
    HX.locate(f.at); HX.scrollToBeat && HX.scrollToBeat(f.at);
    render();
    const row = root.querySelector('.rv-row.on');
    if (row && row.scrollIntoView) row.scrollIntoView({ block: 'nearest' });
    else {
      const grp = root.querySelector('.rv-group.has-cur');
      if (grp && grp.scrollIntoView) grp.scrollIntoView({ block: 'nearest' });
    }
  }
  function decide(st) {
    const f = S.findings[cur]; if (!f) return;
    leave(f);
    f.status = f.status === st ? 'open' : st === 'approved' && f.fix.amount !== f.orig ? 'changed' : st;
    HX.emit('findings');
    if (f.status !== 'open') HX.emit('review', { what: 'decided', status: f.status });
    const next = S.findings.findIndex((g, k) => k > cur && g.status === 'open');
    if (next >= 0) select(next); else render();
  }


  /* ── the demo's scan: it puts the written example findings back, and says so ── */
  const mockFolds = { demo: true, summaryCollapsed: false, mixRecsOpen: false, masterRecsOpen: false };
  HX.runScan = function (skipAsk) {
    if (real()) return RR.scan(skipAsk);
    HX.setView('review');
    if (!skipAsk && HX.mcp.connected) { confirm = 'scan'; render(); return; }      /* the demo saves nothing: nothing to ask */
    confirm = null; scanning = true; S.findings = []; render();
    if (HX.mcp.connected) HX.mcp.save().catch(() => {}); else HX.log('mock', 'session_save {}');
    setTimeout(() => {
      scanning = false; S.scanned = true; cur = 0; openGroups = {}; groupPct = {}; itemPct = {}; mockLiveApplied = {}; mockSnapSaved = false;
      _rpOnNewScan();
      /* the findings are scripted for the mock song; on a real session only those whose track exists survive (normally none) */
      S.findings = HX.makeFindings().filter((f) => HX.track(f.track));
      HX.log('mock', 'hypnomix scan → ' + S.findings.length + ' findings (scripted)');
      HX.emit('findings'); HX.emit('review', { what: 'scanned' });
      if (S.findings.length) select(0); else render();
    }, 500);
  };

  function closeMockMenus(exceptWrap) {
    if (mockMoreOpen && (!exceptWrap || !exceptWrap.classList || !exceptWrap.classList.contains('rv-more-wrap'))) {
      mockMoreOpen = false;
      const m = root && root.querySelector && root.querySelector('.rv-more-menu');
      const b = root && root.querySelector && root.querySelector('.rv-more-btn');
      if (m) { m.hidden = true; if (m.classList) m.classList.remove('open'); }
      if (b && b.classList) { b.classList.remove('on'); if (b.setAttribute) b.setAttribute('aria-expanded', 'false'); }
    }
    if (!exceptWrap || !exceptWrap.classList || !exceptWrap.classList.contains('rv-more-wrap')) {
      if (HX.closeLiveMore) HX.closeLiveMore();
    }
  }
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('pointerdown', (e) => {
      const t = e && e.target;
      const wrap = t && t.closest ? t.closest('.rv-more-wrap') : null;
      closeMockMenus(wrap);
    });
    document.addEventListener('keydown', (e) => {
      if (HX.modalOpen() || (HX.noEngineScreen && HX.noEngineScreen())) return;
      if (e && e.key === 'Escape') {
        closeMockMenus(null);
      }
    });
  }
  HX.on('view', () => closeMockMenus(null));


  function renderMockRow(f, i) {
    const t = trackOf(f), pct = mockPctOf(f);
    const live = mockIsLiveApplied(f);
    const protMatch = _rpMatchFinding(f);
    const pillText = live
      ? ('✓ Applied (' + mockLiveStrength(f) + '%)')
      : protMatch
        ? '🔒 User edit'
        : ((f.status === 'approved' || f.status === 'changed') && pct < 100 ? f.status + ' @' + pct + '%' : f.status);
    const rowSlider = (f && f.fix)
      ? h('div.rv-row-str', {
          onclick: (e) => e.stopPropagation(),
          style: { gridColumn: '1 / -1', display: 'flex', alignItems: 'center', gap: '6px', paddingTop: '3px', paddingLeft: '24px' },
        },
          makeMockStrength({
            amount: pct,
            compact: true,
            previewFn: (v) => v + '%',
            onCommit: (v, redraw) => setMockItemPct(f, v, null, null, redraw),
          }))
      : null;
    return h('div.rv-row' + (i === cur ? '.on' : ''), { onclick: () => select(i) },
      h('span.n', null, String(i + 1).padStart(2, '0')), h('i.sev.' + f.sev),
      h('div.ti', null, h('b', null, String(f.title || '').replace(/`([^`]*)`/g, '$1')), h('small', null, f.fix.label + ' · ' + fmtAmt(f))),
      h('span.tk', null, h('i', { style: { background: t.color } }), t.name),
      h('span.at', null, barStr(f.at)),
      h('span.pill.' + f.status + (protMatch ? '.rv-protected-pill' : ''), live ? { style: { color: 'var(--ok)', borderColor: 'var(--ok)' } } : (protMatch ? { title: 'Ignored by Apply All to protect your manual edit: ' + protMatch.label } : null), pillText),
      rowSlider);
  }

  /* ── render ── */
  let mockReviewDirty = true;
  function render() {
    if (!root) return;
    mockReviewDirty = false;
    if (HX.ensureReviewPolishStyles) HX.ensureReviewPolishStyles();
    if (real()) return RR.render(root);
    if (HX.guidedReview && HX.guidedReview.shouldRenderGuided()) {
      HX.guidedReview.renderInto(root, {
        dir: '',
        songName: (S.session && S.session.name) || 'Current song',
        findingsCount: S.findings.length,
        redraw: render,
        playAB: (fid, side) => {
          const f = S.findings.find((x) => x && x.id === fid);
          if (f) {
            f.ab = side;
            HX.emit('review', { what: 'ab', side });
          }
        },
        stopAB: () => { if (S.findings[cur]) leave(S.findings[cur]); },
      });
      return;
    }
    const prevListScroll = (root.querySelector && root.querySelector('.rv-list')) ? root.querySelector('.rv-list').scrollTop : 0;
    const prevDetailScroll = (root.querySelector && root.querySelector('.rv-detail')) ? root.querySelector('.rv-detail').scrollTop : 0;
    const prevRootScroll = root.scrollTop || 0;
    root.innerHTML = '';
    const nApp = count(['approved', 'changed']);
    const groups = S.findings.length ? mockBuildGroups() : [];
    const approvableOpen = S.findings.filter((f) => !_rpIsProtected(f) && f.status !== 'applied' && f.status !== 'approved' && f.status !== 'changed');
    const rejectableOpen = S.findings.filter((f) => f.status !== 'applied' && f.status !== 'skipped');
    const mockLiveTodo = S.findings.filter((f) => !_rpIsProtected(f) && (f.status === 'approved' || f.status === 'changed') && (!mockIsLiveApplied(f) || mockIsLiveDirty(f)));
    const mockLiveCount = Object.keys(mockLiveApplied).length;
    const mockApplyAllCount = mockLiveTodo.length > 0
      ? mockLiveTodo.length
      : (approvableOpen.length > 0 && mockLiveCount === 0
        ? approvableOpen.length
        : (mockLiveCount > 0 && !mockSnapSaved ? mockLiveCount : 0));
    const mockSnapCount = nApp || mockLiveCount;
    const nOpen = count('open'), nApproved = count('approved'), nChanged = count('changed'), nSkipped = count('skipped');
    const moreMenu = h('div.rv-more-menu' + (mockMoreOpen ? '.open' : ''), { role: 'menu', 'aria-label': 'More review actions', hidden: !mockMoreOpen },
      h('button.rv-more-item#rvApplyLive', {
        type: 'button', role: 'menuitem',
        disabled: !mockLiveTodo.length,
        onclick: (e) => { e.stopPropagation(); mockMoreOpen = false; applyMockLive(mockLiveTodo); },
        'data-info': 'Apply Approved Live (' + mockLiveTodo.length + ') — apply approved fixes directly into the running engine with zero restart',
      }, 'Apply Approved Live (' + mockLiveTodo.length + ')'),
      h('button.rv-more-item#rvSaveCopy', {
        type: 'button', role: 'menuitem',
        disabled: !mockSnapCount,
        onclick: (e) => { e.stopPropagation(); mockMoreOpen = false; apply(); },
        'data-info': 'Write the approved fixes into ONE new snapshot; the original stays untouched',
      }, 'Save Snapshot…' + (mockSnapCount ? ' (' + mockSnapCount + ')' : '')),
      h('button.rv-more-item.rv-undo-all-live#rvUndoLive', {
        type: 'button', role: 'menuitem',
        disabled: !mockLiveCount,
        onclick: (e) => { e.stopPropagation(); mockMoreOpen = false; undoMockLive(null, true); },
        'data-info': 'Undo All Live (' + mockLiveCount + ') — undo all live-applied changes in place without restarting',
      }, 'Undo Live' + (mockLiveCount ? ' (' + mockLiveCount + ')' : '')),
      h('button.rv-more-item#rvBuild', {
        type: 'button', role: 'menuitem',
        disabled: !S.findings.length,
        onclick: (e) => {
          e.stopPropagation();
          mockMoreOpen = false;
          const curF = S.findings[cur];
          if (curF) setAB(curF, curF.ab === 'A' ? 'B' : 'A');
        },
        'data-info': 'Toggle A/B comparison on the selected finding',
      }, 'Build A/B'));
    const moreBtn = h('button.btn.rv-btn.rv-more-btn' + (mockMoreOpen ? '.on' : ''), {
      type: 'button',
      'aria-haspopup': 'menu',
      'aria-expanded': String(!!mockMoreOpen),
      'data-info': 'More review actions (Save Snapshot…, Undo Live, Build A/B)',
      onclick: (e) => {
        if (e && e.stopPropagation) e.stopPropagation();
        mockMoreOpen = !mockMoreOpen;
        moreMenu.hidden = !mockMoreOpen;
        moreMenu.classList.toggle('open', mockMoreOpen);
        moreBtn.classList.toggle('on', mockMoreOpen);
        if (moreBtn.setAttribute) moreBtn.setAttribute('aria-expanded', String(mockMoreOpen));
      },
    }, 'More ▾', (mockLiveCount > 0 || nApp > 0) ? h('span.rv-more-dot', { 'aria-hidden': 'true' }) : null);

    const bar = h('div.rv-bar', null, h('span.t', null, 'Review'),
      S.findings.length ? h('div.seg.rv-view-seg', { role: 'group', 'aria-label': 'Review list layout' },
        h('button' + (viewMode === 'grouped' ? '.on' : ''), { type: 'button', onclick: () => { viewMode = 'grouped'; render(); } }, 'Grouped · ' + groups.length),
        h('button' + (viewMode === 'list' ? '.on' : ''), { type: 'button', onclick: () => { viewMode = 'list'; render(); } }, 'List · ' + S.findings.length)) : null,
      S.findings.length ? h('div.stat', null,
        h('span', null, h('b', null, String(nOpen)), 'open'),
        nApproved > 0 ? h('span.a', null, h('b', null, String(nApproved)), 'approved') : null,
        nChanged > 0 ? h('span.c', null, h('b', null, String(nChanged)), 'changed') : null,
        nSkipped > 0 ? h('span.s', null, h('b', null, String(nSkipped)), 'skipped') : null,
        mockLiveCount ? h('span', { style: { color: 'var(--ok)' } }, h('b', null, String(mockLiveCount)), 'live') : null)
        : h('span.stat', null, S.scanned ? 'No findings' : 'Not scanned yet'),
      h('div.right', null,
        S.findings.length ? h('div.rv-global-strength-wrap', { role: 'group', 'aria-label': 'System-wide fix strength' },
          h('div.seg.rv-global-str', { role: 'group', 'aria-label': 'Default strength preset' },
            [['Low', 35], ['Med', 65], ['High', 100]].map(([lbl, v]) => {
              const b = h('button' + (globalPct === v ? '.on' : ''), { type: 'button', onclick: () => setMockGlobalPct(v, true), 'data-info': 'Override all clips & groups to ' + lbl + ' strength (' + v + '%)' }, lbl);
              b._strVal = v;
              return b;
            })),
          h('input.rv-str-slider.rv-global-slider#rvGlobalStrengthSlider', {
            type: 'range', min: '5', max: '100', step: '5', value: String(globalPct),
            'aria-label': 'System-wide fix strength slider',
            'data-info': 'System-wide fix strength (' + globalPct + '%) — drag to override all group & clip settings',
            oninput: (e) => setMockGlobalPct(e.target.value, false),
            onchange: (e) => setMockGlobalPct(e.target.value, true),
          }),
          h('span.rv-global-str-val.mono#rvGlobalStrengthVal', null, globalPct + '%')) : null,
        S.findings.length ? h('button.btn.rv-approve-all#rvApproveAll', { type: 'button', disabled: !approvableOpen.length, onclick: () => mockDecideBatch(approvableOpen.map((f) => ({ f })), 'approved', 'perItem', false), 'data-info': 'Approve all ' + approvableOpen.length + ' findings (respecting per-clip & per-group strength overrides)' }, 'Approve (' + approvableOpen.length + ')') : null,
        S.findings.length ? h('button.btn.rv-reject-all#rvRejectAll', { type: 'button', disabled: !rejectableOpen.length, onclick: () => mockDecideBatch(rejectableOpen.map((f) => ({ f })), 'skipped', undefined, false), 'data-info': 'Reject / skip remaining open findings' }, 'Reject') : null,
        h('button.btn.primary.rv-apply-all#rvApplyAll', { type: 'button', disabled: !mockApplyAllCount, onclick: () => applyMockAll(), 'data-info': 'Apply All (' + mockApplyAllCount + ') — one click: apply approved fixes live & save snapshot' }, 'Apply All (' + mockApplyAllCount + ')'),
        h('button.btn.rv-scan-btn', { type: 'button', onclick: () => HX.runScan(), 'data-info': 'Show the example findings again' }, S.scanned ? 'Rescan' : 'Scan'),
        HX.guidedReview ? HX.guidedReview.buildAdvancedToggleBtn() : null,
        h('div.rv-more-wrap', null, moreBtn, moreMenu)));

    const listenerBar = HX.listener.bar({ demo: true });
    const tryBanner = HX.guidedReview ? HX.guidedReview.buildTryNoteBanner() : null;
    root.append(bar, listenerBar);
    if (tryBanner) root.append(tryBanner);

    if (!S.findings.length) {
      const box = h('div.rv-empty.hx-empty');
      if (HX.reviewWaveSvg) box.append(h('div.hx-empty-ico', null, HX.reviewWaveSvg()));
      if (scanning) box.append(h('h3.hx-empty-title', null, 'One moment…'));
      else if (confirm === 'scan') {
        box.append(
          h('h3.hx-empty-title', null, 'Save and scan?'),
          h('p.hx-empty-sub', null, 'The session is saved first. The findings in this view are written examples for the practice song.'),
          h('div.rv-actions.hx-empty-acts', null,
            h('button.btn.primary', { type: 'button', onclick: () => HX.runScan(true) }, 'Save and scan ', h('kbd', null, '⏎')),
            h('button.btn', { type: 'button', onclick: () => { confirm = null; render(); } }, 'Cancel')));
      } else if (S.scanned && HX.mcp.connected) {
        box.append(
          h('h3.hx-empty-title', null, 'No findings to show'),
          h('p.hx-empty-sub', null, 'The session was saved. The findings in this view are scripted for the practice song, so they do not apply to this session. Open one of your own songs to scan it.'),
          h('div.hx-empty-acts', null,
            h('button.btn.ai', { type: 'button', onclick: () => HX.runScan() }, 'Rescan session')));
      } else {
        box.append(
          h('h3.hx-empty-title', null, 'Find what needs fixing'),
          h('p.hx-empty-sub', null, 'A scan checks a mix the way an engineer would: vocal level line to line, harmonies over the melody, comp edges, pitch against the chord, stack timing, masking, noise and true peak after AAC. In this demo you see written example findings, so you can try how a review works.'),
          h('div.hx-empty-acts', null,
            h('button.btn.ai', { type: 'button', onclick: () => HX.runScan() }, 'Show the example findings')));
      }
      root.append(h('div', { style: { flex: 1, display: 'flex' } }, box));
      return;
    }

    root.append(HX.scanSummaryCard(HX.scanSummary(S.findings.map((f) => ({ sev: f.sev, tool: f.kind, track: (HX.track(f.track) || {}).name, problem: f.title }))), mockFolds, render));
    const mockProtectBanner = _rpBuildBanner(S.findings, {
      onRedraw: () => render(),
      onSkip: (items) => mockDecideBatch(items.map((f) => ({ f })), 'skipped', undefined, false),
    });
    if (mockProtectBanner) root.append(mockProtectBanner);

    const list = h('div.rv-list');
    if (viewMode === 'list') {
      S.findings.forEach((f, i) => list.append(renderMockRow(f, i)));
    } else {
      groups.forEach((g) => {
        const hasCur = g.items.some((x) => x.idx === cur);
        const expanded = openGroups[g.key] !== undefined ? !!openGroups[g.key] : (hasCur && g.items.length <= 12);
        const gPct = mockGroupPctOf(g);
        const allApproved = g.approvableItems.length > 0 && g.approvableItems.every((x) => x.f.status === 'approved' || x.f.status === 'changed');
        const allSkipped = g.items.every((x) => x.f.status === 'skipped');
        const liveInGroup = g.items.filter((x) => mockIsLiveApplied(x.f));
        const liveTodoInGroup = g.items.filter((x) => x.f.status !== 'skipped' && (!mockIsLiveApplied(x.f) || mockIsLiveDirty(x.f)));
        const parts = [];
        if (liveInGroup.length === g.total && g.total > 0) parts.push('All applied');
        else if (g.openCount === g.total) parts.push('All open');
        else if (g.skippedCount === g.total) parts.push('All skipped');
        else {
          if (g.approvedCount) parts.push(g.approvedCount + ' approved');
          if (liveInGroup.length) parts.push(liveInGroup.length + ' applied');
          if (g.openCount) parts.push(g.openCount + ' open');
          if (g.skippedCount) parts.push(g.skippedCount + ' skipped');
        }
        parts.push('Live fix');

        const head = h('div.rv-group-head', {
          onclick: () => {
            openGroups[g.key] = !expanded;
            if (!hasCur) {
              const firstOpen = g.items.find((x) => x.f.status === 'open') || g.items[0];
              if (firstOpen) return select(firstOpen.idx);
            }
            render();
          },
        },
          h('span.rv-grp-chev', null, expanded ? '▾' : '▸'),
          h('i.sev.' + g.sev),
          h('div.rv-grp-ti', null, h('b', null, g.title), h('small', null, parts.join(' · '))),
          g.total > 1 ? h('button.rv-grp-one-pill' + (expanded ? '.on' : ''), {
            type: 'button',
            'data-info': expanded ? 'Hide individual items' : 'Inspect items 1-by-1',
            onclick: (e) => { e.stopPropagation(); openGroups[g.key] = !expanded; render(); },
          }, expanded ? 'Hide ▴' : '1-by-1') : null,
          h('span.rv-grp-cnt.mono', null, String(g.total)));

        const mockGrpHasItemOverride = g.items.some(({ f }) => !!mockItemOverrides[f.id]);
        const btns = h('div.rv-grp-btns', null,
          g.approvableItems.length > 0 ? h('button.btn.sm.rv-grp-approve' + (allApproved ? '.is-approved' : '.primary'), {
            type: 'button',
            onclick: (e) => {
              e.stopPropagation();
              mockDecideBatch(g.approvableItems, allApproved ? 'open' : 'approved', mockGrpHasItemOverride ? 'perItem' : gPct, false);
            },
          }, allApproved ? '✓ Approved' : 'Approve') : null,
          liveTodoInGroup.length > 0 ? h('button.btn.sm.ai.rv-grp-apply', {
            type: 'button',
            onclick: (e) => {
              e.stopPropagation();
              applyMockLive(liveTodoInGroup, mockGrpHasItemOverride ? undefined : gPct);
            },
          }, 'Apply') : null,
          liveInGroup.length > 0 ? h('button.btn.sm.rv-grp-undo', {
            type: 'button',
            onclick: (e) => {
              e.stopPropagation();
              undoMockLive(liveInGroup, false);
            },
          }, '↩ Undo Group (' + liveInGroup.length + ')') : null,
          h('button.btn.sm.ghost.rv-grp-skip', {
            type: 'button',
            onclick: (e) => {
              e.stopPropagation();
              mockDecideBatch(g.items, allSkipped ? 'open' : 'skipped', undefined, false);
            },
          }, allSkipped ? 'Skipped' : 'Skip'));

        const ctls = h('div.rv-group-ctls', null,
          makeMockStrength({ amount: gPct, compact: true, previewFn: (v) => v + '%', onCommit: (v, redraw) => setMockGroupPct(g, v, redraw) }),
          btns);

        const itemsEl = expanded ? h('div.rv-group-items', null, g.items.map(({ f: itemF, idx }) => renderMockRow(itemF, idx))) : null;
        list.append(h('div.rv-group' + (hasCur ? '.has-cur' : ''), null, head, ctls, itemsEl));
      });
    }
    const f = S.findings[cur], t = trackOf(f);
    const curGroup = groups.find((g) => g.items.some((x) => x.idx === cur)) || null;
    const det = h('div.rv-detail');
    if (confirm === 'scan') {
      det.append(h('div.rv-confirm', null, h('span', null, 'Save and scan again? The scan listens to every track and replaces the current findings list.'),
        h('button.btn.primary', { onclick: () => HX.runScan(true) }, 'Save and scan ', h('kbd', null, '⏎')), h('button.btn', { onclick: () => { confirm = null; render(); } }, 'Cancel')));
    }
    if (confirm === 'apply') {
      const n = count(['approved', 'changed']);
      det.append(h('div.rv-confirm', null, h('span', null, 'Write ' + n + ' approved fix' + (n > 1 ? 'es' : '') + ' to a new snapshot “' + nextSnap() + '”? ' + (HX.mcp.connected ? 'The engine switches to it; the original stays as the scan saved it.' : 'The original session is not touched.')),
        h('button.btn.primary', { onclick: apply }, 'Write snapshot ', h('kbd', null, '⏎')), h('button.btn', { onclick: () => { confirm = null; render(); } }, 'Cancel')));
    }
    if (confirm === 'open') {
      det.append(h('div.rv-confirm', null, h('span', null, 'Snapshot “' + S._lastSnap + '” written. Open it now?'),
        h('button.btn.primary', { onclick: openSnap }, 'Open snapshot'), h('button.btn', { onclick: () => { confirm = null; render(); } }, 'Stay here')));
    }
    det.append(h('h2', null, String(f.title || '').replace(/`([^`]*)`/g, '$1')),
      h('div.meta', null, h('span', null, 'Track ', h('b', null, t.name)), h('span', null, 'At ', h('b', null, barStr(f.at))), h('span', null, 'Check ', h('b', null, f.kind)), h('span', null, 'Severity ', h('b', null, f.sev)), h('span', null, 'Status ', h('b', null, f.status))),
      h('p', null, f.detail));
    const cv = h('canvas');
    det.append(cv);
    const ops = fixOps(f, f.fix.amount);
    const whatAmtEl = h('span.mono', { style: { color: 'var(--ai)' } }, fmtAmt(f));
    const fx = h('div.rv-fix', null,
      h('div.fx', null, h('span.label', null, 'Proposed fix'), h('span.what', null, f.fix.label + '  ', whatAmtEl), h('span.tool', null, ops.length ? 'via ' + f.fix.tool : 'made as new files → new snapshot')));
    const curPct = mockPctOf(f);
    const strRow = h('div.fx.rv-fx-strength', null,
      h('span.label', null, 'Strength'),
      makeMockStrength({
        amount: curPct, compact: false,
        previewFn: (v) => v + '% · ' + (Math.round((f.orig * v / 100) * 10) / 10) + ' ' + f.fix.unit,
        onCommit: (v, redraw) => setMockItemPct(f, v, cv, whatAmtEl, redraw),
      }),
      h('button.btn.sm.ghost', { type: 'button', onclick: () => { itemPct[f.id] = 100; f.fix.amount = f.orig; if (f.status === 'changed') f.status = 'approved'; render(); } }, 'Reset'));
    fx.append(strRow);
    if (curGroup && curGroup.approvableItems.length > 1) {
      const gPct = mockGroupPctOf(curGroup);
      const curLive = curGroup.items.filter((x) => mockIsLiveApplied(x.f));
      const curLiveTodo = curGroup.items.filter((x) => x.f.status !== 'skipped' && (!mockIsLiveApplied(x.f) || mockIsLiveDirty(x.f)));
      fx.append(h('div.fx.rv-fx-groupbar', null,
        h('span.label', null, 'Group (' + curGroup.total + ')'),
        h('button.btn.sm.primary', { type: 'button', onclick: () => mockDecideBatch(curGroup.approvableItems, 'approved', gPct, false) }, 'Approve all ' + curGroup.approvableItems.length + ' in ' + curGroup.title),
        curLiveTodo.length > 0 ? h('button.btn.sm.ai', { type: 'button', onclick: () => applyMockLive(curLiveTodo, gPct) }, 'Apply Group') : null,
        curLive.length > 0 ? h('button.btn.sm', { type: 'button', onclick: () => undoMockLive(curLive, false) }, '↩ Undo Group (' + curLive.length + ')') : null,
        h('button.btn.sm', { type: 'button', onclick: () => mockDecideBatch(curGroup.approvableItems, 'approved', gPct, true) }, 'Save snapshot…'),
        h('button.btn.sm', { type: 'button', onclick: () => mockDecideBatch(curGroup.items, 'skipped', undefined, false) }, 'Skip group')));
    }
    if (editing) {
      const num = h('span.mono', { style: { color: 'var(--tx0)', minWidth: '64px' } }, fmtAmt(f));
      const rng = h('input', { type: 'range', min: f.fix.min, max: f.fix.max, step: f.fix.step, value: f.fix.amount, oninput: (e) => { const wasB = f.ab === 'B'; if (wasB) setABsilent(f, 'A'); f.fix.amount = +e.target.value; if (f.orig) itemPct[f.id] = mockClampPct((f.fix.amount / f.orig) * 100); if (wasB) setABsilent(f, 'B'); num.textContent = fmtAmt(f); whatAmtEl.textContent = fmtAmt(f); drawEvidence(cv, f); } });
      fx.append(h('div.fx', null, h('span.label', null, 'Amount'), rng, num, h('button.btn.ghost', { onclick: () => { itemPct[f.id] = 100; f.fix.amount = f.orig; render(); } }, 'Reset'), h('span.tool', null, 'was ' + f.orig + ' ' + f.fix.unit)));
    }
    if (ops.length) fx.append(h('div.fx', null, h('span.tool', null, ops.map((o) => { const d = HX.describeOp(o); return d.text || (d.tool.replace(/_/g, ' ') + (d.args ? ' ' + Object.keys(d.args).map((k) => k + ' ' + d.args[k]).join(', ') : '')); }).join(' · '))));
    det.append(fx);
    const fLive = mockIsLiveApplied(f);
    const fDirty = mockIsLiveDirty(f);
    const rvActRow = h('div.rv-actions', null,
      h('div.seg', { 'data-info': 'A = as it is, B = with the fix · B' }, h('button.a' + (f.ab === 'A' ? '.on' : ''), { onclick: () => setAB(f, 'A') }, 'A  original'), h('button.b' + (f.ab === 'B' ? '.on' : ''), { onclick: () => setAB(f, 'B') }, 'B  fixed')),
      h('button.btn', { onclick: () => { HX.locate(Math.max(0, f.at - 8)); HX.play(); }, 'data-info': 'Play from two bars before · P' }, '▶  Play here ', h('kbd', null, 'P')),
      h('div.hx-bar-spacer', { 'aria-hidden': 'true' }),
      fLive ? h('span.pill.applied.rv-live-badge', { style: { color: 'var(--ok)', borderColor: 'var(--ok)' } }, '✓ Applied (' + mockLiveStrength(f) + '%)') : null,
      (fLive && fDirty) ? h('button.btn.primary.rv-live-update', { type: 'button', onclick: () => applyMockLive([f], mockPctOf(f)) }, '↻ Update Live') : null,
      fLive ? h('button.btn.rv-live-undo', { type: 'button', onclick: () => undoMockLive([f], false) }, '↩ Undo') : null,
      !fLive ? h('button.btn.ai.rv-live-apply', { type: 'button', onclick: () => applyMockLive([f], mockPctOf(f)) }, 'Apply Live') : null,
      h('button.btn.ai', {
        type: 'button',
        'data-info': 'Discuss this finding with the AI Assistant in the bottom bar and get tailored fix options',
        onclick: () => { if (HX.assistantAsk) HX.assistantAsk('Explain finding #' + (cur + 1) + ': ' + f.title); },
      }, '✦ Ask AI'),
      h('button.btn.primary', { onclick: () => decide('approved') }, 'Approve ', h('kbd', null, 'Y')),
      h('button.btn', { onclick: () => decide('skipped') }, 'Skip ', h('kbd', null, 'N')),
      h('button.btn' + (editing ? '.ai' : ''), { onclick: () => { editing = !editing; render(); } }, 'Change ', h('kbd', null, 'C')));
    det.append(rvActRow);
    det.append(h('div.label', { style: { marginTop: 'auto' } }, 'J / K  next / previous · Y approve · N skip · C change amount · B A/B · P play here'));
    root.append(h('div.rv-split', null, list, det));
    if (prevListScroll) list.scrollTop = prevListScroll;
    if (prevDetailScroll) det.scrollTop = prevDetailScroll;
    if (prevRootScroll) root.scrollTop = prevRootScroll;
    if (HX.bindToolbarOverflow) HX.bindToolbarOverflow(rvActRow, { keepFirst: 2, label: 'More' });
    requestAnimationFrame(() => drawEvidence(cv, f));
  }
  function setABsilent(f, ab) {
    if (ab === 'B') { f._ops = fixOps(f, f.fix.amount); f._ops.forEach((o) => HX.setLocal(o, o.after)); }
    else { (f._ops || []).forEach((o) => HX.setLocal(o, o.before)); f._ops = null; }
    f.ab = ab;
    HX.emit('preview');
  }
  function fmtAmt(f) { const a = f.fix.amount; return (a > 0 && f.fix.unit !== '%' && f.fix.param !== 'edge' && f.fix.param !== 'nudge' && f.fix.unit !== 'dBTP' ? '+' : '') + a + ' ' + f.fix.unit; }
  function ensureSnapshots() { if (!Array.isArray(S.session.snapshots)) S.session.snapshots = []; return S.session.snapshots; }
  function nextSnap() { return (S.session && S.session.name ? S.session.name : 'Session') + ' — HypnoMix ' + (ensureSnapshots().filter((s) => /hypnomix/i.test(s.name)).length + 1); }

  function apply() {
    leave(S.findings[cur]);
    const name = nextSnap();
    const todo = S.findings.filter((f) => f.status === 'approved' || f.status === 'changed');
    S._pendingOps = todo.flatMap((f) => fixOps(f, f.fix.amount));
    ensureSnapshots().push({ name, when: 'just now', fixes: todo.length });
    S._lastSnap = name;
    todo.forEach((f) => (f.status = 'applied'));
    HX.log('mock', 'HypnoMix apply → snapshot "' + name + '" (' + todo.length + ' fixes, ' + S._pendingOps.length + ' engine edits, the rest via the bridge)' + (HX.mcp.connected ? ' · engine edits + session_save' : ''));
    HX.emit('review', { what: 'applied' });
    if (HX.mcp.connected) return writeLive(name);
    confirm = 'open';
    HX.emit('snapshots'); HX.emit('findings'); render();
  }
  /* Connected: the engine edits go in as one undo step, then session_save writes the new snapshot and
     switches to it, so the original file is left exactly as the scan saved it. HypnoMix CLI fixes (comp
     edges, tuning, stack nudges, dehiss) need hypnomix-bridge.sh and are not sent from here yet. */
  async function writeLive(name) {
    confirm = null; render();
    try {
      const snaps = ensureSnapshots();
      await HX.commit('Review fixes → ' + name, S._pendingOps || [], 'review');
      await HX.mcp.call('session_save', { snapshotName: name, switchToSnapshot: true });
      snaps.forEach((s) => (s.current = false));
      const sn = snaps.find((s) => s.name === name); if (sn) { sn.current = true; sn.when = 'current'; }
      const snEl = HX.$('#sessionName'); if (snEl) snEl.textContent = name;
      HX.toast('Wrote and opened ' + name);
    } catch (e) { HX.toast('Snapshot not written: ' + e.message, 4000); }
    HX.emit('snapshots'); render();
  }
  function openSnap() {
    // opening the snapshot = the session now carries the fixes; record it as one undoable step
    const snaps = ensureSnapshots();
    HX.commit('Open snapshot ' + S._lastSnap, S._pendingOps || [], 'review');
    snaps.forEach((s) => (s.current = false));
    const sn = snaps.find((s) => s.name === S._lastSnap); if (sn) { sn.current = true; sn.when = 'current'; }
    const snEl = HX.$('#sessionName'); if (snEl) snEl.textContent = S._lastSnap;
    confirm = null; HX.emit('snapshots'); render();
    HX.toast('Opened ' + S._lastSnap);
  }

  /* ── evidence plots (generated from the finding's seed; A vs B) ── */
  function drawEvidence(cv, f) {
    if (!cv.isConnected) return;
    const w = cv.clientWidth, hh = cv.clientHeight, ctx = HX.fitCanvas(cv, w, hh);
    const C = { g: HX.css('--grid2'), t3: HX.css('--tx3'), t1: HX.css('--tx1'), ai: HX.css('--ai'), acc: HX.css('--acc'), bad: HX.css('--bad'), ok: HX.css('--ok') };
    const B = f.ab === 'B', rnd = HX.rng(HX.hash(f.id)), a = f.fix.amount;
    const pad = 28, pw = w - pad - 8, ph = hh - 26;
    ctx.clearRect(0, 0, w, hh);
    ctx.font = '9.5px ' + HX.css('--mono'); ctx.fillStyle = C.t3; ctx.strokeStyle = C.g; ctx.lineWidth = 1;
    const yAt = (v, lo, hi) => 8 + (1 - (v - lo) / (hi - lo)) * ph;
    const axis = (lo, hi, ticks, unit) => ticks.forEach((v) => { const y = Math.round(yAt(v, lo, hi)) + 0.5; ctx.beginPath(); ctx.moveTo(pad, y); ctx.lineTo(w - 8, y); ctx.stroke(); ctx.fillText(v + (unit || ''), 2, y + 3); });
    const line = (pts, col, lw, dash) => { ctx.beginPath(); pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.strokeStyle = col; ctx.lineWidth = lw || 1.5; ctx.setLineDash(dash || []); ctx.stroke(); ctx.setLineDash([]); };
    const label = (txt, col, x, y) => { ctx.fillStyle = col; ctx.fillText(txt, x, y); };
    const fixCol = B ? C.ai : C.t1;
    const foot = (txt) => label(txt, C.t3, pad, hh - 6);

    if (f.ev === 'level' || f.ev === 'harmony') {
      const lo = -30, hi = -10; axis(lo, hi, [-12, -18, -24], '');
      const bars = f.ev === 'level' ? [9, 104] : [25, 40];
      const n = bars[1] - bars[0] + 1, X = (i) => pad + (i / (n - 1)) * pw;
      const lead = [], other = [];
      for (let i = 0; i < n; i++) {
        const bar = bars[0] + i;
        let v = -17 + Math.sin(i * 0.7) * 0.8 + (rnd() - 0.5) * 1.2;
        if (f.ev === 'level' && bar >= 49 && bar <= 56) v -= B ? 2.8 - a : 2.8;
        lead.push([X(i), yAt(v, lo, hi)]);
        if (f.ev === 'harmony') { let hv = v + 0.9 + (rnd() - 0.5) * 0.8; if (B) hv += a; other.push([X(i), yAt(hv, lo, hi)]); }
      }
      if (f.ev === 'level') { ctx.fillStyle = 'rgba(128,128,128,.12)'; ctx.fillRect(pad, yAt(-16, lo, hi), pw, yAt(-18, lo, hi) - yAt(-16, lo, hi)); ctx.fillStyle = C.ai; ctx.globalAlpha = 0.08; ctx.fillRect(X(40), 8, X(47) - X(40), ph); ctx.globalAlpha = 1; }
      line(lead, f.ev === 'level' ? fixCol : C.t1, 1.6);
      if (other.length) { line(other, fixCol, 1.6); line(lead.map(([x, y]) => [x, y + (1.5 / 20) * ph]), C.t3, 1, [3, 3]); label('Harmony 1', fixCol, w - 70, 18); label('lead', C.t1, w - 70, 30); label('−1.5 dB under lead', C.t3, w - 120, 42); }
      foot(f.ev === 'level' ? 'short-term level of the lead, bars 9–104 · band = song median ±1 dB' : 'short-term level, bars 25–40');
    } else if (f.ev === 'pitch') {
      const lo = -50, hi = 30; axis(lo, hi, [20, 0, -20, -40], 'c');
      ctx.fillStyle = 'rgba(128,128,128,.10)'; ctx.fillRect(pad, yAt(20, lo, hi), pw, yAt(-20, lo, hi) - yAt(20, lo, hi));
      const pts = []; const target = B ? -28 * (1 - a / 100) : -28;
      for (let i = 0; i <= 120; i++) { const x = pad + (i / 120) * pw; let c; if (i < 18) c = -45 + i * 1.0; else c = (i < 30 ? HX.lerp(-27, target, (i - 18) / 12) : target) + Math.sin(i * 0.5) * 6 + (rnd() - 0.5) * 2; if (i < 18) c = c; pts.push([x, yAt(c, lo, hi)]); }
      line(pts, fixCol, 1.6);
      label('A4 (chord tone of Am)', C.t3, pad + 4, yAt(0, lo, hi) - 4);
      foot('pitch in cents vs A4 · scoop kept · only the held part moves (' + (B ? Math.round(28 * a / 100) + ' c' : 'none') + ')');
    } else if (f.ev === 'spectrum' || f.ev === 'floor') {
      const lo = -72, hi = -6; axis(lo, hi, [-18, -36, -54], '');
      const fx = (x) => 20 * Math.pow(1000, (x - pad) / pw);
      const curve = (fn) => { const p = []; for (let x = pad; x <= w - 8; x += 2) p.push([x, yAt(fn(fx(x)), lo, hi)]); return p; };
      if (f.kind === 'mask') {
        const kick = (fr) => -20 - Math.pow(Math.log2(fr / 60), 2) * 6 - Math.max(0, Math.log2(fr / 200)) * 6;
        const bass = (fr) => -18 - Math.pow(Math.log2(fr / 80), 2) * 4 - Math.max(0, Math.log2(fr / 300)) * 9 - (B ? a * Math.exp(-Math.pow(Math.log2(fr / 72), 2) * 3) : 0);
        const x0 = pad + (Math.log10(60 / 20) / 3) * pw, x1 = pad + (Math.log10(90 / 20) / 3) * pw;
        ctx.fillStyle = C.bad; ctx.globalAlpha = B ? 0.05 : 0.12; ctx.fillRect(x0, 8, x1 - x0, ph); ctx.globalAlpha = 1;
        line(curve(kick), C.t1, 1.4); line(curve(bass), fixCol, 1.6);
        label('kick', C.t1, w - 60, 18); label('bass (on kick hits)', fixCol, w - 120, 30);
        foot('20 Hz – 20 kHz · shaded: 60–90 Hz overlap');
      } else if (f.kind === 'res') {
        const keys = (fr) => -24 - Math.abs(Math.log2(fr / 400)) * 5 + 9 * Math.exp(-Math.pow(Math.log2(fr / 3100) * 6, 2)) + (B ? a * Math.exp(-Math.pow(Math.log2(fr / 3100) * 3, 2)) : 0);
        const vox = (fr) => -30 - Math.abs(Math.log2(fr / 2500)) * 6;
        line(curve(vox), C.t3, 1, [3, 3]); line(curve(keys), fixCol, 1.6);
        label('keys', fixCol, w - 60, 18); label('lead presence', C.t3, w - 90, 30);
        foot('20 Hz – 20 kHz · narrow ring at 3.1 kHz');
      } else {
        const floor = (fr) => -58 - Math.log2(fr / 1000) * 1.5 - (B ? a : 0) + (rnd() - 0.5) * 1.5;
        line(curve(floor), fixCol, 1.4);
        ctx.strokeStyle = C.t3; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(pad, yAt(-62, lo, hi)); ctx.lineTo(w - 8, yAt(-62, lo, hi)); ctx.stroke(); ctx.setLineDash([]);
        label('audible threshold in the intro', C.t3, pad + 4, yAt(-62, lo, hi) - 4);
        foot('noise floor spectrum, bars 1–8 (gaps between strums)');
      }
    } else if (f.ev === 'timing') {
      const lo = -20, hi = 50; axis(lo, hi, [40, 20, 0], ' ms');
      const n = 9, X = (i) => pad + 20 + (i / (n - 1)) * (pw - 40);
      for (let i = 0; i < n; i++) {
        const late = [38, 42, 35, 6, 40, 31, 4, 44, 8][i];
        const v = B && late > 20 ? late - a : late;
        ctx.fillStyle = late > 20 ? fixCol : C.t3;
        ctx.beginPath(); ctx.arc(X(i), yAt(v, lo, hi), 3.5, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = C.t3; ctx.fillText('p' + (i + 1), X(i) - 6, hh - 18 + 0);
      }
      ctx.strokeStyle = C.ok; ctx.beginPath(); ctx.moveTo(pad, yAt(0, lo, hi)); ctx.lineTo(w - 8, yAt(0, lo, hi)); ctx.stroke();
      label('group mean onset', C.ok, w - 110, yAt(0, lo, hi) - 4);
      foot('Harmony 2 onset vs stack mean, per phrase · nudges halfway, never onto the lead');
    } else if (f.ev === 'edge') {
      const lo = -1, hi = 1, mid = yAt(0, lo, hi);
      ctx.strokeStyle = C.g; ctx.beginPath(); ctx.moveTo(pad, mid); ctx.lineTo(w - 8, mid); ctx.stroke();
      const on = pad + pw * 0.3, edge = on + (B ? 14 - a : 14) * (pw / 120);
      ctx.fillStyle = C.t1;
      for (let x = pad; x < w - 8; x++) { const t = x - on; let amp = 0; if (t > 0) amp = t < 40 ? 0.25 * (0.6 + rnd() * 0.4) : Math.min(0.9, 0.25 + (t - 40) / 60) * (0.7 + rnd() * 0.3); const cut = x < edge ? 0.12 : 1; ctx.globalAlpha = x < edge ? 0.35 : 1; const hgt = amp * cut * (ph / 2); ctx.fillRect(x, mid - hgt, 1, hgt * 2 || 1); }
      ctx.globalAlpha = 1;
      ctx.fillStyle = fixCol; ctx.fillRect(Math.round(edge), 8, 1.5, ph);
      label('clip start + fade', fixCol, edge + 4, 18);
      ctx.fillStyle = C.bad; ctx.fillRect(Math.round(on), 8, 1, ph); label('“s” onset', C.bad, on - 50, 30);
      foot('120 ms around bar 33 · the edge moves on your comp; nothing is re-rendered');
    } else if (f.ev === 'peak') {
      const lo = -4, hi = 2; axis(lo, hi, [1, 0, -1, -2, -3], '');
      ctx.strokeStyle = C.bad; ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.moveTo(pad, yAt(-1, lo, hi)); ctx.lineTo(w - 8, yAt(-1, lo, hi)); ctx.stroke(); ctx.setLineDash([]);
      const pts = []; const off = B ? (a - -0.3) : 0;
      for (let i = 0; i <= 160; i++) { const v = -2.2 + Math.abs(Math.sin(i * 0.21)) * 1.6 + (i > 60 && i < 120 ? 1.3 : 0) + (rnd() - 0.5) * 0.4 + off; pts.push([pad + (i / 160) * pw, yAt(Math.min(1.9, v), lo, hi)]); }
      line(pts, fixCol, 1.4);
      label('−1 dBTP', C.bad, w - 52, yAt(-1, lo, hi) - 4);
      foot('true peak of the AAC 256k decode, bars 73–104');
    }
    label(B ? 'B · with fix' : 'A · original', B ? C.ai : C.t3, w - 80, hh - 6);
  }

  /* keys while the Review view is up */
  document.addEventListener('keydown', (e) => {
    if (S.ui.view !== 'review' || e.metaKey || e.ctrlKey || e.altKey) return;
    if (HX.modalOpen() || (HX.noEngineScreen && HX.noEngineScreen()) || e.repeat) return;   // dead behind a dialog, the shortcuts list, the engine panel or the no-engine screen
    const el = document.activeElement;
    if (el && (/INPUT|TEXTAREA|SELECT/.test(el.tagName) || el.isContentEditable)) return;
    if (real()) return RR.key(e);
    const k = e.key.toLowerCase();
    if (e.key === 'Enter' && confirm === 'scan') { e.preventDefault(); return HX.runScan(true); }
    if (e.key === 'Enter' && confirm === 'apply') { e.preventDefault(); return apply(); }
    if (e.key === 'Escape' && confirm) { confirm = null; return render(); }
    if (!S.findings.length) { if (k === 'j' || k === 'k') { e.preventDefault(); e.stopImmediatePropagation(); } return; }
    const map = { a: () => decide('approved'), s: () => decide('skipped'), j: () => select(cur + 1), arrowdown: () => select(cur + 1), k: () => select(cur - 1), arrowup: () => select(cur - 1), y: () => decide('approved'), n: () => decide('skipped'), c: () => { editing = !editing; render(); }, b: () => setAB(S.findings[cur], S.findings[cur].ab === 'A' ? 'B' : 'A'), p: () => { const f = S.findings[cur]; HX.locate(Math.max(0, f.at - 8)); HX.play(); } };
    if (map[k]) { e.preventDefault(); e.stopImmediatePropagation(); map[k](); }
  }, true);

  HX.on('findings', () => { mockReviewDirty = true; const b = HX.$('#reviewBadge'); if (b) b.textContent = S.findings.filter((f) => f.status === 'open').length || ''; });
  HX.on('view', (v) => {
    if (real()) { if (v === 'review') RR.refresh(true); else RR.leave(); return; }
    if (v !== 'review' && S.findings[cur]) leave(S.findings[cur]);
    if (v === 'review' && (mockReviewDirty || !root || !root.childElementCount)) render();
  });
  HX.on('session', () => { cur = 0; confirm = null; openGroups = {}; groupPct = {}; itemPct = {}; mockItemOverrides = {}; mockLiveApplied = {}; mockSnapSaved = false; mockReviewDirty = true; if (real()) RR.refresh(true); else { RR.reset(); if (S.ui.view === 'review') render(); } });
  HX.on('theme', () => { mockReviewDirty = true; if (S.ui.view === 'review') render(); });
  HX.on('review-layout', () => {
    mockReviewDirty = true;
    if (S.ui.view === 'review') {
      root = root || HX.$('#viewReview');
      if (real()) RR.render(root);
      else render();
    }
  });
  HX.reviewSelect = (i) => (real() ? RR.select(i) : select(i));
  HX.reviewApi = {
    getFindings: () => (S.findings || []),
    select: (i) => { if (!S.findings || !S.findings[i]) return null; select(i); return S.findings[i]; },
    decide: (i, st) => {
      if (!S.findings || !S.findings[i]) return null;
      select(i);
      decide(st);
      return S.findings[i];
    },
    approveHigh: () => {
      let n = 0;
      (S.findings || []).forEach((f) => { if (f.sev === 'high' && f.status === 'open') { f.status = 'approved'; n++; } });
      HX.emit('findings'); render();
      return n;
    },
    applyApproved: () => {
      const n = count(['approved', 'changed']);
      if (n > 0) apply();
      return n;
    },
    applyLive: (ids, strength) => (real() ? (HX.realReview && HX.realReview.applyLive ? HX.realReview.applyLive(ids, strength) : null) : applyMockLive(ids || S.findings.filter((f) => f.status === 'approved' || f.status === 'changed'), strength)),
    undoLive: (ids, all) => (real() ? (HX.realReview && HX.realReview.undoLive ? HX.realReview.undoLive(ids, all) : null) : undoMockLive(ids, all)),
    toggleAB: (i) => {
      if (!S.findings || !S.findings[i]) return null;
      select(i);
      const f = S.findings[i];
      setAB(f, f.ab === 'B' ? 'A' : 'B');
      return f.ab;
    },
  };
  const RR = HX.realReview;
})();
