// The Store tab (hypnomix/app/store.py, hypnomix/store/): free and open-source plug-ins, instruments, drum kits and
// sample packs. Search and filter, read the licence and the source, then Install / Update / Uninstall with progress.
// On Windows and Linux only the sound sets install: the plug-in downloads are Mac builds, so those cards link to the maker. A download nobody can verify is installed only after a second,
// plain-words confirmation (unverified: true); a running install can be cancelled.
// Uses the page's own helpers: $, esc, get, post, go, S.
const ST = {data: null, q: '', ptype: '', kind: '', fmt: '', lic: '', sort: 'best', mine: false, mpe: false, open: {}, updates: {}, checking: false, timer: null, pollFails: 0, pollErr: '', updateErr: ''};
const ST_POLL_FAIL_MAX = 3;

const ST_PLUGIN_TYPES = [
  'Reverb & Space', 'Delay & Echo', 'Distortion & Saturation', 'Compressor & Dynamics',
  'EQ & Filter', 'Modulation & Stereo', 'Limiter & Mastering', 'Multi-FX & Modular',
  'Synth', 'Instrument & Sampler', 'Drum Machine & Kits', 'Vocal & Pitch',
  'Analyzer & Utility', 'Sample Pack & Loops'
];
const ST_SORTS = [
  ['best', 'Best & Most Popular (★ High → Low)'],
  ['popular', 'Most Popular'],
  ['worst', 'Worst / Least Popular (★ Low → High)'],
  ['type', 'Plugin Type (A → Z)'],
  ['format', 'Format (LV2 / VST3 / AU / CLAP)'],
  ['name', 'Name (A → Z)'],
  ['installed', 'Installed First']
];
const ST_FMT_ORDER = ['LV2', 'VST3', 'AU', 'CLAP', 'VST', 'AAX', 'SFZ', 'SF2', 'WAV', 'FLAC'];

(function () {
  if (document.getElementById && document.getElementById('hxStoreEnhancements')) return;
  const st = document.createElement('style');
  st.id = 'hxStoreEnhancements';
  st.textContent = `main:has(.store){max-width:min(calc(1120px * var(--ui-scale, 1)), 96vw)}
  .store .filters{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:0 0 8px}
  .store .filters input[type=search]{flex:2 1 240px;font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink)}
  .store .filters select{flex:0 1 180px;min-width:130px}
  .store .filters select#stsort{flex:0 1 245px;min-width:190px}
  .store .filters select#stptype{flex:0 1 210px;min-width:165px}
  .store .st-type-pills{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:4px 0 10px}
  .store .st-pill{font-size:11.5px;font-weight:600;line-height:1.25;padding:5px 11px;min-height:0;border-radius:999px;border:1px solid var(--line);background:var(--bg2,var(--card));color:var(--ink2,var(--ink));cursor:pointer;transition:border-color .14s,background .14s,color .14s}
  .store .st-pill:hover{border-color:var(--acc,var(--accent));color:var(--ink)}
  .store .st-pill.on{background:var(--acc,var(--accent));border-color:var(--acc,var(--accent));color:var(--accent-ink,#141210)}
  .store .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%, 20rem),1fr));gap:12px;margin-top:12px}
  .store .st-type-hdr{grid-column:1 / -1;margin:10px 0 2px;padding:4px 0;border-bottom:1px solid var(--line);font-size:.92rem;font-weight:700;color:var(--ink);display:flex;align-items:center;justify-content:space-between}
  .store .st-type-hdr small{color:var(--mute);font-weight:500;font-size:11.5px}
  .store .it{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;display:flex;flex-direction:column;gap:6px;min-width:0}
  .store .it.inst{border-color:var(--ok)}
  .store .it h3{margin:0;font-size:1.05rem;display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}
  .store .it h3 small{color:var(--mute);font-weight:400;font-size:.85rem}
  .store .st-rating-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:1px 0 2px}
  .store .st-stars{display:inline-flex;align-items:center;gap:1px}
  .store .st-star{appearance:none;border:0;background:transparent;padding:1px 2px;min-height:0;font-size:14px;line-height:1;cursor:pointer;color:rgba(150,140,127,.38);border-radius:4px;transition:transform .1s,color .12s}
  .store .st-star.full{color:#f2b84b}
  .store .st-star.half{background:linear-gradient(90deg,#f2b84b 52%,rgba(150,140,127,.38) 52%);-webkit-background-clip:text;background-clip:text;color:transparent}
  .store .st-star:hover{transform:scale(1.18);color:#f2b84b;background:transparent;-webkit-text-fill-color:#f2b84b}
  .store .st-score{font-size:12px;font-weight:700;color:#f2b84b;font-variant-numeric:tabular-nums}
  .store .st-pop-badge{font-size:11px;font-weight:600;padding:1px 7px;border-radius:999px;border:1px solid var(--line);background:var(--bg2,transparent);color:var(--mute)}
  .store .st-pop-badge.top{border-color:rgba(242,184,75,.55);color:#f2b84b;background:rgba(242,184,75,.11)}
  .store .st-pop-badge.popular{border-color:var(--acc,var(--accent));border-color:color-mix(in srgb,var(--acc,var(--accent)) 45%,var(--line));color:var(--ink)}
  .store .st-user-rate{font-size:11px;font-weight:650;padding:2px 7px;min-height:0;border-radius:999px;border:1px solid var(--acc,var(--accent));background:var(--acc-bg,rgba(224,137,93,.15));color:var(--acc,var(--accent));cursor:pointer}
  .store .tags{display:flex;gap:6px;flex-wrap:wrap}.store .tag.ptype{border-color:var(--acc,var(--accent));border-color:color-mix(in srgb,var(--acc,var(--accent)) 55%,var(--line));color:var(--ink);font-weight:600}.store .tag.oss{border-color:var(--ok);color:var(--ok)}.store .tag.free{border-color:var(--med);color:var(--med)}
  .store .tag.ok{background:var(--ok);border-color:var(--ok);color:#fff}.store .tag.mpe{border-color:var(--accent);color:var(--accent);font-weight:600}.store .tag.mpe.partial{border-style:dashed;opacity:.88}.store .tag.note{border-style:dashed;color:var(--mute)}
  .store .acts{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:auto;padding-top:6px}
  .store .prog{height:6px;border-radius:3px;background:var(--line);overflow:hidden}.store .prog i{display:block;height:100%;background:var(--accent);transition:width .3s}
  .store .msg{font-size:.88rem;border-left:3px solid var(--info);padding:4px 10px;margin:2px 0;overflow-wrap:anywhere}
  .store .msg.err{border-color:var(--hi)}.store .msg.good{border-color:var(--ok)}
  .store dl{display:grid;grid-template-columns:auto 1fr;gap:3px 10px;margin:4px 0 0;font-size:.88rem}.store dt{color:var(--mute)}.store dd{margin:0;overflow-wrap:anywhere}
  .store code{font-size:.8rem}.store .count{color:var(--mute);font-size:.9rem}`;
  (document.head || document.documentElement).appendChild(st);
})();

const stRunning = () => !!ST.data && Object.values(ST.data.jobs || {}).some(j => j && !j.ended);
// Only web links become links: a catalogue entry cannot put a script address behind a button.
const stWeb = u => /^https?:\/\//i.test(String(u || '')) ? String(u) : '';
const stFileName = u => { const last = String(u || '').split('/').pop(); try { return decodeURIComponent(last); } catch (e) { return last; } };
const stVerify = {pinned: 'Checked against a fingerprint (sha256) kept in the catalogue.',
  github: 'Checked against the fingerprint (sha256) GitHub publishes for the file. If GitHub gives none, the store says so and asks before installing.',
  none: 'NOT VERIFIED: the publisher gives no fingerprint (sha256) for this download, so the store cannot check it. It asks you to confirm before installing.'};
const stMB = n => n >= 1e9 ? (n / 1e9).toFixed(1) + ' GB' : (n / 1e6).toFixed(n < 1e7 ? 1 : 0) + ' MB';
const stPluginType = it => it.plugin_type || 'Analyzer & Utility';
const stRating = it => typeof it.rating === 'number' ? it.rating : 4.2;
const stPop = it => typeof it.popularity === 'number' ? it.popularity : 50;
const stTier = it => it.popularity_tier || (stPop(it) >= 88 ? 'Top Pick' : stPop(it) >= 62 ? 'Popular' : 'Niche');
const stFmtRank = it => {
  const fmts = Array.isArray(it.formats) ? it.formats : [];
  let best = 999;
  for (const f of fmts) {
    const idx = ST_FMT_ORDER.indexOf(f);
    if (idx >= 0 && idx < best) best = idx;
  }
  return best;
};
const stTypeList = D => {
  const extra = (D.plugin_types || []).filter(t => !ST_PLUGIN_TYPES.includes(t));
  return ST_PLUGIN_TYPES.concat(extra);
};
// Does an item pass the search and the filters? anyType: leave the plug-in type out (the type pills count what each type would show).
function stMatch(it, D, anyType) {
  const words = ST.q.toLowerCase().split(/\s+/).filter(Boolean), ptype = stPluginType(it);
  const hay = [it.name, it.vendor, it.about, it.kind, ptype, (it.formats || []).join(' '), it.licence, (it.tags || []).join(' ')].join(' ').toLowerCase();
  if (words.some(w => !hay.includes(w))) return false;
  if (!anyType && ST.ptype && ptype !== ST.ptype) return false;
  if (ST.kind && it.kind !== ST.kind) return false;
  if (ST.fmt && !(it.formats || []).includes(ST.fmt)) return false;
  if (ST.lic === 'open' && !it.open_source || ST.lic === 'freeware' && it.open_source) return false;
  if (ST.lic && !['open', 'freeware'].includes(ST.lic) && it.licence !== ST.lic) return false;
  if (ST.mine && !((D.status || {})[it.id] || {}).installed) return false;
  if (ST.mpe && !it.mpe) return false;
  return true;
}
// How many items each type pill would show with the other filters as they are; '' is the All Types total.
const stTypeCounts = D => {
  const counts = {'': 0};
  for (const it of (D.items || [])) {
    if (!stMatch(it, D, true)) continue;
    const pt = stPluginType(it);
    counts[pt] = (counts[pt] || 0) + 1; counts['']++;
  }
  return counts;
};
function stSortItems(list, D) {
  const arr = list.slice();
  const mode = ST.sort || 'best';
  arr.sort((a, b) => {
    if (mode === 'popular') return (stPop(b) - stPop(a)) || (stRating(b) - stRating(a)) || ((b.reviews || 0) - (a.reviews || 0)) || a.name.localeCompare(b.name);
    if (mode === 'worst') return (stRating(a) - stRating(b)) || (stPop(a) - stPop(b)) || ((a.reviews || 0) - (b.reviews || 0)) || a.name.localeCompare(b.name);
    if (mode === 'type') return stPluginType(a).localeCompare(stPluginType(b)) || (stRating(b) - stRating(a)) || (stPop(b) - stPop(a)) || a.name.localeCompare(b.name);
    if (mode === 'format') return (stFmtRank(a) - stFmtRank(b)) || ((b.formats || []).length - (a.formats || []).length) || (stRating(b) - stRating(a)) || a.name.localeCompare(b.name);
    if (mode === 'name') return a.name.localeCompare(b.name, undefined, {sensitivity: 'base'});
    if (mode === 'installed') {
      const ia = ((D.status || {})[a.id] || {}).installed ? 1 : 0, ib = ((D.status || {})[b.id] || {}).installed ? 1 : 0;
      return (ib - ia) || (stRating(b) - stRating(a)) || (stPop(b) - stPop(a)) || a.name.localeCompare(b.name);
    }
    return (stRating(b) - stRating(a)) || (stPop(b) - stPop(a)) || ((b.reviews || 0) - (a.reviews || 0)) || a.name.localeCompare(b.name);
  });
  return arr;
}
function stStarsHtml(it) {
  const score = stRating(it), tier = stTier(it);
  const tierCls = tier === 'Top Pick' ? 'top' : tier === 'Popular' ? 'popular' : 'niche';
  let stars = '';
  for (let n = 1; n <= 5; n++) {
    const cls = score >= n - 0.2 ? 'full' : score >= n - 0.7 ? 'half' : 'empty';
    stars += `<button type="button" class="st-star ${cls}" data-strate="${esc(it.id)}" data-stars="${n}" title="Rate ${esc(it.name)} ${n} star${n === 1 ? '' : 's'}" aria-label="Rate ${esc(it.name)} ${n} star${n === 1 ? '' : 's'}">★</button>`;
  }
  const yours = it.user_rating
    ? `<button type="button" class="st-user-rate" data-strate="${esc(it.id)}" data-stars="0" title="Click to clear your personal rating">Your rating: ${esc(String(it.user_rating))}★ ×</button>`
    : '';
  return `<div class="st-rating-row"><span class="st-stars" role="group" aria-label="Star rating for ${esc(it.name)}">${stars}</span>`
    + `<span class="st-score">${score.toFixed(1)}</span><span class="st-pop-badge ${tierCls}">${esc(tier)}</span>${yours}</div>`;
}

// The page reads the catalogue in many places; one odd entry (no formats, no source) must not blank the whole tab.
function stTidy(D) {
  if (!D || typeof D !== 'object') throw new Error('HypnoMix sent an answer this page cannot read.');
  const obj = v => (v && typeof v === 'object' && !Array.isArray(v)) ? v : {};
  D.items = (Array.isArray(D.items) ? D.items : []).filter(it => it && typeof it === 'object' && it.id != null);
  for (const it of D.items) {
    if (!Array.isArray(it.formats)) it.formats = [];
    it.source = obj(it.source);
    it.name = String(it.name == null ? it.id : it.name);
  }
  for (const k of ['kinds', 'formats', 'licences']) D[k] = (Array.isArray(D[k]) ? D[k] : []).filter(v => typeof v === 'string' && v);
  D.status = obj(D.status); D.jobs = obj(D.jobs); D.targets = obj(D.targets);
  return D;
}

async function storeLoad() {
  ST.data = stTidy(await get('/api/store/state'));
  ST.pollFails = 0; ST.pollErr = ''; ST.updateErr = '';
  return ST.data;
}

function storePillsHtml() {
  const D = ST.data;
  if (!D) return '';
  const counts = stTypeCounts(D);
  const types = stTypeList(D).filter(t => counts[t] || ST.ptype === t);
  return `<button type="button" class="st-pill${!ST.ptype ? ' on' : ''}" data-stptype="">All Types (${counts['']})</button>`
    + types.map(t => `<button type="button" class="st-pill${ST.ptype === t ? ' on' : ''}" data-stptype="${esc(t)}">${esc(t)} (${counts[t] || 0})</button>`).join('');
}

async function storeView() {
  const D = await storeLoad();
  const opt = (v, cur, label) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(label || v)}</option>`;
  if (D.supported === false) return `<div class="store"><h1>Store</h1><p class="sub">Free plug-ins, synths, instruments, drum kits and sample packs.</p>
    <div class="warn">${esc(D.platform_note || 'The Store does not work on this system yet.')}</div>
    <p class="note"><a href="#" data-wiki="store">How the store works</a></p></div>`;
  const test = D.targets.test_root ? `<div class="warn">Test mode (HYPNOMIX_STORE_ROOT): everything installs under <code>${esc(D.targets.test_root)}</code>, not into your Library.</div>` : '';
  const counts = stTypeCounts(D);
  const ptypes = stTypeList(D).filter(t => D.items.some(it => stPluginType(it) === t));   // every type in the catalogue; the counts follow the filters
  return `<div class="store"><h1>Store</h1>
  <p class="sub">Free plug-ins, synths, instruments, drum kits and sample packs, downloaded from their publishers. Nothing downloaded is ever run: when a publisher only ships an installer, it opens for you to read and run.</p>${test}
  <div class="filters">
    <input type="search" id="stq" placeholder="Search: reverb, piano, tape, drums…" value="${esc(ST.q)}" aria-label="Search the store">
    <select id="stptype" aria-label="Plugin type">${opt('', ST.ptype, `All Types (${counts['']})`)}${ptypes.map(t => opt(t, ST.ptype, `${t} (${counts[t] || 0})`)).join('')}</select>
    <select id="stsort" aria-label="Sort by">${ST_SORTS.map(([v, label]) => opt(v, ST.sort, label)).join('')}</select>
    <select id="stkind" aria-label="Kind">${opt('', ST.kind, 'Every kind')}${D.kinds.map(k => opt(k, ST.kind, k[0].toUpperCase() + k.slice(1))).join('')}</select>
    <select id="stfmt" aria-label="Format">${opt('', ST.fmt, 'Any format')}${D.formats.map(f => opt(f, ST.fmt)).join('')}</select>
    <select id="stlic" aria-label="Licence">${opt('', ST.lic, 'Any licence')}${opt('open', ST.lic, 'Open source')}${opt('freeware', ST.lic, 'Freeware (not open source)')}${D.licences.map(l => opt(l, ST.lic)).join('')}</select>
    <label class="note" style="display:flex;gap:6px;align-items:center;margin:0"><input type="checkbox" id="stmine" ${ST.mine ? 'checked' : ''}> Installed</label>
    <label class="note" style="display:flex;gap:6px;align-items:center;margin:0" title="Only items marked MPE, MPE (partial) or MPE tool (per-note pitch bend, pressure and slide from controllers that send them); the mark says how far the maker's own pages go"><input type="checkbox" id="stmpe" ${ST.mpe ? 'checked' : ''}> MPE</label>
    <button id="stupd" ${ST.checking ? 'disabled' : ''}>${ST.checking ? 'Checking…' : 'Check for updates'}</button>
  </div>
  <div class="st-type-pills" id="stpills" role="group" aria-label="Filter by plugin type">${storePillsHtml()}</div>
  <div class="it" style="margin:8px 0 12px;border-color:var(--acc,var(--accent))">
    <h3>ACE Music V1 Flash <small>Optional Local Generative AI · Apache-2.0 · by ACE-Music</small></h3>
    <p class="note" style="margin:0">Want an optional 100% local generative music model to use with HypnoDAW? Install the <b>ACE Music V1 Flash</b> runtime (<code>ACE-Music/ACE-Music-V1-Flash</code>) for ultra-fast local song &amp; stem generation with zero cloud or subscriptions. Never bundled by default.</p>
    <div class="acts">
      <button type="button" class="primary" id="stAceExtras">Install in Setup → Extras…</button>
      <a class="btn" href="https://huggingface.co/ACE-Music/ACE-Music-V1-Flash" target="_blank" rel="noopener">Model Card (Hugging Face)</a>
      <a class="btn" href="https://github.com/ACE-Music/ACE-Step-1.5" target="_blank" rel="noopener">GitHub (ACE-Music)</a>
    </div>
  </div>
  <p class="note">${D.items.some(it => it.only_for_macs) ? 'The plug-ins here are the makers\' Mac downloads, so on this computer their cards open the maker\'s page; drum kits, instruments and samples install here. ' : ''}Plug-ins go into <code>${esc(D.targets.plugins)}</code>, sounds into <code>${esc(D.targets.library)}</code>. SFZ instruments and drum kits play in <b>sfizz</b> (in this store). <a href="#" data-wiki="store">How the store works</a></p>
  <div id="stlist">${storeList()}</div>
  <h2>Not in the store, and why</h2><ul class="note">${(Array.isArray(D.left_out) ? D.left_out : []).filter(x => x && typeof x === 'object').map(x => `<li><b>${esc(x.name)}</b>: ${esc(x.why)}</li>`).join('')}</ul>
  <p class="note">Catalogue ${esc(D.version)}. Licences are the publishers'; read them on their pages before releasing music made with sample content (CC-BY asks for a credit).</p></div>`;
}

function storeList() {
  const D = ST.data;
  const filtered = D.items.filter(it => stMatch(it, D));
  const hits = stSortItems(filtered, D);
  let cardsHtml = '';
  if (!hits.length) {
    cardsHtml = '<p class="note">Nothing matches.</p>';
  } else if (ST.sort === 'type' && !ST.ptype) {
    let lastType = null;
    const typeTotals = {};
    for (const it of hits) typeTotals[stPluginType(it)] = (typeTotals[stPluginType(it)] || 0) + 1;
    for (const it of hits) {
      const pt = stPluginType(it);
      if (pt !== lastType) {
        lastType = pt;
        cardsHtml += `<div class="st-type-hdr"><span>${esc(pt)}</span><small>${typeTotals[pt]} item${typeTotals[pt] === 1 ? '' : 's'}</small></div>`;
      }
      cardsHtml += storeCard(it);
    }
  } else {
    cardsHtml = hits.map(storeCard).join('');
  }
  const errs = [
    ST.pollErr ? `<div class="msg err" id="stpollerr" role="alert">${esc(ST.pollErr)}</div>` : '',
    ST.updateErr ? `<div class="msg err" id="stupderr" role="alert">${esc(ST.updateErr)}</div>` : '',
  ].join('');
  return `${errs}<p class="count">${hits.length} of ${D.items.length}</p><div class="grid">${cardsHtml}</div>`;
}

function storeCard(it) {
  const D = ST.data, s = (D.status || {})[it.id] || {}, j = (D.jobs || {})[it.id], u = (ST.updates || {})[it.id] || {};
  const source = it.source || {}, formats = it.formats || [], home = stWeb(it.homepage), srcUrl = stWeb(source.url);
  const busy = j && !j.ended, any = stRunning();
  const arm = it.macos_arm64 === true ? 'Apple Silicon native' : it.macos_arm64 === false ? 'Intel only (Rosetta)' : 'Apple Silicon: not checked';
  const measured = s.archs && typeof s.archs === 'object' && Object.values(s.archs).length ? [...new Set(Object.values(s.archs).flat().filter(x => typeof x === 'string'))].join(' + ') : '';
  const src = source.type === 'github' ? `<a href="https://github.com/${esc(source.repo)}/releases" target="_blank" rel="noopener">GitHub releases: ${esc(source.repo)}</a>`
    : source.type === 'url' ? `${srcUrl ? `<a href="${esc(srcUrl)}" target="_blank" rel="noopener">${esc(stFileName(srcUrl))}</a>` : esc(source.url || '')} (version ${esc(source.version)})`
    : `the publisher's page (${esc(source.note || '')})`;
  let state = '';
  if (busy) {
    const pct = j.total ? Math.round(100 * j.got / j.total) : 0;
    const what = {download: j.total ? `Downloading ${stMB(j.got)} of ${stMB(j.total)}` : `Downloading ${stMB(j.got || 0)}`, unpack: 'Unpacking (nothing is run)',
      install: 'Copying into place', rescan: 'Asking the DAW engine to rescan', starting: 'Starting'}[j.phase] || j.phase;
    state = `<div class="note"><span class="spin"></span>${esc(j.action === 'uninstall' ? 'Removing' : what)}</div>${j.phase === 'download' ? `<div class="prog"><i style="width:${pct}%"></i></div>` : ''}`
      + (j.action === 'install' ? `<div class="acts"><button data-stcancel="${esc(it.id)}" ${j.cancel ? 'disabled' : ''}>${j.cancel ? 'Cancelling…' : 'Cancel'}</button></div>` : '');
  } else if (j && j.error) {
    const ok = j.unverified_ok ? ' data-unverified="1"' : '';
    state = `<div class="msg err">${esc(j.error)} <button type="button" data-report="banner">Report this</button></div>`
      + (j.confirm ? `<div class="acts"><button data-stinst="${esc(it.id)}" data-replace="1"${ok}>Replace them</button><button data-stforget="${esc(it.id)}">Leave them</button></div>` : '')
      + (j.unverified ? `<div class="acts"><button data-stinst="${esc(it.id)}" data-unverified="1">Install anyway (not verified)</button><button data-stforget="${esc(it.id)}">Don't install</button></div>` : '');
  } else if (j && j.result) {
    const r = j.result, e = r.entry;
    const made = e && Array.isArray(e.paths) ? e.paths.length : 0;
    if (j.action === 'uninstall') state = `<div class="msg good">Removed ${(r.removed || []).length} item(s).</div>`;
    else if (e && e.method === 'pkg') state = `<div class="msg">${esc(e.note)}</div>`;
    else if (e) state = `<div class="msg good">Installed ${made} ${it.method === 'content' ? 'folder' : 'plug-in'}${made === 1 ? '' : 's'}${e.sha256_checked ? ', sha256 checked' : ', NOT verified (you confirmed)'}.${e.replaced_kept_in && e.replaced_kept_in.length ? ' What was there before is in the store\'s trash folder.' : ''}</div>`
      + (r.rescan ? `<div class="msg">${esc(r.rescan.message)}</div>` : '');
  }
  const acts = [];
  if (it.method === 'page' || it.only_for_macs && !s.installed) acts.push(home ? `<a class="btn" href="${esc(home)}" target="_blank" rel="noopener">Get it from ${esc(it.vendor)}</a>` : `<span class="note">Get it from ${esc(it.vendor)}</span>`);
  else if (!s.installed) acts.push(`<button class="primary" data-stinst="${esc(it.id)}" ${any ? 'disabled' : ''}>Install</button>`);
  else {
    if (u.update) acts.push(`<button class="primary" data-stinst="${esc(it.id)}" ${any ? 'disabled' : ''}>Update to ${esc(u.latest)}</button>`);
    if (s.method === 'pkg' && !s.installer_missing) acts.push(`<button data-stpkg="${esc(it.id)}">Show installer</button>`);
    acts.push(`<button data-stun="${esc(it.id)}" ${any ? 'disabled' : ''}>${s.method === 'pkg' ? 'Forget' : 'Uninstall'}</button>`);
  }
  acts.push(`<button data-stmore="${esc(it.id)}" aria-expanded="${!!ST.open[it.id]}">${ST.open[it.id] ? 'Less' : 'Details'}</button>`);
  const inst = s.installed ? `<span class="tag ok">${s.method === 'pkg' ? 'installer kept' : 'installed'} ${esc(s.version || '')}</span>` : '';
  const more = ST.open[it.id] ? `<dl><dt>Maker</dt><dd>${esc(it.vendor)}</dd>
    <dt>Licence</dt><dd>${esc(it.licence)}${it.open_source ? ' (open source)' : ' (free to use, not open source)'}</dd>
    ${it.credit ? `<dt>Credit</dt><dd>${esc(it.credit)}</dd>` : ''}
    ${it.mpe ? `<dt>${it.mpe_level === 'tool' ? 'MPE tool' : it.mpe_level === 'partial' ? 'MPE (partial)' : 'MPE'}</dt><dd>${esc(it.mpe_note || 'The maker documents MPE.')}</dd>` : ''}
    ${it.note ? `<dt>Note</dt><dd>${esc(it.note)}</dd>` : ''}
    <dt>Check</dt><dd>${esc(stVerify[it.verification] || '')}</dd>
    ${it.method === 'pkg' ? '<dt>Installer</dt><dd>A package from the publisher: you read and run it yourself in Apple\'s Installer. It installs outside your home folder and asks for your password.</dd>' : ''}
    <dt>Formats</dt><dd>${esc(formats.join(', '))}</dd><dt>Mac</dt><dd>${esc(arm)}${measured ? ` · installed binary: ${esc(measured)}` : ''}</dd>
    <dt>Home</dt><dd>${home ? `<a href="${esc(home)}" target="_blank" rel="noopener">${esc(home)}</a>` : esc(it.homepage || '')}</dd><dt>Source</dt><dd>${src}</dd>
    ${it.size ? `<dt>Size</dt><dd>about ${esc(it.size)}</dd>` : ''}
    ${s.installed && Array.isArray(s.paths) && s.paths.length ? `<dt>Installed</dt><dd>${s.paths.map(p => `<code>${esc(p)}</code> <a href="#" data-streveal="${esc(p)}">show</a>`).join('<br>')}</dd>` : ''}
    ${Array.isArray(s.missing) && s.missing.length ? `<dt>Missing</dt><dd>${s.missing.map(p => `<code>${esc(p)}</code>`).join('<br>')} (removed outside the store)</dd>` : ''}
    ${s.installer_missing ? '<dt>Installer</dt><dd>The kept installer was cleared to save disk space. Install the item again to get it back.</dd>' : ''}
    ${s.sfz_count ? `<dt>SFZ files</dt><dd>${esc(s.sfz_count)}: load one in sfizz</dd>` : ''}
    ${u.error ? `<dt>Updates</dt><dd>${esc(u.error)}</dd>` : u.latest ? `<dt>Newest</dt><dd>${esc(u.latest)}</dd>` : ''}</dl>` : '';
  return `<div class="it${s.installed ? ' inst' : ''}" id="st-${esc(it.id)}"><h3>${esc(it.name)} <small>${esc(it.vendor)}</small></h3>
    ${stStarsHtml(it)}
    <div class="tags"><span class="tag ptype">${esc(stPluginType(it))}</span><span class="tag">${esc(it.kind)}</span><span class="tag ${it.open_source ? 'oss' : 'free'}">${it.open_source ? 'open source' : 'freeware'}${String(it.licence || '').toLowerCase() === (it.open_source ? 'open source' : 'freeware') ? '' : ' · ' + esc(it.licence)}</span>
      <span class="tag">${esc(formats.join(' · '))}</span>${it.mpe ? (it.mpe_level === 'tool' ? '<span class="tag mpe" title="Not an instrument: a tool that works with MPE. Open Details to see what it does.">MPE tool</span>' : it.mpe_level === 'partial' ? '<span class="tag mpe partial" title="The maker only hints at MPE, or you build the MPE part yourself. Open Details to see what is known.">MPE (partial)</span>' : '<span class="tag mpe" title="The maker documents MPE (per-note pitch bend, pressure and slide). Open Details to see how it is switched on.">MPE</span>') : ''}${it.note ? '<span class="tag note" title="Read the note in Details before installing">note</span>' : ''}${it.verification === 'none' ? '<span class="tag free" title="No fingerprint to check this download against">not verified</span>' : ''}${inst}</div>
    <div>${esc(it.about)}</div>${more}${state}<div class="acts">${acts.join('')}</div></div>`;
}

function storeDraw() {
  const l = document.getElementById('stlist');
  if (l && ST.data) l.innerHTML = storeList();
  const p = document.getElementById('stpills');
  if (p && ST.data) p.innerHTML = storePillsHtml();
  const sel = document.getElementById('stptype');
  if (sel && ST.data) {                    // its counts follow the filters too
    const counts = stTypeCounts(ST.data);
    for (const o of sel.options) o.textContent = `${o.value || 'All Types'} (${counts[o.value] || 0})`;
  }
  if (sel && sel.value !== ST.ptype) sel.value = ST.ptype;
}

// One poll at a time, on one timer. Each Install, Cancel or Uninstall click used to start another
// chain beside the running one (the waiting timer was forgotten, not stopped), so the page asked
// several times at once and the progress bar jumped back and forth.
function storePoll() {
  clearTimeout(ST.timer);
  ST.timer = null;
  if (S.view !== 'store') return Promise.resolve();
  if (!ST.polling) {
    const done = () => { ST.polling = null; };
    ST.polling = storePollOnce();
    ST.polling.then(done, done);
  }
  return ST.polling;
}

async function storePollOnce() {
  try {
    const r = await get('/api/store/jobs', 15000);     // a stalled request counts as a failed one
    if (!r || typeof r.jobs !== 'object' || !r.jobs) throw new Error('HypnoMix sent an answer this page cannot read.');
    if (ST.data) { ST.data.jobs = r.jobs; if (r.status && typeof r.status === 'object') ST.data.status = r.status; }
    ST.pollFails = 0;
    ST.pollErr = '';
  } catch (e) {
    ST.pollFails = (ST.pollFails || 0) + 1;
    if (ST.pollFails >= ST_POLL_FAIL_MAX) {
      const msg = (e && e.message) || 'Could not reach HypnoMix.';
      ST.pollErr = 'Connection lost while checking store progress (' + msg + '). Check that HypnoMix is running and try again.';
      if (ST.data && ST.data.jobs) {
        for (const j of Object.values(ST.data.jobs)) {
          if (j && !j.ended) {
            j.ended = Date.now() / 1000;
            j.error = 'Lost connection while checking progress: ' + msg;
          }
        }
      }
      if (typeof showMsg === 'function') showMsg(ST.pollErr);
      storeDraw();
      return;
    }
  }
  storeDraw();
  clearTimeout(ST.timer);
  ST.timer = (S.view === 'store' && stRunning()) ? setTimeout(storePoll, 700) : null;
}
function storeWatch() { if (!ST.timer && !ST.polling) ST.timer = setTimeout(storePoll, 300); }

function storeAfter() {
  const q = document.getElementById('stq');
  if (!q) return;
  q.addEventListener('input', () => { ST.q = q.value; storeDraw(); });
  for (const [id, k] of [['stptype', 'ptype'], ['stsort', 'sort'], ['stkind', 'kind'], ['stfmt', 'fmt'], ['stlic', 'lic']]) {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', e => { ST[k] = e.target.value; storeDraw(); });
  }
  document.getElementById('stmine').addEventListener('change', e => { ST.mine = e.target.checked; storeDraw(); });
  document.getElementById('stmpe').addEventListener('change', e => { ST.mpe = e.target.checked; storeDraw(); });
  const aceBtn = document.getElementById('stAceExtras');
  if (aceBtn) aceBtn.addEventListener('click', () => { if (typeof openSetup === 'function') openSetup('extras'); else location.hash = '#setup'; });
  if (stRunning()) storeWatch();
}

document.addEventListener('click', async e => {
  const b = e.target.closest('[data-stinst],[data-stun],[data-stmore],[data-stpkg],[data-streveal],[data-stforget],[data-stcancel],[data-stptype],[data-strate],#stupd');
  if (!b || !document.querySelector('.store')) return;
  e.preventDefault();
  const d = b.dataset;
  try {
    if (d.stptype !== undefined) { ST.ptype = d.stptype; storeDraw(); }
    else if (d.strate) {
      const r = await post('/api/store/rate', {id: d.strate, stars: Number(d.stars || 0)});
      if (ST.data && Array.isArray(ST.data.items)) {
        const hit = ST.data.items.find(x => x.id === d.strate);
        if (hit && r) Object.assign(hit, r);
      }
      storeDraw();
    } else if (d.stmore) { ST.open[d.stmore] = !ST.open[d.stmore]; storeDraw(); }
    else if (d.stinst) {
      if (d.replace && !confirm('Replace what is already there? The old copies are moved to the store\'s trash folder, not deleted now; Disk care clears that trash after 60 days.')) return;
      if (d.unverified && !confirm('NOT VERIFIED.\n\nThis download has no fingerprint from its publisher to be checked against, so HypnoMix cannot tell whether the file is the one the publisher released. If it is an installer package, it will run with administrator rights once you click through Apple\'s Installer.\n\nInstall it anyway?')) return;
      ST.pollFails = 0; ST.pollErr = '';
      b.disabled = true;      // until the card redraws with the job: a double-click must not ask twice
      try { await post('/api/store/install', {id: d.stinst, replace: !!d.replace, unverified: !!d.unverified}); }
      catch (err) { b.disabled = false; throw err; }
      await storePoll(); storeWatch();
    } else if (d.stcancel) { ST.pollFails = 0; ST.pollErr = ''; b.disabled = true;
      try { await post('/api/store/cancel', {id: d.stcancel}); } catch (err) { b.disabled = false; throw err; }
      await storePoll(); storeWatch();
    } else if (d.stun) {
      const s = ((ST.data && ST.data.status) || {})[d.stun] || {};
      const msg = s.method === 'pkg' ? 'Forget this item? The kept installer is deleted. What the publisher\'s installer put on your Mac stays: remove that with their instructions.'
        : `Uninstall? This removes exactly what the store installed:\n\n${(Array.isArray(s.paths) ? s.paths : []).join('\n')}`;
      if (!confirm(msg)) return;
      ST.pollFails = 0; ST.pollErr = '';
      b.disabled = true;
      try { await post('/api/store/uninstall', {id: d.stun}); } catch (err) { b.disabled = false; throw err; }
      await storePoll(); storeWatch();
    } else if (d.stpkg) { b.disabled = true;
      let r; try { r = await post('/api/store/open-installer', {id: d.stpkg}); } finally { b.disabled = false; }
      if (!r || !r.opened) alert('Could not open it here: find it in the Details.'); }
    else if (d.streveal) await post('/api/store/reveal', {path: d.streveal});
    else if (d.stforget) { await post('/api/store/forget', {id: d.stforget}); if (ST.data && ST.data.jobs) delete ST.data.jobs[d.stforget]; storeDraw(); }
    else if (b.id === 'stupd') {
      ST.checking = true; b.disabled = true; b.textContent = 'Checking…';
      try {
        const upd = await get('/api/store/updates');
        ST.updates = (upd && typeof upd === 'object') ? upd : {};
        const vals = Object.values(ST.updates || {});
        const n = vals.filter(u => u && u.update).length;
        const errs = vals.filter(u => u && u.error);
        if (errs.length) {
          const sample = String(errs[0].error || 'offline or unreachable');
          ST.updateErr = n
            ? `Found ${n} update${n === 1 ? '' : 's'}, but could not check ${errs.length} item${errs.length === 1 ? '' : 's'} (offline or unreachable): ${sample}`
            : `Could not check for updates (${errs.length} item${errs.length === 1 ? '' : 's'} offline or unreachable): ${sample}`;
          b.textContent = n ? `${n} update${n === 1 ? '' : 's'} (${errs.length} failed)` : 'Update check failed';
          if (typeof showMsg === 'function') showMsg(ST.updateErr, 'hint');
        } else {
          ST.updateErr = '';
          b.textContent = n ? `${n} update${n === 1 ? '' : 's'}` : 'Up to date';
        }
      } catch (err) {
        ST.updateErr = 'Could not check for updates: ' + ((err && err.message) || 'network error');
        b.textContent = 'Update check failed';
        storeDraw();
        throw err;
      } finally { ST.checking = false; b.disabled = false; }
      storeDraw();
    }
  } catch (err) { alert((err && err.message) || String(err)); }
});

// the Store tab sits after Tools (added here, so the page's nav line stays as it is)
(function () {
  const b = document.createElement('button');
  b.className = 'tab'; b.dataset.view = 'store'; b.textContent = 'Store';
  b.title = 'Free and open-source plug-ins, instruments, drum kits and sample packs';
  const tools = document.querySelector('button.tab[data-view="tools"]');
  if (tools) tools.after(b);
})();

// /#store opens the Store (the DAW view's browser links here)
if (location.hash === '#store') go('store');
window.addEventListener('hashchange', () => { if (location.hash === '#store') go('store'); });
