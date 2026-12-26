/* HypnoDAW · Store: one install, followed to its end. HX.storeInstall is used by the Store window (js/app.js) and the
   custom device builder: it starts the download, shows how far it is, and says in the end what happened. A download
   that nobody can check, and one that would replace something, is installed only after the person says so. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const EVERY = 700, GIVE_UP = 8;
  const jobs = Object.create(null), names = Object.create(null), quiet = new Set(), watchers = new Set(), waiting = [];
  let status = null, timer = null, fails = 0;

  const mb = (n) => (n >= 1e9 ? (n / 1e9).toFixed(1) + ' GB' : (n / 1e6).toFixed(n < 1e7 ? 1 : 0) + ' MB');
  const running = (j) => !!j && !j.ended;
  const cap = (s) => String(s || '').replace(/^./, (c) => c.toUpperCase());

  /* what a finished or running job means for the person: {kind, text, percent} */
  function read(id) {
    const j = jobs[id];
    if (!j) return null;
    if (!j.ended) {
      const text = j.cancel ? 'Cancelling…' : ({
        download: j.total ? 'Downloading ' + mb(j.got || 0) + ' of ' + mb(j.total) : 'Downloading…',
        unpack: 'Unpacking…', install: 'Copying into place…', rescan: 'Looking for the new plug-in…', starting: 'Starting…',
      }[j.phase] || 'Installing…');
      return { kind: 'busy', text, percent: j.phase === 'download' && j.total ? Math.min(100, Math.round(100 * (j.got || 0) / j.total)) : null };
    }
    if (j.unverified) return { kind: 'ask', want: 'unverified', text: 'Its maker publishes no fingerprint for this download, so HypnoMix cannot check that the file is the one the maker released. Nothing was installed yet.' };
    if (j.confirm) return { kind: 'ask', want: 'replace', text: 'There is already a copy here that the Store did not install: ' + j.confirm.join(', ') + '. If you replace it, the old copy is moved to the Store’s trash folder first.' };
    if (j.error) return { kind: 'err', text: cap(j.error).replace(/([^.!?…])$/, '$1.') + (j.unsure || /nothing was/i.test(j.error) ? '' : ' Nothing was installed.') };
    const e = (j.result && j.result.entry) || {};
    if (e.method === 'pkg') return { kind: 'pkg', text: e.note || 'The installer is kept for you to read and run.' };
    return { kind: 'ok', text: 'Installed.' + (j.result && j.result.rescan && j.result.rescan.message ? ' ' + j.result.rescan.message : '') };
  }

  function tell(id) {
    watchers.forEach((w) => { if (w(id) === false) watchers.delete(w); });
  }

  function finished(id) {
    const r = read(id), name = names[id] || 'The download';
    for (let i = waiting.length - 1; i >= 0; i--) if (waiting[i].id === id) waiting.splice(i, 1)[0].done(r);
    if (HX.toast && r && !quiet.has(id)) {
      HX.toast(r.kind === 'ok' ? name + ' is installed.' : r.kind === 'pkg' ? name + ': its installer is ready for you to read and run.'
        : r.kind === 'ask' ? name + ' needs an answer from you in the Store.' : name + ' was not installed.', 4200);
    }
    if (r && r.kind === 'ok' && HX.checkNewPlugins) HX.checkNewPlugins(true);   // the Browser lists it without a restart
  }

  async function poll() {
    timer = null;
    const mine = Object.keys(jobs).filter((id) => running(jobs[id]));
    if (!mine.length) return;
    let r = null;
    try { r = await HX.api.get('/api/store/jobs'); } catch (_) { /* counted below */ }
    if (r && r.jobs) {
      fails = 0;
      if (r.status) status = r.status;
      mine.forEach((id) => { jobs[id] = r.jobs[id] || { ended: 1, error: 'HypnoMix was started again while this was downloading. Nothing was installed.' }; });
    } else if (++fails >= GIVE_UP) {
      mine.forEach((id) => { jobs[id] = { ended: 1, unsure: true, error: 'HypnoMix stopped answering, so it is not known whether this was installed. Check that it is running, then open the Store again.' }; });
    }
    mine.forEach((id) => { tell(id); if (!running(jobs[id])) finished(id); });
    follow();
  }
  function follow() {
    if (!timer && Object.keys(jobs).some((id) => running(jobs[id]))) timer = setTimeout(poll, EVERY);
  }

  const SI = {
    read,
    status: (id) => (status && status[id]) || null,
    /* what the Store's own answer already knew: a download that is still running goes on being shown */
    adopt(data) {
      status = (data && data.status) || status;
      ((data && data.items) || []).forEach((it) => { names[it.id] = it.name || it.id; });
      Object.keys((data && data.jobs) || {}).forEach((id) => { 
        const j = data.jobs[id] || {};
        if (running(j) || j.unverified || j.confirm) jobs[id] = j;   // still at work, or waiting for an answer
      });
      follow();
    },
    /* cb(id) after every change; it returns false when it is no longer wanted */
    watch(cb) { watchers.add(cb); },
    /* resolves with read(id) when the job has ended; rejects when it could not start. o.quiet: the caller says how it went */
    async start(it, o) {
      o = o || {};
      names[it.id] = it.name || it.id;
      if (o.quiet) quiet.add(it.id); else quiet.delete(it.id);
      const j = await HX.api.post('/api/store/install', { id: it.id, replace: !!o.replace, unverified: !!o.unverified });
      jobs[it.id] = (j && typeof j === 'object' && j.phase) ? j : { phase: 'starting' };
      const end = new Promise((done) => waiting.push({ id: it.id, done }));
      tell(it.id);
      if (running(jobs[it.id])) follow(); else finished(it.id);
      return end;
    },
    cancel(id) {
      if (running(jobs[id])) { jobs[id].cancel = true; tell(id); }
      return HX.api.post('/api/store/cancel', { id });
    },
    forget(id) {
      delete jobs[id];
      tell(id);
      return HX.api.post('/api/store/forget', { id }).catch(() => {});
    },
    /* the lines under a card: progress, or what happened and what the person can do now. null when there is nothing to say */
    view(it) {
      const r = read(it.id), h = HX.h;
      if (!r) return null;
      const go = (o) => SI.start(it, o).catch((e) => { if (HX.toast) HX.toast(cap(e.message), 4200); });
      const btn = (label, fn, main) => h('button.btn.sm' + (main ? '.primary' : ''), { type: 'button', onclick: fn }, label);
      const was = jobs[it.id] || {};
      const acts = r.kind === 'busy' ? (was.action === 'uninstall' ? [] : [btn('Cancel', () => SI.cancel(it.id).catch(() => {}))])
        : r.want === 'unverified' ? [btn('Install anyway (not checked)', () => go({ unverified: true })), btn('Don’t install', () => SI.forget(it.id))]
          : r.want === 'replace' ? [btn('Replace it', () => go({ replace: true, unverified: !!was.unverified_ok })), btn('Leave it', () => SI.forget(it.id))]
            : r.kind === 'err' ? [btn('Try again', () => go(), true), btn('Close', () => SI.forget(it.id))] : [];
      return h('div.hx-store-job.' + r.kind, { role: 'status' },
        h('span', null, r.text),
        r.kind === 'busy' ? h('div.hx-store-prog', null, h('i', { style: { width: (r.percent == null ? 0 : r.percent) + '%' } })) : null,
        acts.length ? h('div.hx-store-job-acts', null, ...acts) : null);
    },
  };
  HX.storeInstall = SI;
})();
