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
    if (busy) return show('HypnoMix update', busy, []);
    if (failed) return show('The update didn’t finish', failed, [['OK', () => { failed = ''; draw(); }]]);
    if (ready) {
      return show(`HypnoMix ${U.latest} is ready`, 'Save your session first. HypnoMix closes and opens again by itself.', [
        ['Install and restart', install, 'go'], ['Later', () => { ready = false; hide(); }]]);
    }
    const res = done || (U && U.plugins_result);
    if (res) {
      const text = [res.updated.length ? `Updated: ${res.updated.join(', ')}.` : 'Nothing needed updating.',
        ...res.failed.map((f) => `${f.name}: ${f.error}`),
        res.restart.length ? `Close and reopen ${res.restart.join(' and ')} to load the new versions.` : ''].filter(Boolean).join(' ');
      return show('Plug-ins', text, [['OK', async () => { done = null; U = await HX.api.post('/api/update/settings', { seen_result: true }); draw(); }]]);
    }
    if (U && U.newer && !U.skipped) {
      const later = ['Later', async () => { U = await HX.api.post('/api/update/settings', { skip: true }); draw(); }];
      const buttons = U.one_click ? [['Update app and plug-ins', () => updateApp(true), 'go'], ['App only', () => updateApp(false)], later] : [later];
      return show(`HypnoMix ${U.latest} is out`, U.one_click ? `You have ${U.current}. Your songs and settings stay as they are.`
        : !U.kind ? `You have ${U.current}, run from source: git pull && uv pip install -e .`
          : `You have ${U.current}. Get it from hypnomix.bradfieldenterprises.org/download.`, buttons);
    }
    const old = P ? P.items.filter((i) => i.status === 'outdated') : [];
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
    while (['downloading', 'verifying'].includes((U.job || {}).status)) {
      await sleep(1000);
      U = await HX.api.get('/api/update/state');
    }
    busy = '';
    if ((U.job || {}).status !== 'ready') throw new Error((U.job || {}).error || 'the download did not finish');
    ready = true; draw();
  }

  async function install() {
    U = await HX.api.post('/api/update/install', {});              // refused (and said) while the session has unsaved changes
    ready = false; busy = `Installing HypnoMix ${U.latest}…`; draw();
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
