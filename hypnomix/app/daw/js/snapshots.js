/* Hypnomix · Snapshots: list (session_list_snapshots), New snapshot (session_quick_snapshot),
   and switching snapshots through the app's open path (respecting the unsaved save contract). */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S;

  function joinSnapPath(folder, name) {
    if (!folder || typeof folder !== 'string') return '';
    const clean = folder.replace(/[\\/]+$/, '');
    const sep = (clean.includes('\\') || /^[A-Za-z]:/.test(clean)) ? '\\' : '/';
    return clean + sep + name + '.ardour';
  }

  function normSnap(raw, folder) {
    if (!raw || (typeof raw !== 'string' && typeof raw !== 'object')) return null;   /* a null or odd entry in the engine's list */
    if (typeof raw === 'string') {
      const name = raw.replace(/\.ardour$/i, '');
      return { name, file: joinSnapPath(folder, name), current: false, when: '' };
    }
    const file = typeof (raw.file || raw.path) === 'string' ? (raw.file || raw.path) : '';
    const base = file ? file.split(/[\\/]/).pop().replace(/\.ardour$/i, '') : '';
    const name = (typeof raw.name === 'string' && raw.name) || base || 'Snapshot';
    const current = !!(raw.open || raw.current);
    const when = raw.when || (current ? 'current' : '');
    return {
      name,
      file: file || joinSnapPath(folder, name),
      current,
      when,
    };
  }

  HX.refreshSnapshots = async function () {
    if (!S.session) return [];
    if (!HX.mcp.connected) {
      HX.emit('snapshots');
      return S.session.snapshots || [];
    }
    const sess = S.session;
    const r = await HX.mcp.listSnapshots();
    /* another session opened (or this one closed) while the engine answered: its list is not this session's */
    if (S.session !== sess || !S.session) return (S.session && S.session.snapshots) || [];
    const folder = (r && typeof r.folder === 'string') ? r.folder : HX.songParts.folder();
    sess.folder = folder;
    const list = (r && Array.isArray(r.snapshots)) ? r.snapshots.map((s) => normSnap(s, folder)).filter(Boolean) : [];
    if (list.length && !list.some((s) => s.current) && S.session.name) {
      const cur = list.find((s) => s.name === S.session.name);
      if (cur) { cur.current = true; if (!cur.when) cur.when = 'current'; }
    }
    sess.snapshots = list;
    HX.emit('snapshots');
    return list;
  };

  HX.newSnapshot = async function () {
    if (!S.session) return false;
    if (HX.mcp.connected) {
      try {
        await HX.mcp.quickSnapshot(false);
        await HX.refreshSnapshots().catch(() => {});
        HX.toast('Saved a new snapshot');
        return true;
      } catch (e) {
        const msg = (e && e.message) || String(e);
        HX.toast('Could not save snapshot: ' + msg, 5000);
        HX.log('err', 'snapshot · ' + msg);
        return false;
      }
    }
    const r = HX.mockCall ? HX.mockCall('session_quick_snapshot', { switchToSnapshot: false }) : null;
    HX.log('mock', 'session_quick_snapshot {"switchToSnapshot":false}');
    HX.emit('snapshots');
    HX.toast('Saved snapshot ' + ((r && r.snapshotName) || '') + ' (demo)');
    return true;
  };

  /* The engine goes away and comes back on purpose: no "engine stopped" screen, no polls, and the meter stream is closed
     before the restart. endReopen starts the polls and the stream again, also when nothing was reopened. */
  function beginReopen() {
    HX.reopening = true;
    if (HX.liveEngine && typeof HX.liveEngine.holdStream === 'function') HX.liveEngine.holdStream();
  }
  function endReopen() {
    HX.reopening = false;
    if (HX.liveEngine && typeof HX.liveEngine.resume === 'function') HX.liveEngine.resume();
  }

  /* one switch at a time: a second click while the first is asking or reopening would open two sessions */
  let switching = false;
  HX.switchSnapshot = async function (snap) {
    if (!S.session || !snap) return false;
    if (snap.current) {
      HX.toast('Already on ' + snap.name);
      return false;
    }
    if (switching) return false;
    switching = true;
    try { return await switchTo(snap); } finally { switching = false; }
  };
  async function switchTo(snap) {
    if (HX.mcp.connected && HX.api && HX.api.inApp) {
      const path = snap.file || joinSnapPath(HX.songParts.folder(), snap.name);
      if (!path) {
        HX.toast('Cannot open snapshot: path is unknown', 5000);
        return false;
      }
      try {
        const st = await HX.guardedPost(
          '/api/daw/open',
          { path },
          'Switching to snapshot “' + snap.name + '” closes ' + S.session.name + '.',
          { before: beginReopen }
        );
        if (st == null) return false;   /* cancelled at Save / Don't save / Cancel */
        if (!st.connected) throw new Error(st.error || ('the engine is ' + st.state));
        HX.mcp.disconnect();
        HX.engineLost = false;
        HX.userMock = false;
        await HX.connectEngine();
        HX.toast('Opened snapshot ' + snap.name);
        return true;
      } catch (e) {
        const msg = (e && e.message) || String(e);
        HX.toast('Could not open snapshot: ' + msg, 6000);
        HX.log('err', 'snapshot open · ' + msg);
        return false;
      } finally {
        if (HX.reopening) endReopen();
      }
    }
    /* demo or offline mode */
    const sess = S.session;
    if (HX.hasUnsaved && HX.hasUnsaved()) {
      const g = await HX.askUnsaved('Switching to snapshot “' + snap.name + '” closes ' + sess.name + '.');
      if (!g) return false;
      if (g.save && HX.saveSession && !(await HX.saveSession())) return false;
      if (g.discard) HX.dirty = false;
    }
    if (S.session !== sess || !S.session) return false;   /* the session changed while the question was open */
    (S.session.snapshots || []).forEach((s) => {
      s.current = (s.name === snap.name);
      if (s.current) s.when = 'current';
    });
    if (HX.tv) HX.tv.save();                       /* the track heights follow the rename: kept under the old name, then the new */
    S.session.name = snap.name;
    if (HX.tv) HX.tv.save();
    HX.emit('snapshots');
    HX.emit('session');
    HX.toast('Switched to ' + snap.name + (HX.mcp.connected ? '' : ' (demo)'));
    return true;
  }

  /* Time Travel visual version history client bridge. In the app every answer comes from the app: when it fails,
     the failure is what the person sees. The browser-stored practice timeline is for the page on its own, and for the demo
     song: that one has no folder, so the app has nothing to list and would only refuse. */
  const TT_STORE_PREFIX = 'hx.timeTravel.v1:';

  function ttSessionDir() {
    const sess = S && S.session;
    const raw = (sess && (sess.dir || sess.folder || sess.path)) || (HX.userMock ? '' : HX.engineSessionPath) || '';   /* the demo song is not the project that was open before it */
    return raw ? String(raw).trim() : '';
  }

  function ttStorageKey() {
    const sess = S && S.session;
    return TT_STORE_PREFIX + String((sess && (sess.path || sess.folder || sess.id || sess.name)) || 'default');
  }

  function ttFmt12h(tsMs) {
    try {
      const d = new Date(Number(tsMs) || Date.now());
      let hr = d.getHours();
      const mn = String(d.getMinutes()).padStart(2, '0');
      const ampm = hr >= 12 ? 'PM' : 'AM';
      hr = hr % 12 || 12;
      return hr + ':' + mn + ' ' + ampm;
    } catch (_) {
      return '';
    }
  }

  function loadDemoTimeline() {
    try {
      const raw = window.localStorage && window.localStorage.getItem(ttStorageKey());
      const parsed = raw ? JSON.parse(raw) : null;
      if (parsed && Array.isArray(parsed.snapshots)) return parsed;
    } catch (_) {}
    const nowSec = Date.now() / 1000;
    return {
      active_id: 'tt_demo_init',
      snapshots: [
        {
          id: 'tt_demo_init',
          timestamp: nowSec,
          timestamp_12h: ttFmt12h(nowSec * 1000),
          trigger: 'manual',
          summary: 'Initial Human Take',
          human_edits_count: 0,
          parent_id: null,
          preview_relpath: null,
          is_branch: false,
          branch_name: null,
        },
      ],
    };
  }

  function saveDemoTimeline(data) {
    try {
      if (window.localStorage) {
        window.localStorage.setItem(ttStorageKey(), JSON.stringify(data));
      }
    } catch (_) {}
  }

  function isLive() {
    return !!(HX.api && HX.api.inApp);
  }

  /* Is there a project to ask the app about? Not for the demo song and not before any song is open. An opened project
     whose folder this page does not know is still the app's to answer for. */
  function usesApp() {
    if (!isLive()) return false;
    return !!ttSessionDir() || !!(S && S.session && !HX.userMock);
  }

  /* A song that was never saved has no folder to keep a history in: the app answers `session_unsaved`. That is a next step
     for the person, not a fault, and no parameter name of the API may reach the screen. */
  const TT_UNSAVED_VIEW = 'Save your song first to track live Time Travel milestones — Practice Preview snapshots are available below.';
  const TT_UNSAVED_SAVE = 'Save your song first to capture a live Time Travel milestone.';

  function isUnsavedAnswer(body, error) {
    return !!(body && body.code === 'session_unsaved') || (!ttSessionDir() && /session_dir/.test(String(error || '')));
  }

  /* The practice timeline's own snapshots stay in this browser, also while an unsaved song is open in the app */
  function isPracticeId(id) {
    return String(id || '').indexOf('tt_demo_') === 0;
  }

  /* Ask the app. Resolves to its answer, or to { ok: false, error } when it refused or could not be reached:
     never throws, and never stands in a made-up answer. */
  async function ttCall(what, ask) {
    let body = null;
    let error = '';
    try {
      body = await ask();
      if (body && body.ok) return body;
      error = (body && body.error) || 'the app gave no usable answer';
    } catch (e) {
      body = (e && e.body) || null;
      error = (e && e.message) || String(e);
    }
    if (isUnsavedAnswer(body, error)) return { ok: false, code: 'session_unsaved', unsaved: true, error: TT_UNSAVED_SAVE };
    if (typeof HX.log === 'function') HX.log('err', 'timetravel ' + what + ' · ' + error);
    return Object.assign({}, body, { ok: false, error: error });
  }

  /* the app closed and opened the engine's session: connect to it again, like switching a snapshot does */
  async function ttReconnect() {
    if (typeof HX.connectEngine !== 'function') return;
    HX.mcp.disconnect();
    HX.engineLost = false;
    HX.userMock = false;
    await HX.connectEngine();
  }

  async function ttList() {
    let unsaved = false;
    if (usesApp()) {
      const dir = ttSessionDir();
      if (!dir) {
        unsaved = true;
      } else {
        const res = await ttCall('list', () => HX.api.get('/api/daw/timetravel/list?session_dir=' + encodeURIComponent(dir)));
        unsaved = !!res.unsaved;
        if (!res.ok && !unsaved) return Object.assign(res, { snapshots: [], count: 0, active_id: null });
        if (!unsaved) {
          if (!Array.isArray(res.snapshots)) res.snapshots = [];
          HX.emit('timetravel', res);
          return res;
        }
      }
    }
    const demo = loadDemoTimeline();
    const out = {
      ok: true,
      active_id: demo.active_id,
      snapshots: demo.snapshots.slice().reverse(),
      count: demo.snapshots.length,
      demo: true,
    };
    if (unsaved) Object.assign(out, { unsaved: true, notice: TT_UNSAVED_VIEW });
    HX.emit('timetravel', out);
    return out;
  }

  async function ttCreateSnapshot(trigger, summary, humanEditsCount, previewWavPath, extra) {
    const trig = String(trigger || 'manual');
    const sum = String(summary || 'Session Snapshot');
    const editsRaw = Math.floor(Number(humanEditsCount));
    const edits = Number.isFinite(editsRaw) ? Math.max(0, editsRaw) : 0;
    if (usesApp()) {
      const dir = ttSessionDir();
      if (!dir) return { ok: false, code: 'session_unsaved', unsaved: true, error: TT_UNSAVED_SAVE };
      const payload = Object.assign({
        session_dir: dir,
        trigger: trig,
        summary: sum,
        human_edits_count: edits,
        preview_wav_path: previewWavPath || null,
      }, extra || {});
      const res = await ttCall('snapshot', () => HX.api.post('/api/daw/timetravel/snapshot', payload));
      if (res.ok) HX.emit('timetravel', res);
      return res;
    }
    const demo = loadDemoTimeline();
    const nowSec = Date.now() / 1000;
    const id = 'tt_demo_' + Date.now() + '_' + Math.floor(Math.random() * 10000);
    const rec = {
      id: id,
      timestamp: nowSec,
      timestamp_12h: ttFmt12h(nowSec * 1000),
      trigger: trig,
      summary: sum,
      human_edits_count: edits,
      parent_id: (extra && extra.parent_id) || demo.active_id || null,
      preview_relpath: previewWavPath ? String(previewWavPath) : null,
      is_branch: !!(extra && extra.is_branch),
      branch_name: (extra && extra.branch_name) || null,
    };
    demo.snapshots.push(rec);
    demo.active_id = id;
    saveDemoTimeline(demo);
    const out = { ok: true, snapshot: rec, active_id: id, count: demo.snapshots.length, demo: true };
    HX.emit('timetravel', out);
    return out;
  }

  function practiceRestore(snapshotId) {
    const demo = loadDemoTimeline();
    const target = demo.snapshots.find((s) => s.id === snapshotId);
    if (!target) return { ok: false, error: 'Snapshot not found' };
    const nowSec = Date.now() / 1000;
    const said = String(target.summary || ''), head = 'Auto-backup before restoring ';     // a backup of a backup names the song's version once
    const backup = {
      id: 'tt_demo_bak_' + Date.now(),
      timestamp: nowSec,
      timestamp_12h: ttFmt12h(nowSec * 1000),
      trigger: 'pre_restore_backup',
      summary: head + (!said.startsWith(head) ? "'" + said + "'" : (said.startsWith(head + "'") ? 'the backup made before ' : '') + said.slice(head.length)),
      human_edits_count: 0,
      parent_id: demo.active_id,
      preview_relpath: null,
      is_branch: false,
      branch_name: null,
    };
    demo.snapshots.push(backup);
    demo.active_id = target.id;
    saveDemoTimeline(demo);
    const out = { ok: true, restored: target, backup_snapshot: backup, active_id: target.id, demo: true };
    HX.emit('timetravel', out);
    HX.toast('Practice Preview: the timeline is back at "' + target.summary + '". The song itself does not change.', 3600);
    return out;
  }

  async function ttRestore(snapshotId) {
    if (!snapshotId) return { ok: false, error: 'snapshot_id is required' };
    if (isPracticeId(snapshotId)) return practiceRestore(snapshotId);
    if (usesApp()) {
      const dir = ttSessionDir();
      if (!dir) {
        HX.toast('Could not restore: ' + TT_UNSAVED_SAVE, 6000);
        return { ok: false, code: 'session_unsaved', unsaved: true, error: TT_UNSAVED_SAVE };
      }
      const wasConnected = !!HX.mcp.connected;
      if (wasConnected) beginReopen();
      let res;
      try {
        res = await ttCall('restore', () => HX.api.post('/api/daw/timetravel/restore', {
          session_dir: dir,
          snapshot_id: String(snapshotId),
        }));
        /* also after a version that would not open: the engine was started again on the old one */
        if (wasConnected && (res.ok || res.code === 'engine_open_failed')) {
          try { await ttReconnect(); } catch (e) {
            if (typeof HX.log === 'function') HX.log('err', 'timetravel reconnect · ' + ((e && e.message) || e));
            if (res.ok) res.engine_error = (e && e.message) || String(e);
          }
        }
      } finally {
        if (wasConnected) endReopen();
      }
      if (!res.ok) {
        HX.toast('Could not restore: ' + res.error, 6000);
        return res;
      }
      if (typeof HX.refreshSnapshots === 'function') await HX.refreshSnapshots().catch(() => {});
      HX.emit('timetravel', res);
      if (res.engine_error) HX.toast('The version was restored, but it is not open yet: ' + res.engine_error, 6000);
      else HX.toast('Restored snapshot (current mix auto-backed up first)', 3200);
      return res;
    }
    return practiceRestore(snapshotId);
  }

  function practiceBranch(snapshotId, cleanName) {
    const demo = loadDemoTimeline();
    const target = demo.snapshots.find((s) => s.id === snapshotId);
    if (!target) return { ok: false, error: 'Snapshot not found' };
    const nowSec = Date.now() / 1000;
    const rec = {
      id: 'tt_demo_br_' + Date.now(),
      timestamp: nowSec,
      timestamp_12h: ttFmt12h(nowSec * 1000),
      trigger: 'branch',
      summary: "Branch '" + cleanName + "' from " + target.summary,
      human_edits_count: 0,
      parent_id: snapshotId,
      preview_relpath: target.preview_relpath || null,
      is_branch: true,
      branch_name: cleanName,
    };
    demo.snapshots.push(rec);   /* a branch is made, not opened: the active version stays the same */
    saveDemoTimeline(demo);
    const out = { ok: true, branch: rec, branch_name: cleanName, parent_id: snapshotId, active_id: demo.active_id, demo: true };
    HX.emit('timetravel', out);
    HX.toast('Practice Preview: added the branch "' + cleanName + '" to this timeline. No project was made.', 3600);
    return out;
  }

  async function ttBranch(snapshotId, newName) {
    const cleanName = String(newName || '').trim();
    if (!snapshotId || !cleanName) return { ok: false, error: 'snapshot_id and new_name are required' };
    if (isPracticeId(snapshotId)) return practiceBranch(snapshotId, cleanName);
    if (usesApp()) {
      const dir = ttSessionDir();
      if (!dir) {
        HX.toast('Could not make the new version: ' + TT_UNSAVED_SAVE, 6000);
        return { ok: false, code: 'session_unsaved', unsaved: true, error: TT_UNSAVED_SAVE };
      }
      const res = await ttCall('branch', () => HX.api.post('/api/daw/timetravel/branch', {
        session_dir: dir,
        snapshot_id: String(snapshotId),
        new_name: cleanName,
      }));
      if (!res.ok) {
        HX.toast('Could not make the new version: ' + res.error, 6000);
        return res;
      }
      if (typeof HX.refreshSnapshots === 'function') await HX.refreshSnapshots().catch(() => {});
      HX.emit('timetravel', res);
      const branchName = res.branch_name || cleanName;
      const branchFile = res.branch_path || joinSnapPath(ttSessionDir(), branchName);
      if (branchFile && typeof HX.switchSnapshot === 'function') {
        HX.toast(
          'Saved branch "' + branchName + '.ardour" next to your song.',
          7000,
          {
            action: {
              label: 'Open Branch',
              onClick: () => HX.switchSnapshot({ name: branchName, file: branchFile, current: false }),
            },
          }
        );
      } else {
        HX.toast('Saved branch "' + branchName + '.ardour" next to your song — open it anytime from File → Open or Snapshots.', 6000);
      }
      return res;
    }
    return practiceBranch(snapshotId, cleanName);
  }

  function ttPreviewUrl(snap) {
    if (!snap || !snap.preview_relpath || !usesApp() || isPracticeId(snap.id)) return '';
    return '/api/daw/timetravel/preview?session_dir=' + encodeURIComponent(ttSessionDir())
      + '&snapshot_id=' + encodeURIComponent(String(snap.id));
  }

  function ttAutoSnapshot(trigger, summary, opts) {
    const edits = (opts && Number(opts.humanEditsCount)) || ((S && Array.isArray(S.history)) ? S.history.length : 0);
    return ttCreateSnapshot(trigger || 'auto', summary || 'Auto Milestone', edits, opts && opts.previewWavPath).catch(() => null);
  }

  HX.timeTravel = {
    list: ttList,
    createSnapshot: ttCreateSnapshot,
    autoSnapshot: ttAutoSnapshot,
    restore: ttRestore,
    branch: ttBranch,
    previewUrl: ttPreviewUrl,
  };
})();
