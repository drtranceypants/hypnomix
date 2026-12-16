// Updates (hypnomix/app/update.py): a banner when a new version is out, and one-click install for the installed app.
// The version in the header checks on demand and switches the daily check on or off. Uses the page's get/post/esc.
(() => {
const css = `
#upd{background:var(--card);border:1px solid var(--accent);border-radius:12px;margin:14px auto 0;max-width:1100px;padding:12px 16px;display:none}
#upd.on{display:block}#updplug{background:var(--card);border:1px solid var(--accent);border-radius:12px;margin:14px auto 0;max-width:1100px;padding:12px 16px;display:none}
#updplug.on{display:block}#updplug .row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}#updplug .row b{margin-right:auto}
#updplug button{border:0;border-radius:8px;padding:7px 13px;font:inherit;cursor:pointer}#updplug .go{background:var(--accent);color:var(--accent-ink)}
#updplug .later{background:transparent;color:var(--mute);border:1px solid var(--line)}#updplug .small{color:var(--mute);font-size:.86rem}#updplug .err{color:var(--hi)}
#upd .row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}#upd .row b{margin-right:auto}
#upd button{border:0;border-radius:8px;padding:7px 13px;font:inherit;cursor:pointer}#upd .go{background:var(--accent);color:var(--accent-ink)}
#upd .later{background:transparent;color:var(--mute);border:1px solid var(--line)}#upd .small{color:var(--mute);font-size:.86rem}
#upd .bar{height:6px;background:var(--line);border-radius:3px;overflow:hidden;margin-top:8px}#upd .bar i{display:block;height:100%;background:var(--accent);width:0}
#upd pre{white-space:pre-wrap;font:inherit;font-size:.9rem;margin:8px 0 0;max-height:260px;overflow:auto}
#upd a,#updpop a{color:var(--accent)}#upd .err{color:var(--hi)}#hxver{background:none;border:0;color:var(--mute);font:inherit;font-size:.8rem;cursor:pointer;padding:4px 8px}
#hxver:hover{color:var(--accent)}
#updpop{position:absolute;right:12px;top:48px;z-index:20;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;
  box-shadow:0 10px 30px rgba(0,0,0,.18);width:300px;font-size:.92rem}#updpop label{display:flex;gap:8px;margin-top:8px}`;
const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

const box = document.createElement('div'); box.id = 'upd';
const head = document.querySelector('header');
if (head) head.after(box); else document.body.prepend(box);      // a page without the usual header still gets the banner
const ver = document.createElement('button'); ver.id = 'hxver'; ver.title = 'Check for updates';
const live = document.getElementById('live');
if (live && live.parentNode) live.parentNode.insertBefore(ver, live); else (head || document.body).appendChild(ver);

const pbox = document.createElement('div'); pbox.id = 'updplug';
box.after(pbox);

let U = null, P = null, notes = false, poll = null, installing = false, busy = false;
const mb = n => (Number(n) / 1e6 || 0).toFixed(0) + ' MB';
const arr = v => (Array.isArray(v) ? v : []);
// An answer that is not an object (an empty reply, a proxy page) is dropped: the last good state stays on screen.
const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);
const tidyPlugins = v => { v = obj(v); if (v) { v.items = arr(v.items).filter(i => i && typeof i === 'object'); v.outdated = arr(v.outdated); } return v; };

async function load(force) {
  let r;
  try { r = obj(force ? await post('/api/update/check', {}) : await get('/api/update/state', 20000)); } catch (e) { return; }
  if (!r) return;
  U = r;
  ver.textContent = U.current ? 'v' + U.current : 'Updates';
  draw();
}

async function loadPlugins() {
  let r;
  try { r = tidyPlugins(await get('/api/update/plugins', 30000)); } catch (e) { return; }
  if (!r) return;
  P = r;
  drawPlugins();
}

const names = list => arr(list).map(x => esc(String(x))).join(', ');
// "A, B and C": the last comma becomes "and" (the first one did before, so three apps read "A and B, C")
const reopen = apps => arr(apps).length ? ` Close and reopen ${names(apps).replace(/, ([^,]*)$/, ' and $1')} to load the new versions.` : '';

function drawPlugins() {
  const done = U && obj(U.plugins_result);                     // "Update app and plug-ins" finished on this start
  const old = P ? arr(P.items).filter(i => i.status === 'outdated') : [];
  const ask = old.length && !P.skipped && !(U && U.newer && !U.skipped && U.one_click);     // with an app update, its button does both
  pbox.classList.toggle('on', !!(done || ask || busy));
  if (busy) pbox.innerHTML = `<div class="row"><b>Updating your plug-ins…</b></div>`;
  else if (done) {
    const failed = arr(done.failed), updated = arr(done.updated);
    const bad = failed.map(f => `<div class="small err">${esc((f && f.name) || '')}: ${esc((f && f.error) || '')}</div>`).join('');
    pbox.innerHTML = `<div class="row"><b>${updated.length ? `Updated: ${names(updated)}.` : failed.length ? 'Some plug-ins could not be updated.' : 'Your plug-ins are up to date.'}</b>
      <span class="small">${reopen(done.restart)}</span><button class="later" data-upd="seen">OK</button></div>${bad}`;
  } else if (ask) {
    pbox.innerHTML = `<div class="row"><b>${old.length === 1 ? 'A HypnoMix plug-in is' : `${old.length} HypnoMix plug-ins are`} out of date</b>
      <span class="small">${names(old.map(i => i.name))}. The old files are kept in your HypnoMix backups folder.</span>
      <button class="go" data-upd="plugins">Update all</button><button class="later" data-upd="plugskip">Later</button></div>`;
  }
}

async function updatePlugins() {
  busy = true; drawPlugins();
  try {
    const r = tidyPlugins(await post('/api/update/plugins', {})) || {};
    if (r.items) P = r;
    U = Object.assign({}, U, { plugins_result: { updated: arr(r.updated), failed: arr(r.failed), restart: arr(r.restart) } });
  } finally { busy = false; drawPlugins(); }
}

function draw() {
  if (!U) return;
  drawPlugins();
  const j = U.job || {};
  const show = U.newer && (!U.skipped || ['downloading', 'verifying', 'ready', 'installing'].includes(j.status));
  box.classList.toggle('on', !!show || installing);
  if (!show && !installing) return;
  let act = '';
  if (installing || j.status === 'installing') {
    act = `<span class="small">Installing HypnoMix ${esc(U.latest)}… it closes and opens again by itself.</span>`;
  } else if (!U.kind) {
    act = `<span class="small">From a source install: <code>git pull &amp;&amp; uv pip install -e .</code></span><a href="${esc(U.page)}" target="_blank" rel="noopener">release notes</a><button class="later" data-upd="skip">Later</button>`;
  } else if (j.status === 'downloading' || j.status === 'verifying') {
    const pct = j.size ? Math.min(100, Math.round(100 * j.got / j.size)) : 0;
    act = `<span class="small">${j.status === 'verifying' ? 'Checking the download…' : `Downloading ${mb(j.got)} of ${mb(j.size)}…`}</span>`;
    act += `</div><div class="bar"><i style="width:${pct}%"></i>`;
  } else if (j.status === 'ready') {
    act = `<span class="small">Downloaded and checked.</span><button class="go" data-upd="install">Install and restart</button><button class="later" data-upd="skip">Later</button>`;
  } else if (U.one_click) {
    act = `<button class="go" data-upd="getall">Update app and plug-ins${U.size ? ` (${mb(U.size)})` : ''}</button><button class="later" data-upd="get">App only</button><button class="later" data-upd="skip">Later</button>`;
  } else if (U.no_download) {
    act = `<span class="small">This version has no installer for this computer yet, so this app stays as it is.</span>${U.page ? `<a href="${esc(U.page)}" target="_blank" rel="noopener">release notes</a>` : ''}<button class="later" data-upd="skip">Later</button>`;
  } else {
    act = `<a href="https://hypnomix.bradfieldenterprises.org/download/" target="_blank" rel="noopener">Download it</a><button class="later" data-upd="skip">Later</button>`;
  }
  box.innerHTML = `<div class="row"><b>HypnoMix ${esc(U.latest)} is out</b><span class="small">you have ${esc(U.current)}</span>
    ${U.notes ? `<button class="later" data-upd="notes">${notes ? 'Hide' : "What's new"}</button>` : ''}${act}</div>
    ${j.status === 'error' ? `<div class="small err">${esc(j.error)}</div>` : ''}
    ${notes && U.notes ? `<pre>${esc(U.notes)}</pre>` : ''}`;
}

// One ask at a time: the next is set only after this one answers, so a slow answer never stacks requests.
function watch(ms) {
  clearTimeout(poll);
  const tick = async () => {
    let r = null;
    try { r = obj(await get('/api/update/state', 15000)); } catch (e) { /* a missed answer: ask again */ }
    if (r) { U = r; draw(); }
    if (!r || ['downloading', 'verifying'].includes((U.job || {}).status)) poll = setTimeout(tick, ms);
    else poll = null;
  };
  poll = setTimeout(tick, ms);
}

function waitForNewVersion(target) {
  // the server stops during the install; when the new version answers, reload (Windows: this browser tab)
  const t0 = Date.now();
  const tick = async () => {
    // the new server makes a new session: with access.ask_code on it refuses this tab's old one (403), so reload too
    // and let it show the unlock page
    try { const s = obj(await get('/api/update/state', 5000)); if (s && (s.current === target || (s.error && !s.current))) return location.reload(); }
    catch (e) { if (e && e.status === 403) return location.reload(); }
    if (Date.now() - t0 < 10 * 60e3) setTimeout(tick, 2000);
    else { installing = false; box.innerHTML = `<div class="small err">The update is taking long. If HypnoMix doesn't come back, open it again from the Start menu or Applications.</div>`; }
  };
  setTimeout(tick, 4000);
}

function popup() {
  let p = document.getElementById('updpop');
  if (p) { p.remove(); return; }
  p = document.createElement('div'); p.id = 'updpop';
  const when = U && U.checked ? new Date(U.checked * 1000).toLocaleString() : 'never';
  p.innerHTML = `<b>HypnoMix ${esc(U ? U.current : '')}</b>
    <div class="small" style="color:var(--mute);margin-top:4px">${U && U.error ? esc(U.error) : U && U.newer ? `${esc(U.latest)} is available.` : 'Up to date.'} Last checked: ${esc(when)}.</div>
    ${P && arr(P.items).length ? `<div style="margin-top:10px"><b>Plug-ins</b>${arr(P.items).map(i => `<div class="small" style="color:var(--mute)">${esc(i.name)}: ${
      { current: 'up to date', outdated: 'out of date', newer: 'from a newer HypnoMix', unknown: 'could not be checked' }[i.status] || 'could not be checked'}</div>`).join('')}
      ${arr(P.outdated).length || arr(P.items).some(i => i.status === 'outdated') ? '<button data-upd="plugins" style="border:0;border-radius:8px;padding:6px 12px;margin-top:6px;background:var(--accent);color:var(--accent-ink);cursor:pointer">Update plug-ins</button>' : ''}</div>` : ''}
    <label><input type="checkbox" id="updauto" ${U && U.auto ? 'checked' : ''}> Check once a day</label>
    <div style="margin-top:10px;display:flex;gap:8px"><button class="go" id="updnow" style="border:0;border-radius:8px;padding:6px 12px;background:var(--accent);color:var(--accent-ink);cursor:pointer">Check now</button></div>`;
  p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', 'Updates'); p.tabIndex = -1;
  document.body.appendChild(p);
  p.focus({preventScroll: true});                       // the keyboard goes into the popup; Escape closes it and gives the keyboard back
  p.querySelector('#updauto').addEventListener('change', async e => {
    const prev = !!(U && U.auto);
    try { const r = obj(await post('/api/update/settings', { auto: e.target.checked })); if (r) U = r; else e.target.checked = prev; }
    catch (err) { e.target.checked = prev; }
  });
  p.querySelector('#updnow').addEventListener('click', async () => {
    const btnNow = p.querySelector('#updnow');
    if (btnNow.disabled) return;
    btnNow.disabled = true; btnNow.textContent = 'Checking…';      // a double-click asks once
    try {
      await load(true);
      await loadPlugins();
      draw();
      if (p.isConnected) { p.remove(); popup(); }               // closed while checking: it stays closed
    } finally {
      btnNow.disabled = false; btnNow.textContent = 'Check now';
    }
  });
}

ver.addEventListener('click', popup);
document.addEventListener('keydown', e => { const p = document.getElementById('updpop'); if (e.key === 'Escape' && p) { e.preventDefault(); p.remove(); ver.focus(); } });
document.addEventListener('click', async e => {
  if (!e.target.closest('#updpop') && e.target !== ver) { const p = document.getElementById('updpop'); if (p) p.remove(); }
  const b = e.target.closest('[data-upd]'); if (!b) return;
  const a = b.dataset.upd;
  if (a !== 'notes' && b.disabled) return;
  const keep = v => obj(v) || U;                                 // an empty answer keeps the state we had
  try {
    if (a === 'notes') { notes = !notes; return draw(); }
    b.disabled = true;                                           // one click, one request (the redraw puts fresh buttons in)
    if (a === 'skip') { U = keep(await post('/api/update/settings', { skip: true })); return draw(); }
    if (a === 'getall') await post('/api/update/settings', { plugins_after: true });
    if (a === 'get' || a === 'getall') { U = keep(await post('/api/update/download', {})); draw(); return watch(700); }
    if (a === 'plugins') return await updatePlugins();
    if (a === 'plugskip') { P = tidyPlugins(await post('/api/update/plugins', { skip: true })) || P; return drawPlugins(); }
    if (a === 'seen') { U = keep(await post('/api/update/settings', { seen_result: true })); return drawPlugins(); }
    if (a === 'install') {
      if (!U || !confirm(`Install HypnoMix ${U.latest} now? HypnoMix closes and opens again; a job that is running stops. Your songs and settings stay as they are.`)) return;
      const target = U.latest;
      U = keep(await post('/api/update/install', {})); installing = true; draw(); waitForNewVersion(target);
    }
  } catch (err) {
    const text = (err && err.message) || String(err);
    // The banner may be hidden (a plug-in action, or no app update): then the page's message line says it.
    if (box.classList.contains('on')) box.insertAdjacentHTML('beforeend', `<div class="small err">${esc(text)}</div>`);
    else alert(text);
  } finally { if (b.isConnected) b.disabled = false; }
});

load(false);
setTimeout(() => load(false), 15000);   // the daily check runs in the background at start: show its answer
loadPlugins();
setTimeout(loadPlugins, 15000);
setInterval(() => { if (!installing && !busy && !document.hidden) load(false).then(loadPlugins); }, 60 * 60e3);   // an app left open still hears
})();
