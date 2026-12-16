// The Wiki tab (served at /wiki.js; uses the page's own helpers: $, esc, get, S, render).
// One set of articles for the app and the website (hypnomix/app/wiki/articles/): the app shows the newest of
// this computer's files and the website's copy; Edit and Publish change both.
const W = {index: null, id: null, art: null, q: '', cache: {}, cacheKey: '', hits: null, hitsFor: '', st: 0};
try {
  const m = location.hash.match(/^#wiki\/(.+)$/);
  W.id = (m && decodeURIComponent(m[1])) || localStorage.getItem('hypnomix.wiki') || null;
} catch (e) {}

(function () {   // the tab's own look, on top of the page's styles
  const st = document.createElement('style');
  st.textContent = `main:has(.wiki){max-width:min(calc(1180px * var(--ui-scale, 1)), 96vw)}
  .wiki{display:grid;grid-template-columns:clamp(240px, calc(245px * var(--ui-scale, 1)), 340px) minmax(0, 1fr);gap:28px;align-items:start}
  .wiki aside{position:sticky;top:calc(var(--hh,64px) + 12px);max-height:calc(100vh - var(--hh,64px) - 24px);overflow:auto;padding-right:6px}
  .wiki aside input{width:100%;font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink)}
  .wiki aside h4{margin:16px 0 4px;font-size:.74rem;letter-spacing:.12em;text-transform:uppercase;color:var(--mute)}
  .wiki aside a{display:block;padding:4px 8px;border-radius:6px;color:var(--ink);text-decoration:none;font-size:.93rem;cursor:pointer}
  .wiki aside a:hover{background:var(--card)}.wiki aside a.on{background:var(--card);font-weight:600;box-shadow:inset 2px 0 0 var(--accent)}
  .wiki aside a small{color:var(--mute);margin-right:6px;font-variant-numeric:tabular-nums}
  .wiki aside .hit{display:block;color:var(--mute);font-size:.8rem;font-weight:400;line-height:1.3;margin-top:2px}
  .wiki aside .none{color:var(--mute);font-size:.9rem;padding:8px}
  .wa{min-width:0;line-height:1.6}.wa .no{color:var(--accent);font-size:.78rem;letter-spacing:.14em;text-transform:uppercase}
  .wa h1{font-size:1.9rem;margin:2px 0 4px}.wa > .sub{font-style:italic}
  .wa h3{font-size:1.12rem;margin:26px 0 8px;scroll-margin-top:64px}.wa h4{scroll-margin-top:64px}.wa h4{margin:18px 0 6px}
  .wa img,.wa video{max-width:100%;height:auto;border-radius:8px;border:1px solid var(--line);background:var(--card)}
  .wa figure{margin:16px 0}.wa figcaption{color:var(--mute);font-size:.88rem;margin-top:6px}
  .wa .pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}.wa .pair figure{margin:0}
  .wa ol.steps li,.wa ul.steps li{margin:6px 0}.wa a{color:var(--accent);overflow-wrap:anywhere}
  .wa code{background:var(--card);border:1px solid var(--line);border-radius:4px;padding:0 4px;font-size:.9em;overflow-wrap:anywhere}
  .wa pre{background:var(--bg0, #0f1217);color:var(--tx0, #f2f5fa);border:1px solid var(--line, #283140);border-radius:8px;padding:12px 14px;overflow-x:auto;font-family:var(--mono, ui-monospace, monospace);font-size:.84rem;line-height:1.5;position:relative;white-space:pre;max-height:none}
  .wa .term pre{padding-top:34px}
  .wa pre code{background:none;border:0;padding:0;color:inherit}.wa pre .c{color:var(--tx2, #9ca7b8)}.wa pre .p{color:var(--acc, #f5a623);user-select:none}
  .wa .term{position:relative;margin:12px 0}.wa .term[data-label]::before{content:attr(data-label);position:absolute;top:-9px;left:12px;
    font-size:.7rem;letter-spacing:.1em;text-transform:uppercase;background:var(--bg);color:var(--mute);padding:0 6px;border-radius:4px;z-index:1}
  .wa .term .wcopy{position:absolute;top:8px;right:8px;z-index:2;font-size:.78rem;padding:3px 9px;background:var(--bg3, #242b38);color:var(--tx0, #f2f5fa);border-color:var(--line2, #374357)}
  .wa table{border-collapse:collapse;width:100%;margin:12px 0}.wa td,.wa th{border-bottom:1px solid var(--line);padding:7px 8px;vertical-align:top;text-align:left}
  .wa details{border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin:8px 0;background:var(--card)}
  .wa summary{cursor:pointer;font-weight:600}.wa dt{margin-top:10px}.wa dt code{font-weight:600}.wa dd{margin:2px 0 0 18px;color:var(--ink)}
  .wa .extra{font-size:.68rem;text-transform:uppercase;letter-spacing:.08em;color:var(--accent);margin-left:6px}
  .wa .flow{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:18px 0}
  .wa .flow .step{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:9px 12px;text-align:center;min-width:100px}
  .wa .flow .step b{display:block;font-size:.74rem;letter-spacing:.16em;text-transform:uppercase}
  .wa .flow .step span{font:500 .76rem ui-monospace,Menlo,monospace;color:var(--mute)}.wa .flow .arrow{color:var(--accent);font-size:1.2rem}
  .wa ol.steps{list-style:none;counter-reset:s;padding:0}.wa ol.steps>li{counter-increment:s;position:relative;padding:10px 12px 10px 48px;
    margin:0 0 10px;background:var(--card);border:1px solid var(--line);border-radius:8px}
  .wa ol.steps>li::before{content:counter(s);position:absolute;left:12px;top:10px;width:26px;height:26px;border-radius:50%;display:grid;
    place-items:center;border:1.5px solid var(--accent);color:var(--accent);font-weight:600;font-size:.85rem}
  .wa ul.steps{padding:0}.wa ul.steps>li{padding:10px 12px;margin:0 0 10px;background:var(--card);border:1px solid var(--line);border-radius:8px}
  .wa .note-box,.wa .warn-box{margin:16px 0;padding:10px 14px;border:1px solid var(--line);border-left:4px solid var(--info);border-radius:6px;background:var(--card)}
  .wa .warn-box{border-left-color:var(--med)}.wa .lead{font-size:1.08rem}.wa .tablewrap{overflow-x:auto}
  .wa h3.sub-h{font-size:.82rem;letter-spacing:.18em;text-transform:uppercase;color:var(--mute);margin-top:30px}
  .wa .groups{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px}
  .wa .group{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}.wa .group h3{margin-top:0}
  .wa .group .tagline{color:var(--mute);font-style:italic;margin-top:-4px}
  .wa .group dl{display:grid;grid-template-columns:auto 1fr;gap:6px 10px;align-items:baseline;margin:0}.wa .group dt{margin:0}.wa .group dd{margin:0}
  .wa pre .o{color:#8fc7a4;font-weight:600}
  .wa .demo-loops{display:grid;grid-template-columns:1fr 1fr;gap:16px}.wa .shots{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
  .wa .demo-loops figure,.wa .shots figure,.wa .devdemo figure{margin:0}.wa .devdemo{display:grid;gap:16px}
  .wa .devpanel{max-width:430px}.wa .frame-paper img,.wa .frame-paper video{display:block;width:100%}
  .wa .demo-loops figcaption b,.wa .shots figcaption b{display:block;font-size:.72rem;letter-spacing:.14em;text-transform:uppercase;color:var(--accent)}
  .wa .demo-cap{color:var(--mute);font-size:.88rem}
  .wa .wnet{font-size:.78rem;color:var(--mute);margin-top:4px}.wa .wnet.off{color:var(--med);font-weight:600}
  .wa .foot+.foot{margin-top:6px;border-top:0;padding-top:0}.wa .foot label{display:inline-flex;gap:6px;align-items:center}
  .wa .foot{margin-top:36px;padding-top:12px;border-top:1px solid var(--line);color:var(--mute);font-size:.86rem;display:flex;gap:12px;flex-wrap:wrap}
  .wa .next{display:flex;justify-content:space-between;gap:12px;margin-top:28px}
  @media (max-width:760px){.wiki{grid-template-columns:1fr}.wiki aside{position:static;max-height:none}.wiki aside nav{max-height:230px;overflow:auto;border-bottom:1px solid var(--line)}.wa .pair,.wa .demo-loops,.wa .shots{grid-template-columns:1fr}}`;
  document.head.appendChild(st);
})();

// A second layer behind wiki.py's sanitiser (the same lists: a test compares them). An article's HTML is parsed in an
// inert document and rebuilt from this allow-list before it goes into the page, whichever copy it came from: other tags
// and attributes are dropped, scripts, frames, forms and drawings are removed with their content, and a link or file
// must be http, https, mailto, a relative path or a #fragment.
const CLEAN_TAGS = 'a abbr article aside audio b blockquote br caption cite code col colgroup dd del details dfn div dl dt em figcaption figure footer h1 h2 h3 h4 h5 h6 header hr i img ins kbd li mark ol p pre q s samp section small source span strong sub summary sup table tbody td tfoot th thead tr track u ul var video wbr'.split(' ');
const CLEAN_DROP = 'script style iframe frame frameset object embed applet param link meta base form input button select option optgroup textarea label fieldset legend datalist output svg math template noscript title head xmp noembed noframes plaintext canvas dialog portal map area'.split(' ');
const CLEAN_ATTRS = {
  '*': 'class id title aria-label aria-hidden data-src data-label',
  a: 'href target rel data-jump data-wiki', img: 'src alt width height loading',
  video: 'src poster controls loop muted playsinline preload width height', audio: 'src controls loop muted preload',
  source: 'src type', track: 'src kind srclang label default', td: 'colspan rowspan', th: 'colspan rowspan scope',
  col: 'span', colgroup: 'span', ol: 'start reversed', details: 'open'};
const CLEAN_CLASSES = 'arrow c demo-cap demo-loops devdemo devloop devpanel extra faq flow frame-paper group groups lead no note note-box o p pair paper prose shot shots step steps sub sub-h tablewrap tagline term walkthrough warn-box'.split(' ');
const CLEAN_BOOL = ['controls', 'loop', 'muted', 'playsinline', 'default', 'reversed', 'open'];
const CLEAN_URL = ['href', 'src', 'poster', 'data-src'];
const CLEAN_VALUE = {
  id: /^s-[\w-]{1,100}$/, title: /^[\s\S]{1,300}$/, alt: /^[\s\S]{0,300}$/, 'aria-label': /^[\s\S]{1,300}$/,
  'aria-hidden': /^(true|false)$/, 'data-jump': /^[\w.:-]{1,120}$/, 'data-wiki': /^[\w.:-]{1,120}$/, 'data-label': /^[\s\S]{1,200}$/,
  target: /^_blank$/, width: /^\d{1,5}(px|%)?$/, height: /^\d{1,5}(px|%)?$/, loading: /^(lazy|eager)$/, preload: /^(none|metadata|auto)$/,
  type: /^[\w.+-]+\/[\w.+-]+(; ?codecs="?[\w.,+ -]+"?)?$/, kind: /^(subtitles|captions|descriptions|chapters|metadata)$/,
  label: /^[\s\S]{1,100}$/, srclang: /^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$/, scope: /^(row|col|rowgroup|colgroup)$/,
  colspan: /^\d{1,4}$/, rowspan: /^\d{1,4}$/, span: /^\d{1,4}$/, start: /^\d{1,6}$/};
function wikiUrl(v) {      // -> the link or file name, or null when it is not http, https, mailto, a relative path or a #fragment
  v = String(v == null ? '' : v).replace(/[\x00-\x1f\x7f]/g, '').trim();
  if (!v || v.length > 2000) return null;
  const probe = v.replace(/[\s\x00-\x20\x7f-\x9f\u200b-\u200f\u2028\u2029\u2060\ufeff]/g, '').toLowerCase();
  if (/^(\/\/|\\|\/\\)/.test(probe)) return null;
  const m = probe.match(/^([a-z][a-z0-9+.-]*):/);
  return m && !['http', 'https', 'mailto'].includes(m[1]) ? null : v;
}
function wikiClean(html) {
  const doc = new DOMParser().parseFromString('<!doctype html><html><body>' + String(html == null ? '' : html) + '</body></html>', 'text/html');
  const walk = node => {
    for (const el of [...node.childNodes]) {
      if (el.nodeType === 3) continue;
      if (el.nodeType !== 1) { el.remove(); continue; }                      // comments and the like
      const tag = el.localName;
      if (el.namespaceURI !== 'http://www.w3.org/1999/xhtml' || CLEAN_DROP.includes(tag)) { el.remove(); continue; }
      walk(el);
      if (!CLEAN_TAGS.includes(tag)) { el.replaceWith(...el.childNodes); continue; }
      const ok = ((CLEAN_ATTRS['*'] + ' ' + (CLEAN_ATTRS[tag] || '')).split(' '));
      for (const at of [...el.attributes]) {
        const n = at.name.toLowerCase(), v = at.value.trim();
        let keep = ok.includes(n);
        if (keep && CLEAN_BOOL.includes(n)) el.setAttribute(n, '');
        else if (keep && CLEAN_URL.includes(n)) { const u = wikiUrl(v); if (u === null) keep = false; else el.setAttribute(n, u); }
        else if (keep && n === 'rel') { const t = v.toLowerCase().split(/\s+/).filter(x => ['noopener', 'noreferrer', 'nofollow'].includes(x)); if (t.length) el.setAttribute(n, t.join(' ')); else keep = false; }
        else if (keep && n === 'class') { const t = v.split(/\s+/).filter(x => CLEAN_CLASSES.includes(x)); if (t.length) el.setAttribute(n, t.join(' ')); else keep = false; }
        else if (keep) keep = !!CLEAN_VALUE[n] && CLEAN_VALUE[n].test(v);
        if (!keep) el.removeAttribute(at.name);
      }
      if (tag === 'a' && el.getAttribute('target') === '_blank' && !el.hasAttribute('rel')) el.setAttribute('rel', 'noopener');
    }
  };
  walk(doc.body);
  return doc.body.innerHTML;
}

// The list is small (titles, groups, a short summary); an article is fetched when opened and kept for the visit,
// and a search is asked of the server, so the Wiki tab never downloads every article's text.
// The list is read in many places: an answer missing a part (an older server, a cut-off reply) must not blank the tab.
function wikiTidy(ix) {
  if (!ix || typeof ix !== 'object') throw new Error('HypnoMix sent an answer this page cannot read.');
  if (!ix.about || typeof ix.about !== 'object') ix.about = {};
  if (!Array.isArray(ix.about.unpublished)) ix.about.unpublished = [];
  ix.articles = (Array.isArray(ix.articles) ? ix.articles : []).filter(a => a && typeof a === 'object' && a.id != null)
    .map(a => Object.assign(a, {id: String(a.id), title: String(a.title == null ? a.id : a.title), sub: String(a.sub || ''), group: String(a.group || '')}));
  return ix;
}
async function wikiLoad() {
  W.index = wikiTidy(await get('/api/wiki/index'));
  const key = (W.index.about.source || '') + '|' + (W.index.about.updated || '');
  if (key !== W.cacheKey) { W.cache = {}; W.cacheKey = key; W.hits = null; W.hitsFor = ''; }     // a newer copy of the articles: forget the kept ones
  return W.index;
}
async function wikiArticle(id) {
  if (!W.cache[id]) W.cache[id] = await get('/api/wiki/article?id=' + encodeURIComponent(id));
  return W.cache[id];
}
function wikiAbout() {
  const a = W.index.about, when = a.updated ? new Date(a.updated * 1000).toLocaleDateString() : '';
  const src = a.source === 'the website' ? `the website's copy${when ? ', updated ' + when : ''}` : `this computer's copy${when ? ' (' + when + ')' : ''}`;
  return `<div class="foot"><span>Showing ${esc(src)}.</span>
    <label><input type="checkbox" id="wlive" ${a.live ? 'checked' : ''}> keep up to date from the website</label>
    ${a.checking ? '<span><span class="spin"></span>checking the website…</span>' : a.error && a.live ? `<span>Could not reach the website's wiki just now${a.source === 'the website' ? ': showing the last copy from it' : ''}.</span>` : ''}</div>`;
}
function wikiBanner() {
  const a = W.index.about;
  if (!a.unpublished || !a.unpublished.length) return '';
  return `<div class="card" style="margin-bottom:14px"><b>${a.unpublished.length} wiki change(s) not published yet.</b>
    Publish puts them on the website and in everyone's app.<br><button class="primary" id="wpub">Publish</button>
    <span class="note">${a.unpublished.map(esc).slice(0, 4).join(', ')}${a.unpublished.length > 4 ? '…' : ''}</span></div>`;
}

// The DAW chosen in Setup comes first (after Start here); the other DAWs' pages move to the end of the list.
const WDAW = {live: 'DAW: Ableton Live', reaper: 'DAW: REAPER', ardour: 'DAW: HypnoMix Studio', hypnomix: 'DAW: HypnoMix Studio', other: 'DAW: any other'};
function wikiOrdered() {
  const all = W.index.articles, mine = WDAW[W.index.about.daw];
  if (!mine) return all;
  const rank = a => a.group === 'Start here' ? 0 : a.group === mine ? 1 : a.group.startsWith('DAW: ') ? 3 : 2;
  return all.map((a, i) => [rank(a), i, a]).sort((x, y) => x[0] - y[0] || x[1] - y[1]).map(x => x[2]);
}
function wikiMatches() {
  const q = W.q.trim().toLowerCase(), all = wikiOrdered();
  if (!q) return all.map(a => ({a, hit: ''}));
  const words = q.split(/\s+/);
  if (W.hits && W.hitsFor === q) return all.filter(a => a.id in W.hits).map(a => ({a, hit: W.hits[a.id]}));   // the server searched every article's text
  return all.filter(a => words.every(w => (a.title + ' ' + a.sub + ' ' + (a.summary || '')).toLowerCase().includes(w))).map(a => ({a, hit: ''}));   // until it answers: the titles
}
// While searching, the articles whose titles match come first: the same title (3), a title that starts with it (2), a title
// holding every word (1). Ties keep the list's order (Start here, your DAW, then the rest). Enter opens the first of them.
function wikiBest(rows) {
  const q = W.q.trim().toLowerCase(), words = q.split(/\s+/).filter(Boolean);
  if (!q) return [];
  const score = a => { const t = a.title.toLowerCase(); return t === q ? 3 : t.startsWith(q) ? 2 : words.every(w => t.includes(w)) ? 1 : 0; };
  return rows.map((r, i) => [score(r.a), i, r]).filter(x => x[0]).sort((x, y) => y[0] - x[0] || x[1] - y[1]).map(x => x[2]);
}
function wikiSearch() {
  const q = W.q.trim().toLowerCase(), n = ++W.st;
  if (!q) { W.hits = null; W.hitsFor = ''; return; }
  setTimeout(async () => {
    if (n !== W.st) return;
    try {
      const r = await get('/api/wiki/search?q=' + encodeURIComponent(q));
      if (n !== W.st) return;
      W.hits = {}; (r && Array.isArray(r.hits) ? r.hits : []).forEach(h => { if (h && h.id != null) W.hits[h.id] = h.hit || ''; }); W.hitsFor = q;
      const l = $('#wlist'); if (l && S.view === 'wiki') l.innerHTML = wikiList();
    } catch (e) { /* the title matches stay */ }
  }, 150);
}

function wikiList() {
  const rows = wikiMatches();
  if (!rows.length) return '<div class="none">Nothing matches. Try fewer words.</div>';
  const link = (a, hit) => {
    const n = a.no ? a.no.replace(/^lesson\s*/i, '') : '';
    return `<a href="#" data-wart="${esc(a.id)}"${a.id === W.id ? ' aria-current="page"' : ''} class="${a.id === W.id ? 'on' : ''}">${n ? `<small>${esc(n)}</small>` : ''}${esc(a.title)}${hit ? `<span class="hit">${esc(hit)}</span>` : ''}</a>`;
  };
  const best = wikiBest(rows).slice(0, 3);
  let out = best.length ? `<h4>Best match</h4>${best.map(({a}) => link(a, a.group)).join('')}` : '', group = null;   // under each, its group: which DAW's page it is
  for (const {a, hit} of rows) {
    if (a.group !== group) {
      const mine = WDAW[W.index.about.daw], other = mine && a.group.startsWith('DAW: ') && a.group !== mine;
      if (other && !(group || '').startsWith('DAW: ')) out += `<h4 style="margin-top:26px">Other DAWs</h4>`;
      group = a.group; out += `<h4>${esc(group)}${a.group === mine ? ' · yours' : ''}</h4>`;
    }
    out += link(a, hit);
  }
  return out;
}

async function wikiView() {
  if (!(W.keep && W.index)) await wikiLoad();       // the list of articles (titles and summaries) is fetched when the Wiki is opened, not again for each article opened from it
  W.keep = false;
  const all = W.index.articles;
  if (!all.length) return `<h1>Wiki</h1><p class="sub">No articles yet. From the HypnoMix folder run
    <code>python -m hypnomix.app.wiki_sync</code> to copy them from the website.</p>`;
  if (!W.id || !all.some(a => a.id === W.id)) W.id = all[0].id;
  W.art = await wikiArticle(W.id);
  const a = W.art, i = all.findIndex(x => x.id === a.id), prev = all[i - 1], next = all[i + 1];
  return `<div class="wiki"><aside><input type="search" id="wq" placeholder="Search the wiki" value="${esc(W.q)}" aria-label="Search the wiki">
    <nav id="wlist">${wikiList()}</nav></aside>
    <article class="wa">${wikiBanner()}${a.no ? `<div class="no">${esc(a.no)}</div>` : ''}<h1>${esc(a.title)}${a.editable ? ` <button id="wedit" style="font-size:.8rem;vertical-align:middle">Edit</button>` : ''}</h1>
      ${a.sub ? `<p class="sub">${esc(a.sub)}</p>` : ''}${wikiClean(a.html)}
      <div class="next">${prev ? `<button data-wart="${esc(prev.id)}">← ${esc(prev.title)}</button>` : '<span></span>'}
        ${next ? `<button data-wart="${esc(next.id)}">${esc(next.title)} →</button>` : ''}</div>
      <div class="foot"><span>On the website: ${/^https:\/\//.test(a.url || '') ? `<a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.url)}</a>` : esc(a.url)}</span></div>
      ${wikiAbout()}</article></div>`;
}

function wikiVideos() {     // videos that stream from the website: say so, and what to do without a connection
  document.querySelectorAll('.wa video').forEach(v => {
    const src = v.getAttribute('src') || '';
    if (!/^https?:/.test(src)) return;
    const note = document.createElement('div');
    note.className = 'wnet';
    note.innerHTML = `Plays from the website. <a href="${esc(src)}" target="_blank" rel="noopener">Open it in your browser ↗</a>`;
    (v.closest('.frame-paper') || v).after(note);
    const off = () => { note.classList.add('off'); note.firstChild.textContent = 'Needs an internet connection: this video plays from the website. '; };
    if (!navigator.onLine) off();
    v.addEventListener('error', off);
  });
}

function wikiCopyText(pre) {
  let out = '', afterP = false;
  for (const n of pre.childNodes) {
    if (n.classList && n.classList.contains('p')) { afterP = true; continue; }
    let s = n.textContent || '';
    if (afterP) { s = s.replace(/^ /, ''); afterP = false; }
    out += s;
  }
  return out.replace(/^\s*\$\s?/gm, '');
}

// Copy a command: the clipboard where the page may use it, else the old way (a page opened over the network has no
// navigator.clipboard), and the button says when neither worked.
function wikiCopy(text, b) {
  const said = t => { b.textContent = t; setTimeout(() => { b.textContent = 'copy'; }, 1200); };
  const old = () => {
    let ok = false;
    try {
      const ta = document.createElement('textarea'); ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
      document.body.appendChild(ta); ta.select(); try { ta.setSelectionRange(0, text.length); } catch (e) {}
      try { ok = document.execCommand('copy'); } finally { ta.remove(); }
    } catch (e) { ok = false; }
    b.focus({preventScroll: true});
    said(ok ? 'copied' : 'select it and copy');
  };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(() => said('copied'), old);
  else old();
}

function wikiAfter() {
  wikiVideos();
  clearTimeout(W.recheck);
  if (W.index && W.index.about.checking) W.recheck = setTimeout(() => {
    const ae = document.activeElement;
    if (S.view === 'wiki' && (!ae || ae.id !== 'wq')) render(); }, 2500);
  document.querySelectorAll('.wa .term pre').forEach(pre => {
    const b = document.createElement('button'); b.className = 'wcopy'; b.textContent = 'copy';
    b.type = 'button';
    b.addEventListener('click', () => wikiCopy(wikiCopyText(pre), b));
    pre.parentNode.insertBefore(b, pre);
  });
}

function wikiOpen(id, fromHistory) {
  const prev = W.id;
  W.id = id; try { localStorage.setItem('hypnomix.wiki', id); } catch (e) {}
  if (!fromHistory) {
    const h = '#wiki/' + encodeURIComponent(id);
    try {   // the article on screen before the first link gets its own address too, so Back returns to it
      if (S.view === 'wiki' && prev && prev !== id && !/^#wiki\//.test(location.hash)) history.replaceState({wiki: prev}, '', '#wiki/' + encodeURIComponent(prev));
      if (location.hash !== h) history.pushState({wiki: id}, '', h);
    } catch (e) {}
  }
  if (S.view !== 'wiki') { go('wiki'); return; }
  W.keep = true;
  render().then(() => { W.keep = false; window.scrollTo(0, 0); const h = document.querySelector('.wa h1'); if (h) { h.tabIndex = -1; h.focus({preventScroll: true}); } })   // the keyboard follows to the article
    .catch(err => { W.keep = false; if (typeof showMsg === 'function') showMsg((err && err.message) || String(err), errKind(err)); });
}

function wikiFromHash() {
  const m = location.hash.match(/^#wiki\/(.+)$/);
  if (!m) return;
  let id = ''; try { id = decodeURIComponent(m[1]); } catch (e) { return; }
  if (id && (S.view !== 'wiki' || W.id !== id)) wikiOpen(id, true);
}
window.addEventListener('popstate', wikiFromHash);
window.addEventListener('hashchange', wikiFromHash);

document.addEventListener('click', e => {      // a link to a section of the same article
  const j = e.target.closest('a[data-jump]');
  if (!j) return;
  e.preventDefault();
  const el = document.getElementById(j.dataset.jump);
  if (el) el.scrollIntoView({block: 'start'});
});
document.addEventListener('click', e => {
  const t = e.target.closest('[data-wart],a[data-wiki]');
  if (!t) return;
  e.preventDefault();
  wikiOpen(t.dataset.wart || t.dataset.wiki);
});
document.addEventListener('click', async e => {
  const t = e.target;
  try {
    if (t.id === 'wedit') { W.cache = {}; await post('/api/wiki/edit', {id: W.id}); setTimeout(() => S.view === 'wiki' && render(), 4000); }
    else if (t.id === 'wpub') {
      const m = prompt('What changed? (a few words for the history)', ''); if (m === null) return;
      t.disabled = true; t.textContent = 'Publishing…';
      const r = await post('/api/wiki/publish', {message: m}); W.cache = {}; showMsg((r && r.done) || 'Published.', 'ok'); render();
    }
  } catch (err) { alert((err && err.message) || String(err)); render(); }
});
document.addEventListener('change', async e => {
  if (e.target.id !== 'wlive') return;
  const box = e.target;
  try { await post('/api/wiki/settings', {live: box.checked}); }
  catch (err) { box.checked = !box.checked; alert((err && err.message) || String(err)); return; }   // the box shows what is saved
  render();
});
window.addEventListener('focus', () => { const ae = document.activeElement; if (S.view === 'wiki' && (!ae || ae.id !== 'wq')) render(); });
document.addEventListener('input', e => {
  if (e.target.id !== 'wq') return;
  W.q = e.target.value;
  const l = $('#wlist'); if (l) l.innerHTML = wikiList();
  wikiSearch();
});
document.addEventListener('keydown', e => {
  // an Enter that ends an IME word (Japanese, Chinese input) only ends the word
  if (e.target && e.target.id === 'wq' && e.key === 'Enter' && !e.isComposing && e.keyCode !== 229) { const rows = wikiMatches(), first = wikiBest(rows)[0] || rows[0]; if (first) wikiOpen(first.a.id); return; }
  if (e._hxZoomDone) return;
  const mod = e.metaKey || e.ctrlKey;
  if (!mod || e.altKey) return;
  if (e.key === '=' || e.key === '+' || e.key === '-' || e.key === '_' || e.key === '0') {
    e._hxZoomDone = true;
    e.preventDefault();
    if (typeof window.setScale === 'function' && typeof window.zoomPref === 'function') {
      const next = e.key === '0' ? 100 : Math.max(70, Math.min(130, window.zoomPref() + (e.key === '-' || e.key === '_' ? -10 : 10)));
      window.setScale(next);
      return;
    }
    let cur = 100;
    try {
      const raw = parseFloat(localStorage.getItem('hx.uiZoom') || '');
      if (isFinite(raw) && raw >= 70 && raw <= 130) cur = Math.round(raw);
    } catch (err) {}
    const next = e.key === '0' ? 100 : Math.max(70, Math.min(130, cur + (e.key === '-' || e.key === '_' ? -10 : 10)));
    const sc = Math.round(1.5 * (next / 100) * 1000) / 1000;
    document.documentElement.style.setProperty('--ui-scale', String(sc));
    document.documentElement.dataset.uiZoom = String(next);
    try { localStorage.setItem('hx.uiZoom', String(next)); } catch (err) {}
    if (typeof headerHeight === 'function') headerHeight();
  }
});
