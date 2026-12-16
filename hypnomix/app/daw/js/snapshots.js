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
    const folder = (r && typeof r.folder === 'string') ? r.folder : (typeof sess.folder === 'string' ? sess.folder : '');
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
      const path = snap.file || joinSnapPath(S.session.folder, snap.name);
      if (!path) {
        HX.toast('Cannot open snapshot: path is unknown', 5000);
        return false;
      }
      try {
        const st = await HX.guardedPost(
          '/api/daw/open',
          { path },
          'Switching to snapshot “' + snap.name + '” closes ' + S.session.name + '.',
          { before: () => { HX.reopening = true; } }
        );
        if (st == null) {
          HX.reopening = false;
          return false;
        }
        if (!st.connected) throw new Error(st.error || ('the engine is ' + st.state));
        HX.mcp.disconnect();
        HX.engineLost = false;
        HX.userMock = false;
        await HX.connectEngine();
        HX.reopening = false;
        HX.toast('Opened snapshot ' + snap.name);
        return true;
      } catch (e) {
        HX.reopening = false;
        const msg = (e && e.message) || String(e);
        HX.toast('Could not open snapshot: ' + msg, 6000);
        HX.log('err', 'snapshot open · ' + msg);
        return false;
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
})();
