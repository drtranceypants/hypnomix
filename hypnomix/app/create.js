// The Workshop tab (hypnomix/app/create_api.py): make new parts, textures and effects for a song, hear every take in the song,
// keep the ones you like, and land them. Uses the page's own helpers: $, esc, get, post, LS, S, render, showMsg.
// No inline handlers anywhere: every control carries data-cr="action:argument" (or data-cr-in="field") and the listeners are
// delegated below. Every piece of text from the server goes through esc().
const CR = {st: null, slug: LS.get('hx.create.song', ''), card: '', mode: '', par: {}, vals: {}, preset: {}, seed: 1, ntakes: 4,
  src: {kind: 'song', take: '', path: ''}, part: {kind: 'part', take: '', path: ''}, sel: '', now: null, editBar: 0, barText: '', aside: {}, open: {}, audio: null, timer: 0,
  landTo: 'files', recipe: '', sets: {}, running: false, other: false, since: 0, refocus: false, lost: false, focus: null, watch: false, draft: false, hearBars: '', lockBars: {}, tab: '',
  form: {name: '', tempo: '100', meter: '4/4', key: 'A minor', chords: 'Am F C G', form: 'intro 4, verse 8, chorus 8'},
  read: {source: '', mix: '', name: '', bpm: '', key: '', meter: ''}, fix: {kb: '', kt: '', sb: '', sn: ''}, again: {bpm: '', key: '', meter: ''}};

(function () {
  const st = document.createElement('style');
  st.textContent = `main:has(.cr){max-width:1040px}
  .cr .sec{margin:26px 0 8px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.cr .sec h2{margin:0}
  .cr .two{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media (max-width:760px){.cr .two{grid-template-columns:1fr}}
  .cr .f{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0}.cr .f label{min-width:92px;color:var(--mute);font-size:.92rem}
  .cr .f input[type=text],.cr .f input:not([type]),.cr .f select{flex:1;min-width:130px;font:inherit;padding:6px 9px;border:1px solid var(--line);border-radius:7px;background:var(--bg);color:var(--ink)}
  .cr .f input.num,.cr input.num{width:5.4em;flex:0 0 auto;min-width:0;font:inherit;padding:4px 6px;border:1px solid var(--line);border-radius:7px;background:var(--bg);color:var(--ink)}
  .cr .pcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
  .cr .pcard{text-align:left;display:flex;flex-direction:column;gap:3px;padding:10px 12px;min-height:78px}
  .cr .pcard span{font-size:.8rem;color:var(--mute);font-weight:400}.cr .pcard.on{border-color:var(--accent);box-shadow:inset 0 0 0 1px var(--accent)}
  .cr .bars{display:grid;grid-template-columns:repeat(auto-fill,minmax(118px,1fr));gap:6px;margin:6px 0 4px}
  .cr .bc{text-align:left;padding:4px 8px;min-height:50px;display:block;width:100%}.cr .bc small{display:block;color:var(--mute);font-size:.7rem}
  .cr .bc.edit{cursor:default}.cr .bc.edit input{width:100%;font:inherit;padding:3px 5px;border:1px solid var(--focus);border-radius:5px;background:var(--bg);color:var(--ink)}
  .cr .bc.edit div{display:flex;gap:4px;margin-top:4px}.cr .bc.edit button{padding:2px 8px;font-size:.82rem}
  .cr .ch{margin-right:6px;white-space:nowrap}.cr .ch.maybe{color:var(--med)}.cr .ch.doubt{color:var(--hi);font-weight:700}
  .cr .ch.mine{text-decoration:underline dotted}.cr .ch.none{color:var(--mute)}
  .cr .sechead{margin:14px 0 2px;font-size:.9rem;color:var(--mute)}.cr .sechead b{color:var(--ink)}
  .cr .qs{margin:6px 0;padding-left:20px}.cr .qs li{margin:6px 0}.cr .qs li.first{font-weight:600}.cr .qs button{margin:2px 4px 2px 0;padding:3px 10px}
  .cr .prm{display:grid;grid-template-columns:150px 1fr;gap:2px 12px;padding:8px 0;border-top:1px solid var(--line);align-items:center}
  .cr .prm label{font-weight:600;font-size:.92rem}.cr .prm .ctl{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
  .cr .prm input[type=range]{flex:1;min-width:140px}.cr .prm .hint{grid-column:2;font-size:.84rem;color:var(--mute)}
  .cr .prm.on label::after{content:' ●';color:var(--accent);font-size:.7rem}.cr .prm select,.cr .prm input[type=text]{font:inherit;padding:4px 8px;border:1px solid var(--line);border-radius:7px;background:var(--bg);color:var(--ink)}
  @media (max-width:640px){.cr .prm{grid-template-columns:1fr}.cr .prm .hint{grid-column:1}}
  .cr button.mini{padding:1px 8px;font-size:.78rem}.cr .chips{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0}
  .cr .chips button.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
  .cr .mk{margin:18px 0;scroll-margin-top:110px}.cr .mk h3{margin:0 0 4px;font-size:1rem}.cr .takes{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}
  .cr .take{border:1px solid var(--line);border-radius:12px;background:var(--card);padding:12px}.cr .take.sel{outline:2px solid var(--focus)}
  .cr .take.kept{border-color:var(--ok)}.cr .take .th b{white-space:nowrap}.cr .take .th{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
  .cr .take .pl,.cr .take .ac{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0 0}.cr .take .pl button.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
  .cr .take pre{max-height:260px;overflow:auto;font-size:.78rem;margin:6px 0 0}.cr details>summary{cursor:pointer;color:var(--mute);font-size:.88rem;margin-top:8px}
  .cr .kept li{margin:5px 0}.cr .keys{font-size:.85rem;color:var(--mute)}.cr kbd{border:1px solid var(--line);border-radius:4px;padding:0 5px;font:inherit;font-size:.82rem}
  .cr .jobstrip{border-left:4px solid var(--accent);background:var(--card);border-radius:6px;padding:8px 14px;margin:12px 0}
  .cr .jobstrip pre{max-height:140px;overflow:auto;font-size:.78rem;margin:6px 0 0}.cr .jobstrip.bad{border-left-color:var(--hi)}
  .cr .legend span{margin-right:12px}.cr pre.rep{max-height:320px;overflow:auto;font-size:.8rem}
  .crbar{position:fixed;left:0;right:0;bottom:0;z-index:7;background:var(--card);border-top:1px solid var(--line);padding:8px 16px;display:flex;gap:12px;align-items:center}
  .crbar[hidden]{display:none}.crbar input[type=range]{flex:1;min-width:60px}.crbar .t{font-variant-numeric:tabular-nums;color:var(--mute);font-size:.85rem;white-space:nowrap}
  main:has(.crbar:not([hidden])) .cr{padding-bottom:84px}.cr .legend{display:flex;flex-wrap:wrap;gap:2px 12px}.cr .legend .ch{white-space:normal}.cr .legend span{margin-right:0}
  @media (max-width:520px){.crbar{flex-wrap:wrap;gap:4px 10px;padding:6px 12px}.crbar #cr-now{order:-1;flex:1 1 100%;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:.85rem}
  .cr .take .pl button,.cr .take .ac button{flex:1 1 auto}.cr .f label{min-width:0}.cr .bars{grid-template-columns:repeat(auto-fill,minmax(96px,1fr))}}`;
  document.head.appendChild(st);
})();

const crEnc = encodeURIComponent;
const crPct = c => Math.round(c * 100);
const crTakeOf = id => (CR.st && CR.st.song && CR.st.song.takes[id]) || null;
const crBusy = () => CR.running || CR.other;                       // a job of this tab, or any other job of the app: only one runs at a time
// a log line without the long folder names (a path shows as its last piece)
const crShort = l => String(l).replace(/\/[^\s'"]+/g, m => '…/' + m.split('/').pop());
// leaving a song (or opening another): stop the sound, forget the take that was playing and the part that was open
function crLeave() {
  if (CR.audio) { CR.audio.pause(); CR.audio.removeAttribute('src'); CR.audio.load(); }
  CR.now = null; CR.sel = ''; CR.card = ''; CR.mode = ''; CR.editBar = 0; CR.lockBars = {}; CR.open = {}; CR.watch = false; CR.lost = false; CR.landTo = 'files';
  const bar = $('#cr-bar'); if (bar) bar.hidden = true;
}
const crCard = () => ((CR.st && CR.st.cards) || []).find(c => c.id === CR.card) || null;
const crMode = () => { const c = crCard(); return c ? (c.modes.find(m => m.id === CR.mode) || c.modes.find(m => m.available) || c.modes[0]) : null; };

// The tab reads these parts of the state everywhere: one missing (an older server, a cut-off answer) must not blank it.
const crArr = v => (Array.isArray(v) ? v : []);
const crObj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
function crTidy(r) {
  if (!r || typeof r !== 'object') throw new Error('HypnoMix sent an answer this page cannot read.');
  r.job = crObj(r.job); if (!r.job.status) r.job.status = 'idle';
  r.songs = crArr(r.songs).filter(x => x && x.slug);
  r.cards = crArr(r.cards).filter(c => c && c.id);
  r.cards.forEach(c => { c.modes = crArr(c.modes).filter(m => m && m.id); });
  if (r.song && typeof r.song === 'object') {
    const g = r.song;
    g.kept = crArr(g.kept); g.makes = crArr(g.makes).filter(m => m && typeof m === 'object'); g.takes = crObj(g.takes);
    g.kept = g.kept.filter(id => g.takes[id]);                       // a kept take whose record is gone is not drawn (it was a crash)
    Object.values(g.takes).forEach(t => { if (t && typeof t === 'object') t.files = crArr(t.files); });
  } else r.song = null;
  return r;
}

async function crLoad() {
  const r = await get('/api/create/state' + (CR.slug ? '?song=' + crEnc(CR.slug) : ''));
  if (r && r.error) {
    if (CR.slug) { CR.slug = ''; LS.set('hx.create.song', ''); return crLoad(); }
    throw new Error(r.error);
  }
  CR.st = crTidy(r);
  return CR.st;
}

async function crParams(mode) {
  if (!mode || !mode.available || CR.par[mode.cmd]) return;
  const r = crObj(await get('/api/create/params?cmd=' + crEnc(mode.cmd)));
  if (r.error) { CR.par[mode.cmd] = {error: r.error, params: [], presets: [], help: ''}; return; }
  r.params = crArr(r.params).filter(p => p && p.name); r.presets = crArr(r.presets).filter(x => x && x.name);
  r.recipes = crArr(r.recipes).filter(x => x && x.name).map(x => Object.assign(x, {input: crObj(x.input), knobs: crArr(x.knobs), steps: crArr(x.steps)}));
  r.presets.forEach(x => { x.values = crObj(x.values); });
  CR.par[mode.cmd] = r;
}

async function createView() {
  try { await crLoad(); } catch (e) { return `<h1>Workshop</h1><p class="bad">${esc(e.message)}</p>`; }
  const song = CR.st.song;
  if (song) { const m = crMode(); if (m) await crParams(m); }
  CR.running = CR.st.job.status === 'running' && CR.st.job.kind === 'create';
  CR.other = CR.st.job.status === 'running' && CR.st.job.kind !== 'create';
  if (CR.running && !CR.since) CR.since = Date.now(); else if (!CR.running) CR.since = 0;
  const takes = crGroupTakes();
  if (!takes.includes(CR.sel)) CR.sel = takes[0] || '';
  return `<div class="cr"><div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap"><h1 style="margin:0">Workshop</h1><a class="btn" href="/daw/#modular" title="Launch HypnoMix Modular Rack (10-module Eurorack synth with Verlet patch cables &amp; P31 CRT)">Open Modular Rack →</a></div>
    <p class="sub">Make new parts, textures and effects for a song, hear every take in the song, and keep what you like. Each tool prints what it would make first and then writes only new files, inside this app's own folder. Nothing goes into your session until you press Land. Made by rule: no AI model, nothing leaves this computer.</p>
    <div id="cr-job">${crJob()}</div>${song ? crSong(song) : crStart()}</div>${crPlayer()}`;
}

// Where the keyboard is, so that a page drawn again puts it back: the control by its id, its data-cr or data-cr-in (a take card by its take).
function crWhere(el) {
  if (!el || !el.closest || !el.closest('.cr')) return null;
  const d = el.dataset || {};
  if (el.id) return {sel: '#' + CSS.escape(el.id)};
  if (d.cr) return {sel: `.cr [data-cr="${CSS.escape(d.cr)}"]`};
  if (d.crIn) return {sel: `.cr [data-cr-in="${CSS.escape(d.crIn)}"]`};
  return null;
}
function crRefocus() {
  const w = CR.focus; CR.focus = null;
  if (!w || (document.activeElement && document.activeElement !== document.body && document.activeElement.closest('.cr'))) return;
  let el = null;
  try { el = document.querySelector(w.sel); } catch (e) { el = null; }
  if (el && !el.disabled && !el.hidden) el.focus({preventScroll: true});
}

function createAfter() {
  const m = $('#main'); if (m && m.querySelector('.cr')) crTick();
  crRefocus();
  if (CR.refocus) {                                    // a key (k, r) re-drew the page: keep the keyboard where it was, on the take
    CR.refocus = false;
    const el = CR.sel && document.querySelector(`.cr .take[data-take="${CSS.escape(CR.sel)}"]`);
    if (el) el.focus({preventScroll: true});
  }
}

// ---------------------------------------------------------------- the job strip and its polling
function crJob() {
  const j = CR.st && CR.st.job;
  if (CR.lost && (!j || j.status === 'idle')) return `<div class="jobstrip bad" role="alert"><b>It did not finish.</b> The app was restarted while this was running. Nothing was kept. <span class="note">Nothing outside this app's folder was changed.</span></div>`;
  if (!j || j.status === 'idle') return '';
  if (j.kind !== 'create') {                          // something else of the app is running: only one job runs at a time
    return j.status === 'running' ? `<div class="jobstrip" role="status"><span class="spin" aria-hidden="true"></span> <b>${esc(j.title)}</b> is running in another part of the app. Making a part waits until it has finished.</div>` : '';
  }
  if (j.status === 'running') {
    const secs = CR.since ? Math.max(0, Math.round((Date.now() - CR.since) / 1000)) : 0;
    return `<div class="jobstrip" role="status"><span class="spin" aria-hidden="true"></span> <b>${esc(j.title)}</b> <span class="note">${esc(j.step)}… ${secs} s</span>
      <button data-cr="stop:">Stop</button><pre>${esc((j.log_tail || []).map(crShort).join('\n'))}</pre></div>`;
  }
  if (j.status === 'failed' && CR.watch) {
    if (/^stopped by you/i.test(j.reason || '')) return `<div class="jobstrip"><b>${esc(j.title)}: stopped.</b> <span class="note">Nothing was kept, and nothing outside this app's folder was changed.</span></div>`;
    return `<div class="jobstrip bad" role="alert"><b>${esc(j.title)}: it did not finish.</b> ${esc(j.reason)} <span class="note">Nothing outside this app's folder was changed.</span></div>`;
  }
  return '';
}

function crTick() {
  clearTimeout(CR.timer);
  if (S.view !== 'create') return;
  if (CR.running || CR.other || CR.watch) CR.timer = setTimeout(crPoll, 1000);
}

async function crPoll() {
  if (S.view !== 'create') return;
  if (CR.polling) return;                     // one ask at a time: a redraw that sets a new timer while one is out does not ask twice
  if (document.hidden) return crTick();       // a hidden tab asks nothing; it asks again when it is shown
  CR.polling = true;
  try {
    const r = await get('/api/create/state' + (CR.slug ? '?song=' + crEnc(CR.slug) : ''), 20000);
    if (r && r.error) return crTick();
    crTidy(r);
    const was = CR.running, wasOther = CR.other;
    CR.st = r;
    CR.running = r.job.status === 'running' && r.job.kind === 'create';
    CR.other = r.job.status === 'running' && r.job.kind !== 'create';
    if (CR.running && !CR.since) CR.since = Date.now(); else if (!CR.running) CR.since = 0;
    if (wasOther && !CR.other) { await render(); return; }            // the other job ended: the buttons work again
    if (CR.running) CR.lost = false;
    if (was && !CR.running) {
      CR.watch = r.job.status === 'failed';
      CR.lost = r.job.status === 'idle';                               // it was running and now nothing is: the app was restarted under the page
      const mkb = document.querySelector('[data-cr="make:"]'), near = !!(mkb && mkb.getBoundingClientRect().top < innerHeight);
      await render();
      if (r.job.status === 'done') {                                   // finished: say so wherever the page is scrolled to, and bring the takes into view if the person is still at the controls
        const makes = /^Make /.test(r.job.title);
        showMsg(makes ? `${r.job.title}: done. The takes are below, under "Takes".` : `${r.job.title}: done.`, 'ok');
        const mk = makes && near && document.querySelector('.cr .mk'); if (mk && mk.scrollIntoView) mk.scrollIntoView({block: 'start'});
      }
      return;
    }
    const el = $('#cr-job'); if (el) el.innerHTML = crJob();
  } catch (e) { /* the next tick tries again */ }
  finally { CR.polling = false; }
  crTick();
}

// ---------------------------------------------------------------- start: songs, a new song, a song you have
function crStart() {
  const s = CR.st;
  const f = CR.form, r = CR.read;
  const mine = s.songs.length ? s.songs.map(x => `<div class="card song"><div class="name">${esc(x.name)} <span class="tag">${x.kind === 'new' ? 'a new song' : 'from a recording'}</span>
      <div class="note">${x.kept} kept · ${x.makes} made</div></div><span class="btns"><button data-cr="open:${esc(x.slug)}">Open</button></span></div>`).join('')
    : '<p class="note">No songs here yet. Start one from a few chords, or choose a recording of a song you have: either way the first thing you see is its lead sheet.</p>';
  const scanned = ((S.state && S.state.scans) || []).filter(x => x.source).slice(0, 6);
  const inp = (key, label, ph) => `<div class="f"><label for="cr-n-${key}">${label}</label><input id="cr-n-${key}" data-cr-in="form.${key}" placeholder="${esc(ph || '')}" value="${esc(f[key])}"></div>`;
  return `<h2>Your songs</h2>${mine}
    <div class="two">
    <div class="card"><h2 style="margin-top:0">Start a new song</h2>
      <p class="note" style="margin-top:0">A few lines make the lead sheet: the tempo, the key, the chords and the form. You can change any chord afterwards.</p>
      ${inp('name', 'Name', 'My new song')}${inp('tempo', 'Tempo (BPM)', '100')}${inp('meter', 'Meter', '4/4')}${inp('key', 'Key', 'A minor')}
      ${inp('chords', 'Chords', 'Am F C G  (one chord a bar), or | Am F | C | G |')}${inp('form', 'Form', 'intro 4, verse 8, chorus 8')}
      <div class="f"><button class="primary" data-cr="newsong:">Make the lead sheet</button></div></div>
    <div class="card"><h2 style="margin-top:0">A song you have</h2>
      <p class="note" style="margin-top:0">The chords, bar lines and the way your players sit against the grid are read from the recording or the session. You check them before anything is made.</p>
      <div class="f"><label>Song</label><span class="path">${esc(r.source) || 'a recording, a Live set, a REAPER project, a HypnoMix Studio session, or a folder of stems'}</span>
        <button data-cr="pick:song:source">Choose…</button><button data-cr="pick:folder:source">Folder…</button></div>
      <div class="f"><label for="cr-r-src">Path</label><input id="cr-r-src" data-cr-in="read.source" placeholder="or paste the path here" value="${esc(r.source)}"></div>
      <div class="f"><label>Mix <span class="note">(optional)</span></label><span class="path">${esc(r.mix) || 'a bounce of the whole song, to hear new parts against'}</span>
        <button data-cr="pick:audio:mix">Choose…</button></div>
      <div class="f"><label for="cr-r-name">Name</label><input id="cr-r-name" data-cr-in="read.name" placeholder="(the file's name)" value="${esc(r.name)}"></div>
      <details><summary>Hints, if you know them (the reader finds them itself otherwise)</summary>
        <div class="f"><label for="cr-r-bpm">Tempo</label><input class="num" id="cr-r-bpm" data-cr-in="read.bpm" placeholder="BPM" value="${esc(r.bpm)}">
          <label for="cr-r-meter" style="min-width:auto">Meter</label><input class="num" id="cr-r-meter" data-cr-in="read.meter" placeholder="4/4" value="${esc(r.meter)}">
          <label for="cr-r-key" style="min-width:auto">Key</label><input class="num" style="width:8em" id="cr-r-key" data-cr-in="read.key" placeholder="A minor" value="${esc(r.key)}"></div></details>
      ${scanned.length ? `<div class="f"><label>Songs you scanned</label>${scanned.map((x, i) => `<button data-cr="use:${i}" title="${esc(x.source)}">${esc(x.source_name || x.name)}</button>`).join(' ')}</div>` : ''}
      <div class="f"><button class="primary" data-cr="readsong:">Read the song</button> <span class="note">Reads only. Your song is not touched.</span></div></div></div>`;
}

// ---------------------------------------------------------------- one song
function crSong(song) {
  const sh = song.sheet || {};
  const kept = song.kept.length ? `<ul class="kept" style="padding-left:20px;margin:6px 0">${song.kept.map(id => {
    const t = song.takes[id];
    return `<li><b>${esc(t.label || t.title)}</b> <span class="note">take ${t.n} · seed ${t.seed}${t.old_sheet ? ' · made before the last change to the lead sheet' : ''}${(t.seen || []).length ? ' · made seeing ' + esc(t.seen.join(', ')) : ''}</span>
      <button data-cr="play:${esc(id)}|part">▶ Play</button> <button data-cr="keep:${esc(id)}|new">Take it out</button></li>`;
  }).join('')}</ul>${crTogether(song)}` : '<p class="note">Nothing yet. Add a part below, listen to its takes, and press Keep on the one you like: it lands here, and every part you make after it is made seeing it.</p>';
  return `<p><button data-cr="back:">← All songs</button> <b style="margin-left:8px">${esc(song.name)}</b>
      <span class="tag">${song.kind === 'new' ? 'a new song' : 'read from a recording'}</span>
      <span class="note" style="margin-left:8px">${song.mb} MB on disk <button class="mini" data-cr="tidy:" title="Deletes the sound of every take you did not keep (a stack's or a texture's sound files too), and what a stopped or failed make left behind. The notes, the reports and your kept parts stay.">free space</button></span>
      <span class="keys" style="margin-left:10px">Keys: <kbd>1</kbd>-<kbd>4</kbd> pick a take · <kbd>space</kbd> plays · <kbd>k</kbd> keeps · <kbd>r</kbd> another take</span></p>
    <div class="sec"><h2>In this song so far</h2></div>${kept}
    ${sh.error ? `<div class="banner bad"><b>The lead sheet is not ready.</b> ${esc(sh.error)}</div>` : crSheet(song, sh)}
    ${sh.error ? '' : crAdd(song, sh) + crMakes(song) + crLand(song)}`;
}

// the kept parts played together as one sketch (hear --parts): from two kept parts on
function crTogether(song) {
  if (song.kept.length < 2) return '';
  const tg = song.together, a = (tg && tg.audio) || {}, cur = !!(tg && tg.current);
  const pb = (kind, label) => `<button data-cr="play:together|${kind}">▶ ${label}</button>`;
  return `<div class="pl" style="margin:4px 0 10px;display:flex;gap:6px;flex-wrap:wrap;align-items:center">
    <button data-cr="together:" ${crBusy() ? 'disabled' : ''}>${tg ? 'Hear them together again' : `Hear the ${song.kept.length} kept parts together`}</button>
    ${cur ? `${a.with ? pb('with', 'Song + all parts') : ''}${a.part ? pb('part', 'Parts alone') : ''}${a.click ? pb('click', 'With click') : ''}<span class="note">${esc(tg.parts.join(', '))}${tg.bars ? ' · bars ' + tg.bars[0] + '-' + tg.bars[1] : ''} · a sketch, not your instruments</span>`
      : tg ? '<span class="note">The kept parts changed since: hear them together again.</span>' : '<span class="note">One sketch of all of them, set against the song. Nothing is written outside this app\'s folder.</span>'}</div>`;
}

function crSheet(song, sh) {
  const c = sh.chart, q = Object.assign({words: [], chords: [], more: 0}, sh.questions);
  if (!c || !Array.isArray(c.bars)) return `<div class="banner bad"><b>The lead sheet could not be shown.</b> Its chart is missing: read the song again, or reload the page.</div>`;
  c.meter = crArr(c.meter).length === 2 ? c.meter : [4, 4]; c.key_changes = crArr(c.key_changes); c.sections = crArr(c.sections);
  c.bars.forEach(b => { b.chords = crArr(b.chords); });
  q.words = crArr(q.words); q.chords = crArr(q.chords); q.chords.forEach(x => { x.alts = crArr(x.alts); });
  const head = `${c.meter[0]}/${c.meter[1]} · ${esc(c.tempo)} · ${esc(c.key)}${c.key_changes.length ? ' (then ' + c.key_changes.map(k => esc(k.key) + ' at bar ' + k.bar).join(', ') + ')' : ''} · ${c.n_bars} bars`;
  const bySec = [];
  c.bars.forEach(b => { const last = bySec[bySec.length - 1]; if (last && last.id === b.section) last.bars.push(b); else bySec.push({id: b.section, bars: [b]}); });
  const secInfo = id => c.sections.find(s => s.id === id);
  const cell = b => {
    if (CR.editBar === b.n) {
      return `<div class="bc edit"><small>bar ${b.n}</small><input id="cr-bar-text" data-cr-in="barText" aria-label="Chords of bar ${b.n}" value="${esc(CR.barText)}"><div><button class="primary" data-cr="barok:${b.n}">Set</button><button data-cr="barno:">Cancel</button></div></div>`;
    }
    const ch = b.chords.length ? b.chords.map(x => `<span class="ch ${x.none ? 'none' : x.conf >= 0.85 ? '' : x.conf >= 0.6 ? 'maybe' : 'doubt'}${x.mine ? ' mine' : ''}" title="${x.none ? 'no chord' : crPct(x.conf) + ' percent sure' + (x.mine ? ' (you set it)' : '')}">${esc(x.label)}${!x.none && x.conf < 0.6 ? '?' : ''}</span>`).join('') : '<span class="ch none">-</span>';
    return `<button class="bc" data-cr="bar:${b.n}" title="Change the chords of bar ${b.n}"><small>bar ${b.n}</small>${ch}</button>`;
  };
  const grid = bySec.map(g => {
    const s = secInfo(g.id);
    return `<div class="sechead"><b>${esc(s ? s.name : g.id)}</b>${s ? ` · bars ${s.bar0}-${s.bar1} · energy ${Number(s.energy).toFixed(2)}${s.chorus ? ' · chorus-like' : ''}` : ''}</div><div class="bars">${g.bars.map(cell).join('')}</div>`;
  }).join('');
  const words = q.words.length ? q.words.map(w => `<li class="${w.first ? 'first' : ''}">${esc(w.text)}<br>${crAnswers(w)}</li>`).join('') : '';
  const chq = q.chords.map(x => `<li>Bar ${x.bar}: <b>${esc(x.label)}</b> <span class="note">${crPct(x.conf)}% sure</span><br>
      ${x.alts.map(a => `<button data-cr="choose:${x.bar}|${x.tw}|${esc(a.label)}">${esc(a.label)} <span class="note">${crPct(a.conf)}%</span></button>`).join('')}
      <button data-cr="choose:${x.bar}|${x.tw}|${esc(x.label)}">${esc(x.label)} is right</button></li>`).join('');
  const qs = (words || chq) ? `<h3 style="margin:16px 0 4px;font-size:1rem">Questions the reader has</h3><ol class="qs">${words}${chq}</ol>${q.more ? `<p class="note">${q.more} more chord${q.more === 1 ? '' : 's'} it was less sure of: click a bar in the chart to change it.</p>` : ''}` : '';
  const appr = sh.approved
    ? `<p class="ok"><b>Checked.</b> You said this lead sheet is right. <button data-cr="approve:0">Take that back</button></p>`
    : `<div class="banner"><b>A draft.</b> The tools refuse chords they were not sure of until you have looked. Read the chart, fix a bar by clicking it, answer the questions, then: <button class="primary" data-cr="approve:1">I have checked this</button></div>`;
  return `<div class="sec"><h2>The lead sheet</h2><span class="note">${head}</span></div>
    <p style="margin:2px 0 8px">${esc(sh.feel)}</p>
    <div class="legend note"><span>Chord colour:</span><span>plain: sure</span><span class="ch maybe">amber: fairly sure</span><span class="ch doubt">red with ?: a question</span><span>click a bar to change it</span></div>
    ${grid}${qs}${crFix(song, sh)}${appr}`;
}

// the answers to one question of the reader, as buttons (the key question: the keys it chose between)
function crAnswers(w) {
  const b = (v, label) => `<button data-cr="answer:${w.n}|${esc(v)}">${esc(label)}</button>`;
  const opts = (w.options || []).map(o => b(o, o)).join('');
  const ok = {key: '', role: b('ok', 'Leave it as it is'), bars: b('ok', 'The bar lines are right'), sections: b('ok', 'The sections are right')}[w.kind];
  return opts + (ok === undefined ? b('ok', 'I have checked this') : ok);
}

// correct the key or name a section of some bars; read the song again with a hint
function crFix(song, sh) {
  const f = CR.fix, a = CR.again;
  const row = (k, label, ph, w) => `<input class="num" style="width:${w || 7}em" data-cr-in="fix.${k}" aria-label="${label}" placeholder="${ph}" value="${esc(f[k])}">`;
  const again = song.kind === 'existing' && song.source ? `<details><summary>The bar lines or tempo look wrong? Read the song again with a hint</summary>
      <div class="f"><label for="cr-a-bpm">Tempo</label><input class="num" id="cr-a-bpm" data-cr-in="again.bpm" placeholder="BPM" value="${esc(a.bpm)}">
        <label for="cr-a-meter" style="min-width:auto">Meter</label><input class="num" id="cr-a-meter" data-cr-in="again.meter" placeholder="4/4" value="${esc(a.meter)}">
        <label for="cr-a-key" style="min-width:auto">Key</label><input class="num" style="width:8em" id="cr-a-key" data-cr-in="again.key" placeholder="A minor" value="${esc(a.key)}">
        <button data-cr="reread:" ${crBusy() ? 'disabled' : ''}>Read it again</button></div>
      <p class="note" style="margin:0">It makes a second song beside this one; nothing here is changed.</p></details>` : '';
  return `<details><summary>Correct the key or a section</summary>
      <div class="f"><label>Key of bars</label>${row('kb', 'bars of the key', '9-16')} ${row('kt', 'the key', 'C major', 9)}<button data-cr="setkey:">Set the key</button></div>
      <div class="f"><label>Section of bars</label>${row('sb', 'bars of the section', '13-20')} ${row('sn', 'the section name', 'chorus', 9)}<button data-cr="setsec:">Name the section</button></div>
      <p class="note" style="margin:0">Each change is a new version of the lead sheet, and the sheet then needs checking again.</p></details>${again}`;
}

// ---------------------------------------------------------------- add a part
function crVal(cmd, p) {
  const v = (CR.vals[cmd] || {})[p.name];
  if (v !== undefined) return v;
  const pr = ((CR.par[cmd] || {}).presets || []).find(x => x.name === CR.preset[cmd]);
  if (pr && pr.values[p.name] !== undefined) return pr.values[p.name];
  return p.default;
}

function crParamRow(cmd, p) {
  const v = crVal(cmd, p), touched = (CR.vals[cmd] || {})[p.name] !== undefined, id = 'crp-' + p.name;
  const at = `data-cr-in="par:${esc(p.name)}"`;
  let ctl;
  if (p.kind === 'bool') ctl = `<input type="checkbox" id="${id}" ${at} ${v ? 'checked' : ''}>`;
  else if (p.kind === 'choice') ctl = `<select id="${id}" ${at}>${(p.choices || []).map(c => `<option ${String(c) === String(v) ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select>`;
  else if (p.kind === 'float' || p.kind === 'int') {
    const rng = p.min != null && p.max != null;
    ctl = `${rng ? `<input type="range" id="${id}" min="${p.min}" max="${p.max}" step="${p.step || (p.kind === 'int' ? 1 : 'any')}" value="${v}" ${at} aria-label="${esc(p.name)}">` : ''}<input type="number" class="num" ${rng ? '' : `id="${id}"`} ${p.min != null ? `min="${p.min}"` : ''} ${p.max != null ? `max="${p.max}"` : ''} step="${p.step || (p.kind === 'int' ? 1 : 'any')}" value="${v}" ${at} aria-label="${esc(p.name)} (number)">`;
  } else ctl = `<input type="text" id="${id}" ${at} value="${esc(v)}">`;
  const dflt = p.kind === 'bool' ? (p.default ? 'on' : 'off') : String(p.default === '' ? 'empty' : p.default);
  return `<div class="prm${touched ? ' on' : ''}" data-prm="${esc(p.name)}"><label for="${id}">${esc(p.name.replace(/_/g, ' '))}${p.unit ? ` <span class="note">${esc(p.unit)}</span>` : ''}</label>
    <div class="ctl">${ctl}<button class="mini" data-cr="reset:${esc(p.name)}" ${touched ? '' : 'hidden'}>reset</button></div>
    <div class="hint">${esc(p.help)} <span class="note">(starts at ${esc(dflt)})</span></div></div>`;
}

// True when the source picker said this song has nothing for the tool to work on: then there is no Make button to press.
const crNoSource = h => h.indexOf('banner bad') >= 0;

function crSourceHTML(song, mode, need) {
  need = need === undefined ? mode.src : need;
  if (!need) return '';
  const opts = [];
  if (need === 'optional') opts.push(['none', 'Nothing: it makes its own sound']);
  if (song.has_audio) opts.push(['song', "The song's own recording"]);
  if (need !== 'song') {
    song.kept.forEach(id => opts.push(['part:' + id, (song.takes[id].label || song.takes[id].title) + ' (a kept part, as a sketch)']));
    opts.push(['file', 'An audio file…']);
  }
  if (!opts.length || (need !== 'optional' && !opts.some(o => o[0] !== 'none'))) return need === 'song'
    ? `<div class="banner bad">This one cuts loops out of the song's own recording, and this song has none. Read the song from a recording to use it, or use "make" to build loops from the lead sheet.</div>`
    : `<div class="banner bad">This one works on a recording and this song has none. Choose a mix when you read a song, or keep a part first.</div>`;
  const key = CR.src.kind === 'part' ? 'part:' + CR.src.take : CR.src.kind;
  const cur = opts.find(o => o[0] === key) ? key : opts[0][0];
  if (cur !== key) { const [k, t] = cur.split(':'); CR.src = {kind: k, take: t || '', path: CR.src.path}; }
  return `<div class="f"><label for="cr-src">Work on</label><select id="cr-src" data-cr-in="srcsel">${opts.map(o => `<option value="${esc(o[0])}" ${o[0] === cur ? 'selected' : ''}>${esc(o[1])}</option>`).join('')}</select></div>
    ${CR.src.kind === 'file' ? `<div class="f"><label for="cr-srcp">File</label><input id="cr-srcp" data-cr-in="srcpath" placeholder="the path of an audio file" value="${esc(CR.src.path)}"><button data-cr="pick:audio:srcpath">Choose…</button></div>` : ''}`;
}

// The part a Sampler plays: one of the song's kept parts that has notes, or a .mid file. '' when it is chosen, else the reason Make waits.
function crPartHTML(song, mode) {
  if (!mode.part) return {html: '', why: ''};
  const kept = song.kept.filter(id => song.takes[id].mid && !song.takes[id].each);
  const opts = kept.map(id => ['part:' + id, (song.takes[id].label || song.takes[id].title) + ' (a kept part)']);
  opts.push(['file', 'A .mid file…']);
  const key = CR.part.kind === 'part' ? 'part:' + CR.part.take : 'file';
  const cur = opts.find(o => o[0] === key) ? key : opts[0][0];
  if (cur !== key) { const [k, t] = cur.split(':'); CR.part = {kind: k, take: t || '', path: CR.part.path}; }
  const why = CR.part.kind === 'file' ? (CR.part.path.trim() ? '' : 'Keep a Drums, Bass, Pad... part first, or choose a .mid file to play on the sound.') : '';
  return {why, html: `<div class="f"><label for="cr-part">Play the part</label><select id="cr-part" data-cr-in="partsel">${opts.map(o => `<option value="${esc(o[0])}" ${o[0] === cur ? 'selected' : ''}>${esc(o[1])}</option>`).join('')}</select></div>
    ${CR.part.kind === 'file' ? `<div class="f"><label for="cr-partp">File</label><input id="cr-partp" data-cr-in="partpath" placeholder="the path of a .mid file" value="${esc(CR.part.path)}"><button data-cr="pick:midi:partpath">Choose…</button></div>` : ''}`};
}

function crRecipe(song, sh, mode, pp) {
  const rs = pp.recipes || [];
  if (!rs.length) return '<p class="note">This build has no recipes.</p>';
  const r = rs.find(x => x.name === CR.recipe) || null;
  const chips = `<div class="chips">${rs.map(x => `<button class="${r && r.name === x.name ? 'on' : ''}" data-cr="recipe:${esc(x.name)}" title="${esc(x.title)}">${esc(x.name.replace(/-/g, ' '))}</button>`).join('')}</div>`;
  if (!r) return `<p class="note">A recipe is a short chain of Workshop tools with starting settings, written down as data. Choose one.</p>${chips}`;
  const need = r.input.kind === 'none' ? null : r.input.required ? 'audio' : 'optional';
  const sets = CR.sets[r.name] || {};
  const src = crSourceHTML(song, mode, need);
  const knobs = crArr(r.knobs).map(k => `<div class="prm${sets[k.name] ? ' on' : ''}"><label for="crk-${esc(k.name)}">${esc(k.name)}</label><div class="ctl"><input type="text" id="crk-${esc(k.name)}" data-cr-in="set:${esc(k.name)}" value="${esc(sets[k.name] || '')}" placeholder="its own starting value"></div><div class="hint">${esc(k.help)}</div></div>`).join('');
  return `${chips}<p style="margin:6px 0"><b>${esc(r.title)}.</b> ${esc(r.description)}</p>
    <p class="note">The steps: ${crArr(r.steps).map(x => esc(x.id) + ' (' + esc(x.tool) + ')').join(', ')}. ${r.input.kind === 'none' ? 'It needs no recording.' : 'It works on ' + esc(r.input.text) + (r.input.required ? '' : ' (optional)') + '.'}</p>
    ${src}${knobs ? `<details><summary>Settings (${r.knobs.length}): leave empty to keep the recipe's own</summary>${knobs}</details>` : ''}
    ${crNoSource(src) ? '' : crMakeRow(sh)}`;
}

function crMakeRow(sh) {
  const need = !sh.ready && !CR.st.song.sheet.approved;
  const m = crMode(), each = !!(m && m.each);
  return `<div class="f" style="margin-top:12px"><label for="cr-nt">${each ? 'Variations' : 'Takes'}</label><input type="number" class="num" id="cr-nt" min="1" max="8" value="${CR.ntakes}" data-cr-in="ntakes">
          <label for="cr-seed" style="min-width:auto">Seed</label><input type="number" class="num" id="cr-seed" min="1" value="${CR.seed}" data-cr-in="seed">
          <label for="cr-hb" style="min-width:auto">Hear bars</label><input class="num" style="width:8em" id="cr-hb" list="cr-hb-l" placeholder="where it plays most" title="The bars to hear the part in, like 9-16 (at most 16 bars). Empty: the stretch where the part is busiest, leaning to a chorus. The list offers each section of the song." value="${esc(CR.hearBars)}" data-cr-in="hearBars">
          <datalist id="cr-hb-l">${hearOptions(sh)}</datalist>
          ${need ? `<label style="min-width:auto"><input type="checkbox" data-cr-in="draft" ${CR.draft ? 'checked' : ''}> go ahead as a draft</label>` : ''}</div>
        ${need ? '<p class="note" style="margin:0">The lead sheet is a draft with chords the reader was not sure of. Check it above, or tick "go ahead as a draft".</p>' : ''}
        ${m && m.src && !m.each && m.special !== 'recipe' ? '<p class="note" style="margin:4px 0 0">Every take of a sound is a sound file of its own: about 16 MB a minute of the recording, and a stack keeps several files per take. "free space" above deletes the ones you do not keep.</p>' : ''}
        <div class="f"><button class="primary" data-cr="make:" ${crBusy() ? 'disabled' : ''}>${crMakeLabel()}</button>
          <span class="note">${each ? "The tool prints what it would make first (nothing written), then writes new files in this app's folder. Every loop comes back as a card of its own: play it, keep it or set it aside." : "The tool prints what it would make first (nothing written), then writes new files in this app's folder and sets each take against the song."}</span></div>`;
}

function crMakeLabel() {
  const m = crMode();
  if (m && m.each) return CR.ntakes > 1 ? `Make the loops, ${CR.ntakes} variations of each` : 'Make the loops';
  return `Make ${CR.ntakes} take${CR.ntakes === 1 ? '' : 's'}`;
}

// the sections of the song as bars to hear (what the hear tool takes: at most 16 bars): the list the "Hear bars" box offers
function hearOptions(sh) {
  const secs = (sh.chart && sh.chart.sections) || [];
  return secs.map(s => `<option value="${s.bar0}-${Math.min(s.bar1, s.bar0 + 15)}">${esc(s.name)}${s.chorus ? ' (chorus-like)' : ''}, energy ${Number(s.energy).toFixed(2)}</option>`).join('');
}

function crAdd(song, sh) {
  const cards = CR.st.cards;
  const grid = cards.map(c => `<button class="pcard${c.id === CR.card ? ' on' : ''}" data-cr="card:${esc(c.id)}" ${c.available ? '' : 'disabled'} title="${esc(c.available ? c.about : c.why)}"><b>${esc(c.title)}</b><span>${esc(c.available ? c.about : 'not built in this version yet')}</span></button>`).join('');
  const card = crCard();
  let panel = '<p class="note">Choose a part. Its controls appear here, built from what that tool can do.</p>';
  if (card) {
    const mode = crMode(), pp = mode ? CR.par[mode.cmd] : null;
    const tabs = card.modes.length > 1 ? `<div class="chips">${card.modes.map(m => `<button class="${m.id === mode.id ? 'on' : ''}" data-cr="mode:${esc(m.id)}" ${m.available ? '' : 'disabled'}>${esc(m.label)}</button>`).join('')}</div>` : '';
    let body = '';
    if (!mode || !mode.available) body = `<p class="note">${esc((mode && mode.why) || card.why)}</p>`;
    else if (!pp || pp.error) body = `<p class="bad">${esc(pp ? pp.error : 'loading…')}</p>`;
    else if (mode.special === 'recipe') body = crRecipe(song, sh, mode, pp);
    else {
      const ps = pp.params, main = ps.slice(0, 8), more = ps.slice(8);
      const presets = pp.presets.length ? `<div class="note" style="margin-top:10px">Starting points <span class="note">(anything you set yourself wins)</span></div><div class="chips">${pp.presets.map(x =>
        `<button class="${CR.preset[mode.cmd] === x.name ? 'on' : ''}" data-cr="preset:${esc(x.name)}" title="${esc(x.desc)}">${esc(x.name.replace(/-/g, ' '))}</button>`).join('')}</div>` : '';
      const help = (pp.help || '').split('\n\n').map(h => `<p class="note" style="margin:4px 0">${esc(h)}</p>`).join('');
      const src = crSourceHTML(song, mode), pt = crPartHTML(song, mode);
      body = `${help}${src}${pt.html}${presets}<div style="margin-top:8px">${main.map(p => crParamRow(mode.cmd, p)).join('')}</div>
        ${more.length ? `<details><summary>More controls (${more.length})</summary>${more.map(p => crParamRow(mode.cmd, p)).join('')}</details>` : ''}
        ${crNoSource(src) ? '' : pt.why ? `<p class="note">${esc(pt.why)}</p>` : crMakeRow(sh)}`;
    }
    panel = `<div class="card" style="margin-top:12px"><h3 style="margin:0 0 4px">${esc(card.title)}</h3>${tabs}${body}</div>`;
  }
  return `<div class="sec"><h2>Add a part</h2></div><div class="pcards">${grid}</div>${panel}`;
}

// ---------------------------------------------------------------- takes
function crGroupTakes() {
  const song = CR.st && CR.st.song; if (!song) return [];
  const mk = song.makes.filter(m => m.takes && m.takes.length).slice(-1)[0];
  return mk ? mk.takes.filter(id => song.takes[id] && song.takes[id].state !== 'rejected') : [];
}

function crInfo(t) {
  const bits = [`seed ${t.seed}`];
  const files = crArr(t.files);
  const mid = files.find(f => f && f.kind === 'mid'); if (mid && mid.detail && mid.detail.notes != null) bits.push(mid.detail.notes + ' notes');
  const wav = files.find(f => f && f.kind === 'wav'); if (wav && wav.detail && wav.detail.seconds != null) bits.push(Number(wav.detail.seconds).toFixed(1) + ' s');
  if (t.lock && t.lock.length) bits.push('bars kept: ' + t.lock.join(','));
  return bits.join(' · ');
}

// the other kept takes of the same part (a second Pad is kept beside the first, never in its place)
function crTwins(id) {
  const song = CR.st && CR.st.song, t = song && song.takes[id]; if (!t || t.each) return [];
  return song.kept.filter(k => k !== id && song.takes[k] && song.takes[k].card === t.card && !song.takes[k].each).map(k => song.takes[k]);
}

function crTakeCard(song, t) {
  const a = t.audio || {}, playing = CR.now && CR.now.id === t.id && CR.audio && !CR.audio.paused;
  const pb = (kind, label) => `<button data-cr="play:${esc(t.id)}|${kind}" class="${playing && CR.now.kind === kind ? 'on' : ''}">▶ ${label}</button>`;
  const hasPart = a.part || t.wav;
  const kept = t.state === 'kept';
  return `<div class="take${kept ? ' kept' : ''}${CR.sel === t.id ? ' sel' : ''}" data-take="${esc(t.id)}" data-cr="sel:${esc(t.id)}" tabindex="0">
    <div class="th"><b>${t.name ? esc(t.name) : 'Take ' + t.n}</b><span class="note">${esc(crInfo(t))}</span></div>
    ${kept ? '<div class="ok" style="font-size:.88rem">Kept</div>' : ''}${kept && crTwins(t.id).length ? `<div class="note">${crTwins(t.id).map(x => esc(x.label || x.title) + ' (take ' + x.n + ')').join(', ')} is kept too: landing puts both in. <button class="mini" data-cr="keep:${esc(crTwins(t.id)[0].id)}|new">Take that one out</button></div>` : ''}${t.old_sheet ? '<div class="note">made before the last change to the lead sheet</div>' : ''}
    ${t.sketch ? '<div class="note">a sketch, not your instrument</div>' : ''}${t.tidied ? '<div class="note">its sound was cleared to save space (the notes are kept)</div>' : ''}
    <div class="pl">${a.with ? pb('with', song.has_audio ? 'Song + part' : 'Kept parts + this') : ''}${hasPart ? pb('part', t.each ? 'Play the loop' : 'Part alone') : ''}${a.click ? pb('click', 'With click') : ''}${!a.with && !hasPart ? '<span class="note">no sound for this take</span>' : ''}</div>
    ${!a.with && hasPart && !t.each ? '<div class="note">It could not be set against the song, so only its own sound plays.</div>' : ''}${t.each ? '<div class="note">a loop plays on its own, not set against the song</div>' : ''}
    <details ${CR.open[t.id] ? 'open' : ''} data-cr-det="${esc(t.id)}"><summary>What it plays</summary><pre>${esc(t.preview)}</pre></details>
    <div class="ac"><button class="${kept ? '' : 'primary'}" data-cr="keep:${esc(t.id)}|${kept ? 'new' : 'kept'}">${kept ? 'Kept (take out)' : 'Keep'}</button>
      <button data-cr="keep:${esc(t.id)}|rejected">Not this one</button>${t.each ? '' : `<button data-cr="reroll:${esc(t.id)}" ${crBusy() ? 'disabled' : ''}>Another take</button>`}</div>
    ${t.each ? '' : `<div class="f" style="margin:6px 0 0"><label for="cr-lk-${esc(t.id)}" style="min-width:auto;font-size:.8rem">keep bars</label><input class="num" id="cr-lk-${esc(t.id)}" placeholder="1-4" value="${esc(CR.lockBars[t.id] || '')}" data-cr-in="lock:${esc(t.id)}" title="Another take that keeps these bars of this one, like 1-4 or 3,4,9-12"></div>`}</div>`;
}

function crMakes(song) {
  const ms = song.makes.slice().reverse();
  if (!ms.length) return `<div class="sec"><h2>Takes</h2></div><p class="note">Nothing made yet. Choose a part above and press Make: the takes appear here, each with play buttons.</p>`;
  const out = ms.map(m => {
    const sets = Object.entries(m.values || {}).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(', ');
    const head = `<h3>${esc(m.title)} <span class="note">seed ${m.seed}${m.preset ? ' · starting point ' + esc(m.preset) : ''}${sets ? ' · ' + esc(sets) : ''}${m.source ? ' · on ' + esc(m.source) : ''}${m.lock ? ' · keeping bars ' + esc(m.lock) : ''}${(m.seen || []).length ? ' · made seeing ' + esc(m.seen.join(', ')) : ''}</span></h3>`;
    if (m.status === 'running') return `<div class="mk">${head}<p class="note"><span class="spin" aria-hidden="true"></span> making it…</p></div>`;
    if (m.status === 'failed') return `<div class="mk">${head}<p class="bad">It did not finish: ${esc(m.reason)}</p></div>`;
    const ts = (m.takes || []).map(id => song.takes[id]).filter(t => t && t.state !== 'rejected');
    const aside = (m.takes || []).map(id => song.takes[id]).filter(t => t && t.state === 'rejected');
    return `<div class="mk">${head}<div class="takes">${ts.map(t => crTakeCard(song, t)).join('')}</div>
      ${aside.length ? `<details><summary>${aside.length} set aside</summary>${aside.map(t => `<p class="note">Take ${t.n} <button class="mini" data-cr="keep:${esc(t.id)}|new">bring it back</button></p>`).join('')}</details>` : ''}
      ${m.report ? `<details ${CR.open['r' + m.id] ? 'open' : ''} data-cr-det="r${m.id}"><summary>The report it printed first</summary><pre class="rep">${esc(m.report)}</pre></details>` : ''}</div>`;
  }).join('');
  return `<div class="sec"><h2>Takes</h2><span class="note">Press 1-${Math.max(1, crGroupTakes().length)} to pick one, space to play it.</span></div>
    ${song.has_audio ? '' : '<p class="note" style="margin-top:0">This song has no recording, so a part is heard over a quiet click and the parts you have kept so far (all as sketches).</p>'}${out}`;
}

// ---------------------------------------------------------------- land
function crLand(song) {
  if (!song.kept.length) return '';
  const L = song.land || {}, ready = CR.st.tools && CR.st.tools.land;
  const src = song.source || '', cur = !!(L.current && L.report && (L.to || 'files') === CR.landTo);
  const where = /\.(als|rpp)$/i.test(src) ? 'session' : /\.ardour$/i.test(src) ? 'ardour' : song.kind === 'new' ? 'new' : '';
  const dirOf = p => String(p).replace(/[\/\\][^\/\\]*$/, '');
  const names = song.kept.map(id => esc((song.takes[id] || {}).label || (song.takes[id] || {}).title || id)).join(', ');
  let body = '';
  if (!ready) body = '<p class="note">hypnomix land is not part of this build yet, so the kept parts cannot be placed from here. Their files are in this song\'s folder, each take as MIDI or WAV.</p>';
  else {
    body = `<p class="note" style="margin-top:0">Landing places ${names} as new files in <code>${esc(song.land_dir || "this song's folder")}</code>, inside this app's folder. The first button only shows what it will write and where; nothing is written until you press the second.</p>
      ${where === 'session' || where === 'new' ? `<div class="f"><label style="min-width:auto"><input type="radio" name="cr-to" data-cr-in="landto:files" ${CR.landTo === 'files' ? 'checked' : ''}> Only files, inside this app's folder</label>
        <label style="min-width:auto"><input type="radio" name="cr-to" data-cr-in="landto:auto" ${CR.landTo === 'auto' ? 'checked' : ''}> ${where === 'new'
          ? "Files, and a new REAPER project built from this song's lead sheet (also inside this app's folder)"
          : 'Files, and a new copy of my session beside the original (your session is not changed)'}</label></div>
        ${where === 'session' && CR.landTo === 'auto' ? `<p class="note">That copy is the one thing written outside this app's folder: it goes into <code>${esc(dirOf(src))}</code>, beside your original, named "… (hypnomix land)" (a name already taken gets a number, so nothing is written over). The first button shows its exact path. Your original is not touched, and hypnomix has not opened the copy in your program: only your program can say it opens.</p>` : ''}
        ${where === 'new' && CR.landTo === 'auto' ? '<p class="note">The project is made from the lead sheet alone (its tempo, its bars, a marker at each section, one track per kept part). HypnoMix has not opened it in REAPER: only REAPER can say it opens.</p>' : ''}` : where === 'ardour' ? '<p class="note">An HypnoMix Studio session gets the files and a page saying where each belongs; HypnoMix does not write a HypnoMix Studio session.</p>' : ''}
      <div class="f"><button data-cr="land:report" ${crBusy() ? 'disabled' : ''}>Show what will be written</button>
      ${cur ? `<button class="primary" data-cr="land:write" ${crBusy() ? 'disabled' : ''}>Write these files</button>` : ''}</div>
      ${cur ? `<pre class="rep">${esc(L.report)}</pre>` : L.report ? '<p class="note">The parts or the choice changed since the last report: show it again.</p>' : ''}
      ${L.written ? `<p class="ok"><b>Written</b>${L.folder ? ' into <code>' + esc(L.folder) + '</code>' : ''}.${(L.made || []).length ? ' The files: ' + L.made.map(n => /\.(rpp|als)$/i.test(n) ? '<b>' + esc(n) + '</b> (a project you can open)' : esc(n)).join(', ') + '.' : ''}</p><pre class="rep">${esc(L.written)}</pre>` : ''}`;
  }
  return `<div class="sec"><h2>Land the kept parts</h2></div><div class="card">${body}</div>`;
}

// ---------------------------------------------------------------- the player
function crPlayer() {
  const n = CR.now;
  return `<div class="crbar" id="cr-bar" ${n && CR.slug ? '' : 'hidden'}><button data-cr="pp:" id="cr-pp">${CR.audio && !CR.audio.paused ? 'Pause' : 'Play'}</button><span id="cr-now">${n ? esc(n.label) : ''}</span>
    <input type="range" id="cr-seek" min="0" max="1000" value="0" data-cr-in="seek" aria-label="Position"><span class="t" id="cr-t"></span></div>`;
}
const crClock = s => isFinite(s) ? Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0') : '0:00';
function crPlayState() {
  const a = CR.audio, pp = $('#cr-pp'), bar = $('#cr-bar');
  if (bar && CR.now) bar.hidden = false;
  if (pp && a) pp.textContent = a.paused ? 'Play' : 'Pause';
  document.querySelectorAll('.cr .pl button').forEach(b => {
    const [id, kind] = (b.dataset.cr || '').replace(/^play:/, '').split('|');
    b.classList.toggle('on', !!(CR.now && a && !a.paused && CR.now.id === id && CR.now.kind === kind));
  });
}
function crTime() {
  const a = CR.audio; if (!a) return;
  const s = $('#cr-seek'), t = $('#cr-t');
  if (s && a.duration) s.value = Math.round(1000 * a.currentTime / a.duration);
  if (t) t.textContent = crClock(a.currentTime) + ' / ' + crClock(a.duration);
}
function crPlay(id, kind) {
  const song = CR.slug, t = id === 'together' ? {label: 'The kept parts together', title: 'together', n: ''} : crTakeOf(id); if (!t) return;
  const url = `/api/create/audio?song=${crEnc(song)}&take=${crEnc(id)}&kind=${crEnc(kind)}`;
  if (!CR.audio) {
    CR.audio = new Audio();
    ['play', 'pause', 'ended'].forEach(ev => CR.audio.addEventListener(ev, crPlayState));
    CR.audio.addEventListener('timeupdate', crTime);
  }
  const a = CR.audio;
  if (CR.now && CR.now.url === url) { if (a.paused) a.play().catch(() => {}); else a.pause(); return; }
  const what = {with: 'song + part', part: 'part alone', click: 'with a click'}[kind] || kind;
  a.pause(); a.src = url; CR.now = {url, id, kind, label: id === 'together' ? `${t.label}: ${what}` : `${t.label || t.title}, take ${t.n}: ${what}`};
  const nowEl = $('#cr-now'); if (nowEl) nowEl.textContent = CR.now.label;
  // Safari rejects play() with AbortError when the next take is clicked before this one starts: not a fault to show
  const pr = a.play(); if (pr && pr.catch) pr.catch(e => { if (!(e && e.name === 'AbortError') && CR.now && CR.now.url === url) showMsg('The sound could not be played: ' + ((e && e.message) || e)); });
  crPlayState();
}
setInterval(() => { if (S.view !== 'create' && CR.audio && !CR.audio.paused) CR.audio.pause(); }, 1000);

// ---------------------------------------------------------------- actions
function crSelect(id) {
  CR.sel = id;
  document.querySelectorAll('.cr .take').forEach(el => el.classList.toggle('sel', el.dataset.take === id));
  const el = document.querySelector(`.cr .take[data-take="${CSS.escape(id)}"]`); if (el && el.scrollIntoView) el.scrollIntoView({block: 'nearest'});
}

async function crMake() {
  const song = CR.st.song, card = crCard(), mode = crMode();
  const body = {song: song.slug, card: card.id, mode: mode.id, values: CR.vals[mode.cmd] || {}, preset: CR.preset[mode.cmd] || null,
    seed: CR.seed, takes: CR.ntakes, hear_bars: CR.hearBars, draft: CR.draft};
  if (mode.special === 'recipe') { body.recipe = CR.recipe; body.sets = CR.sets[CR.recipe] || {}; body.values = {}; }
  const rr = mode.special === 'recipe' ? (((CR.par[mode.cmd] || {}).recipes || []).find(x => x.name === CR.recipe) || {input: {kind: 'any'}}) : null;
  const hasSrc = rr ? rr.input.kind !== 'none' : !!mode.src;
  if (hasSrc) body.source = CR.src.kind === 'part' ? {kind: 'part', take: CR.src.take} : CR.src.kind === 'file' ? {kind: 'file', path: CR.src.path} : CR.src.kind === 'none' ? {kind: 'none'} : {kind: 'song'};
  if (mode.part) body.part = CR.part.kind === 'file' ? {kind: 'file', path: CR.part.path} : {kind: 'part', take: CR.part.take};
  CR.lost = false;
  await post('/api/create/make', body);
  CR.watch = true; CR.seed = CR.seed + 1; await render();
}

const CR_KEEPS_PLACE = ['card', 'mode', 'preset', 'recipe', 'reset', 'use', 'approve', 'setkey', 'setsec'];   // a choice that is still on the page afterwards (not play or keep: space plays after those)
// What asks the app to change something: one at a time, so a double-click (or k pressed twice) keeps, lands or reads once.
const CR_ONCE = ['newsong', 'readsong', 'pick', 'answer', 'setkey', 'setsec', 'reread', 'tidy', 'together', 'keep', 'reroll', 'barok', 'choose', 'approve', 'land'];
async function crAct(b) {
  const i = b.dataset.cr.indexOf(':'), act = b.dataset.cr.slice(0, i), arg = b.dataset.cr.slice(i + 1);
  if (CR_ONCE.includes(act)) {
    if (CR.acting) return;
    CR.acting = true;
    try { return await crActNow(b, act, arg); } finally { CR.acting = false; }
  }
  return crActNow(b, act, arg);
}
async function crActNow(b, act, arg) {
  const song = CR.st && CR.st.song;
  const needSong = ['answer', 'setkey', 'setsec', 'reread', 'tidy', 'together', 'keep', 'reroll', 'bar', 'barok', 'choose', 'approve', 'land'];
  if (!song && needSong.includes(act)) return render();          // the song went away under the click: draw what is there now
  if (CR_KEEPS_PLACE.includes(act)) CR.focus = crWhere(b);         // these draw the page again: the keyboard goes back to the same control
  if (b.blur && act !== 'sel') b.blur();                           // so the space bar plays, it does not press this button again
  try {
    if (act === 'sel') { crSelect(arg); return; }
    if (act === 'open') { crLeave(); CR.slug = arg; LS.set('hx.create.song', arg); return render(); }
    if (act === 'back') { crLeave(); CR.slug = ''; LS.set('hx.create.song', ''); return render(); }
    if (act === 'newsong') { const r = await post('/api/create/sheet', Object.assign({op: 'new'}, CR.form)); if (!r || !r.song) throw new Error('HypnoMix did not say which song it made: reload the page.'); crLeave(); CR.slug = r.song; LS.set('hx.create.song', r.song); return render(); }
    if (act === 'readsong') {
      const r = await post('/api/create/sheet', Object.assign({op: 'read'}, CR.read));
      if (!r || !r.song) throw new Error('HypnoMix did not say which song it read: reload the page.');
      crLeave(); CR.slug = r.song; LS.set('hx.create.song', r.song); CR.watch = true; return render();
    }
    if (act === 'pick') {
      const [kind, field] = arg.split(':'); const r = await post('/api/pick', {kind});
      if (r.path) { if (field === 'srcpath') CR.src.path = r.path; else if (field === 'partpath') CR.part.path = r.path; else CR.read[field] = r.path; return render(); }
      return;
    }
    if (act === 'use') { const x = ((S.state && S.state.scans) || []).filter(s => s.source)[+arg]; if (x) { CR.read.source = x.source; CR.read.name = ''; render(); } return; }
    if (act === 'card') { CR.card = arg; CR.mode = ''; const m = crMode(); CR.ntakes = m ? m.takes : 4; return render(); }
    if (act === 'mode') { CR.mode = arg; const m = crMode(); CR.ntakes = m ? m.takes : 4; return render(); }
    if (act === 'answer') { const k = arg.indexOf('|'); await post('/api/create/sheet', {op: 'answer', song: song.slug, n: +arg.slice(0, k), answer: arg.slice(k + 1)}); return render(); }
    if (act === 'setkey') { await post('/api/create/sheet', {op: 'set', what: 'key', song: song.slug, bars: CR.fix.kb, text: CR.fix.kt}); CR.fix.kb = CR.fix.kt = ''; return render(); }
    if (act === 'setsec') { await post('/api/create/sheet', {op: 'set', what: 'section', song: song.slug, bars: CR.fix.sb, text: CR.fix.sn}); CR.fix.sb = CR.fix.sn = ''; return render(); }
    if (act === 'reread') {
      const r = await post('/api/create/sheet', Object.assign({op: 'read', source: song.source, mix: song.mix, name: song.name + ' (read again)'}, CR.again));
      if (!r || !r.song) throw new Error('HypnoMix did not say which song it read: reload the page.');
      crLeave(); CR.slug = r.song; LS.set('hx.create.song', r.song); CR.watch = true; return render();
    }
    if (act === 'tidy') {
      if (!confirm('Delete the sound of every take you did not keep, and what unfinished makes left? Kept takes, notes and reports stay. This cannot be undone.')) return;
      const r = await post('/api/create/tidy', {song: song.slug});
      const bits = [r.takes ? `the sound of ${r.takes} take${r.takes === 1 ? '' : 's'} you did not keep` : '', r.runs ? `${r.runs} unfinished make${r.runs === 1 ? '' : 's'}` : ''].filter(Boolean);
      showMsg(bits.length ? `Cleared ${bits.join(' and ')}: ${Number(r.freed_mb) || 0} MB freed.` : 'Nothing to clear: every take is kept or already cleared.', 'ok'); return render();
    }
    if (act === 'recipe') { CR.recipe = arg; return render(); }
    if ((act === 'preset' || act === 'reset') && !crMode()) return render();
    if (act === 'preset') { const m = crMode(); CR.preset[m.cmd] = CR.preset[m.cmd] === arg ? '' : arg; return render(); }
    if (act === 'reset') { const m = crMode(); if (CR.vals[m.cmd]) delete CR.vals[m.cmd][arg]; return render(); }
    if (act === 'make') { if (b.disabled) return; b.disabled = true; try { return await crMake(); } finally { b.disabled = crBusy(); } }   // one click: a second one must not start a second make
    if (act === 'stop') { await post('/api/stop'); return; }
    if (act === 'play') { const [id, kind] = arg.split('|'); if (id !== 'together') crSelect(id); return crPlay(id, kind); }
    if (act === 'together') { await post('/api/create/together', {song: song.slug}); CR.watch = true; return render(); }
    if (act === 'pp') { if (CR.audio) { if (CR.audio.paused) CR.audio.play().catch(() => {}); else CR.audio.pause(); } return; }
    if (act === 'keep') {
      const [id, state] = arg.split('|'); await post('/api/create/keep', {song: song.slug, take: id, state}); await render();
      const twin = state === 'kept' ? crTwins(id)[0] : null;                       // the same part is already kept: say so, it is not replaced
      if (twin) showMsg(`${twin.label || twin.title} is kept too, so landing puts both in. Take it out (the "Take it out" button under "In this song so far") if you want only this one.`, 'ok');
      return;
    }
    if (act === 'reroll') {
      const lock = (CR.lockBars[arg] || '').trim();
      await post('/api/create/reroll', {song: song.slug, take: arg, lock, draft: CR.draft});
      CR.watch = true; return render();
    }
    if (act === 'bar') { const bar = (((song.sheet || {}).chart || {}).bars || [])[+arg - 1]; if (!bar) return render(); CR.editBar = +arg; CR.barText = crArr(bar.chords).filter(c => !c.none).map(c => c.label).join(' ') || 'N.C.'; await render(); const el = $('#cr-bar-text'); if (el) { el.focus(); el.select(); } return; }
    if (act === 'barno') { CR.editBar = 0; return render(); }
    if (act === 'barok') { await post('/api/create/sheet', {op: 'edit', song: song.slug, bar: +arg, text: CR.barText}); CR.editBar = 0; return render(); }
    if (act === 'choose') { const [bar, tw, label] = arg.split('|'); await post('/api/create/sheet', {op: 'choose', song: song.slug, bar: +bar, tw: +tw, label}); return render(); }
    if (act === 'approve') { await post('/api/create/sheet', {op: 'approve', song: song.slug, approved: arg === '1'}); return render(); }
    if (act === 'land') { await post('/api/create/land', {song: song.slug, ok: arg === 'write', to: CR.landTo}); CR.watch = true; return render(); }
  } catch (err) { showMsg((err && err.message) || String(err), errKind(err)); }
}

document.addEventListener('click', e => {
  if (S.view !== 'create') return;
  const b = e.target.closest('[data-cr]'); if (!b || !b.closest('main')) return;
  if (b.dataset.cr.startsWith('sel:') && e.target.closest('button, input, summary, select, textarea, a')) return;
  crAct(b).catch(err => showMsg(err.message));
});

document.addEventListener('toggle', e => {
  const d = e.target; if (S.view !== 'create' || !d.dataset || !d.dataset.crDet) return;
  CR.open[d.dataset.crDet] = d.open;
}, true);

document.addEventListener('input', e => {
  if (S.view !== 'create') return;
  const t = e.target, f = t.dataset && t.dataset.crIn; if (!f) return;
  const mode = crMode();
  if (f.startsWith('form.')) CR.form[f.slice(5)] = t.value;
  else if (f.startsWith('read.')) CR.read[f.slice(5)] = t.value;
  else if (f.startsWith('fix.')) CR.fix[f.slice(4)] = t.value;
  else if (f.startsWith('again.')) CR.again[f.slice(6)] = t.value;
  else if (f === 'barText') CR.barText = t.value;
  else if (f.startsWith('landto:')) { CR.landTo = f.slice(7); CR.focus = crWhere(t); render(); }
  else if (f === 'srcpath') CR.src.path = t.value;
  else if (f === 'partpath') CR.part.path = t.value;
  else if (f === 'ntakes') { CR.ntakes = Math.max(1, Math.min(8, parseInt(t.value, 10) || 1)); const mk = document.querySelector('[data-cr="make:"]'); if (mk) mk.textContent = crMakeLabel(); }
  else if (f === 'seed') CR.seed = Math.max(1, parseInt(t.value, 10) || 1);
  else if (f === 'hearBars') CR.hearBars = t.value.trim();
  else if (f === 'draft') CR.draft = t.checked;
  else if (f.startsWith('set:')) { const r = CR.recipe; (CR.sets[r] = CR.sets[r] || {})[f.slice(4)] = t.value; }
  else if (f.startsWith('lock:')) CR.lockBars[f.slice(5)] = t.value;
  else if (f === 'seek') { const a = CR.audio; if (a && a.duration) a.currentTime = a.duration * t.value / 1000; }
  else if (f.startsWith('par:') && mode) {
    const name = f.slice(4), p = ((CR.par[mode.cmd] || {}).params || []).find(x => x.name === name); if (!p) return;
    let v;
    if (p.kind === 'bool') v = t.checked;
    else if (p.kind === 'float' || p.kind === 'int') { v = parseFloat(t.value); if (!isFinite(v)) return; if (p.kind === 'int') v = Math.round(v); }
    else v = t.value;
    (CR.vals[mode.cmd] = CR.vals[mode.cmd] || {})[name] = v;
    const row = t.closest('.prm');
    if (row) {
      row.classList.add('on'); const r = row.querySelector('button[data-cr^="reset:"]'); if (r) r.hidden = false;
      row.querySelectorAll('[data-cr-in]').forEach(x => { if (x !== t && x.type !== 'checkbox') x.value = t.value; });
    }
  }
});

document.addEventListener('change', e => {
  if (S.view !== 'create') return;
  const t = e.target;
  if (t.dataset && t.dataset.crIn === 'srcsel') {
    const [k, take] = t.value.split(':'); CR.src = {kind: k, take: take || '', path: CR.src.path}; CR.focus = crWhere(t); render();
  }
  if (t.dataset && t.dataset.crIn === 'partpath') { CR.part.path = t.value; CR.focus = crWhere(t); render(); }
  if (t.dataset && t.dataset.crIn === 'partsel') {
    const [k, take] = t.value.split(':'); CR.part = {kind: k, take: take || '', path: CR.part.path}; CR.focus = crWhere(t); render();
  }
});

document.addEventListener('keydown', e => {
  if (S.view !== 'create' || !CR.st || !CR.st.song) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const t = e.target, typing = !!t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName));
  if (typing) {
    if (e.key === 'Enter' && t.dataset && t.dataset.crIn === 'barText') { e.preventDefault(); crAct({dataset: {cr: 'barok:' + CR.editBar}}); }
    else if (e.key === 'Escape' && t.dataset && t.dataset.crIn === 'barText') { CR.editBar = 0; render(); }
    return;
  }
  const k = e.key, interactive = t.closest && t.closest('button, a, summary, audio, [role=button]');
  const ids = crGroupTakes();
  if (k === 'Escape') { if (CR.audio && !CR.audio.paused) { e.preventDefault(); CR.audio.pause(); } return; }       // Escape stops the sound
  if (k === ' ') {
    if (interactive) return;
    e.preventDefault();
    if (CR.audio && CR.now && CR.sel === CR.now.id) { if (CR.audio.paused) CR.audio.play().catch(() => {}); else CR.audio.pause(); return; }
    const tk = crTakeOf(CR.sel); if (!tk) return;
    crPlay(tk.id, (tk.audio || {}).with ? 'with' : 'part');
  } else if (k.length === 1 && k >= '1' && k <= '8') {
    const id = ids[+k - 1]; if (id) { e.preventDefault(); crSelect(id); }
  } else if (k === 'k' || k === 'r') {
    const tk = crTakeOf(CR.sel); if (!tk) return;
    e.preventDefault();
    if (k === 'k') { CR.refocus = true; crAct({dataset: {cr: `keep:${tk.id}|${tk.state === 'kept' ? 'new' : 'kept'}`}}); }   // the page is drawn again: the keyboard stays on this take
    else if (!crBusy() && !tk.each) { CR.refocus = true; crAct({dataset: {cr: 'reroll:' + tk.id}}); }
    else if (crBusy()) showMsg('Wait for the job that is running to finish, then press r again.');
  }
});
