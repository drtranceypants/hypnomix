// Updates in the Studio view (the same /api/update routes as the app page, hypnomix/app/update.js): a card in the corner
// when a new HypnoMix is out or an installed plug-in is out of date, looked at on start and then hourly.
(() => {
  const HX = window.HX;
  if (!HX || !HX.api || !HX.api.inApp) return;

  const css = `#hxupd{position:fixed;right:16px;top:156px;z-index:900;width:340px;max-width:calc(100vw - 32px);background:#17141f;color:#eee;
    border:1px solid #8b6cff;border-radius:12px;padding:12px 14px;box-shadow:0 12px 36px rgba(0,0,0,.45);font-size:13px;line-height:1.45}
    #hxupd b{display:block;margin-bottom:4px}#hxupd .acts{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
    #hxupd button{border:1px solid #4a4560;background:transparent;color:inherit;border-radius:8px;padding:6px 12px;font:inherit;cursor:pointer}
    #hxupd button.go{background:#8b6cff;border-color:#8b6cff;color:#fff}`;

  let U = null, P = null, card = null, busy = '', done = null, failed = '', ready = false;

  const el = (tag, text, cls) => { const e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e; };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function show(title, text, buttons) {
    if (!card) {
      const st = el('style', css); document.head.appendChild(st);
      card = el('div'); card.id = 'hxupd'; card.setAttribute('role', 'status');
      document.body.appendChild(card);
    }
    const acts = el('div', '', 'acts');
    for (const [label, fn, cls] of buttons) {
      const b = el('button', label, cls); b.type = 'button';
      b.addEventListener('click', () => Promise.resolve(fn()).catch((e) => { failed = e.message; busy = ''; draw(); }));
      acts.appendChild(b);
    }
    card.replaceChildren(el('b', title), el('span', text), acts);
    card.hidden = false;
  }
  const hide = () => { if (card) card.hidden = true; };

  function draw() {
    if (busy) return show('HypnoDAW update', busy, []);
    if (failed) return show('The update didn’t finish', failed, [['OK', () => { failed = ''; draw(); }]]);
    if (ready) {
      return show(`HypnoDAW ${U.latest} is ready`, 'Save your session first. HypnoDAW closes and opens again by itself.', [
        ['Install and restart', install, 'go'], ['Later', () => { ready = false; hide(); }]]);
    }
    const res = done || (U && U.plugins_result);
    if (res) {
      const list = (v) => (Array.isArray(v) ? v : []);          // an older server (or an error answer) can leave a list out
      const updated = list(res.updated), failedList = list(res.failed), restart = list(res.restart);
      const text = [updated.length ? `Updated: ${updated.join(', ')}.` : 'Nothing needed updating.',
        ...failedList.map((f) => `${(f && f.name) || 'A plug-in'}: ${(f && f.error) || 'failed'}`),
        restart.length ? `Close and reopen ${restart.join(' and ')} to load the new versions.` : ''].filter(Boolean).join(' ');
      return show('Plug-ins', text, [['OK', async () => { done = null; U = await HX.api.post('/api/update/settings', { seen_result: true }); draw(); }]]);
    }
    if (U && U.newer && !U.skipped) {
      const later = ['Later', async () => { U = await HX.api.post('/api/update/settings', { skip: true }); draw(); }];
      const buttons = U.one_click ? [['Update app and plug-ins', () => updateApp(true), 'go'], ['App only', () => updateApp(false)], later] : [later];
      return show(`HypnoDAW ${U.latest} is out`, U.one_click ? `You have ${U.current}. Your songs and settings stay as they are.`
        : !U.kind ? `You have ${U.current}, run from source: git pull && uv pip install -e .`
          : `You have ${U.current}. Get it from hypnodaw.bradfieldenterprises.org/download.`, buttons);
    }
    const old = P && Array.isArray(P.items) ? P.items.filter((i) => i.status === 'outdated') : [];
    if (old.some((i) => i.id !== 'engine') && !P.skipped) {          // an old engine alone has its own notice (app.js)
      return show(old.length === 1 ? 'A HypnoMix plug-in is out of date' : `${old.length} HypnoMix plug-ins are out of date`,
        `${old.map((i) => i.name).join(', ')}. The old files are kept in your HypnoMix backups folder.`,
        [['Update all', updatePlugins, 'go'], ['Later', async () => { P = await HX.api.post('/api/update/plugins', { skip: true }); draw(); }]]);
    }
    hide();
  }

  async function updatePlugins() {
    busy = 'Updating your plug-ins…'; draw();
    const r = await HX.api.post('/api/update/plugins', {});
    busy = ''; done = r; P = r; draw();
  }

  async function updateApp(plugins) {
    if (plugins) await HX.api.post('/api/update/settings', { plugins_after: true });
    busy = 'Downloading the new version…'; draw();
    U = await HX.api.post('/api/update/download', {});
    const t0 = Date.now();
    while (['downloading', 'verifying'].includes(((U || {}).job || {}).status)) {
      if (Date.now() - t0 > 30 * 60e3) throw new Error('the download is taking too long; try again later');
      await sleep(1000);
      // one missed answer (a busy server, a 15 s timeout) is asked again: the download goes on in the background
      try { const s = await HX.api.get('/api/update/state'); if (s && typeof s === 'object') U = s; } catch (e) { /* ask again */ }
    }
    busy = '';
    if ((U.job || {}).status !== 'ready') throw new Error((U.job || {}).error || 'the download did not finish');
    ready = true; draw();
  }

  async function install() {
    const target = U && U.latest;
    U = await HX.api.post('/api/update/install', {});              // refused (and said) while the session has unsaved changes
    ready = false; busy = `Installing HypnoDAW ${U.latest || target}…`; draw();
    waitForNewVersion(target || U.latest);
  }

  // The server stops during the install. When the new version answers, reload (on Windows this is a browser window
  // that nobody else reloads); a server that does not come back in 10 minutes is said plainly instead of a card that
  // says "Installing…" forever. The new server makes a new session, so an access-code refusal also reloads.
  function waitForNewVersion(target) {
    const t0 = Date.now();
    const tick = async () => {
      try {
        const s = await HX.api.get('/api/update/state');
        if (s && (s.current === target || (s.error && !s.current))) { location.reload(); return; }
      } catch (e) {
        // HX.api puts the HTTP status on .status; the message is the server's own words and rarely names the number
        if (e && (e.status === 401 || e.status === 403 || /\b(401|403)\b/.test(String(e.message || e)))) { location.reload(); return; }
      }
      if (Date.now() - t0 < 10 * 60e3) { setTimeout(tick, 2000); return; }
      busy = '';
      failed = 'The update is taking long. If HypnoDAW doesn’t come back, open it again from Applications or the Start menu.';
      draw();
    };
    setTimeout(tick, 4000);
  }

  async function look() {
    if (busy || ready) return;                            // never redraw over an update that is under way
    try {
      U = await HX.api.get('/api/update/state');
      P = await HX.api.get('/api/update/plugins');
    } catch (e) { return; }
    draw();
  }

  look();
  setTimeout(look, 15000);                                          // the daily check runs in the background at start
  setInterval(look, 60 * 60e3);
})();
