/* Hypnomix · Store: "Made by HypnoMix" section. The Hypno Suite plug-ins come with HypnoMix (Setup → Extras), so these
   cards have no download button. Built from the Store state's `first_party` list; filtered by the Store's search words. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX) return;
  const hay = (it) => [it.name, it.about, it.vendor, it.plugin_type, it.kind, (it.formats || []).join(' '), (it.tags || []).join(' '), 'hypnomix included made by'].join(' ').toLowerCase();
  const pitch = (it) => {
    const t = String(it.about || '').trim();
    const m = t.match(/^.*?\.(?=\s|$)/);   // the first real sentence: a full stop inside "BS.1770" does not end it
    const one = m ? m[0] : t;
    return one.length > 150 ? one.slice(0, 147).replace(/\s+\S*$/, '') + '…' : one;
  };
  HX.storeFirstParty = {
    build(data) {
      const list = (data && Array.isArray(data.first_party)) ? data.first_party : [];
      if (!list.length) return null;
      const el = HX.h('section.hx-fp', { 'aria-label': 'Made by HypnoMix' });
      const grid = HX.h('div.hx-fp-grid');
      const count = HX.h('span.hx-fp-count');
      el.append(
        HX.h('div.hx-fp-head', null,
          HX.h('div', null, HX.h('b.hx-fp-title', null, 'Made by HypnoMix'),
            HX.h('span.hx-fp-sub', null, 'The Hypno Suite: our own plug-ins, free and included with HypnoMix')),
          count),
        grid);
      const cards = list.map((it) => {
        const card = HX.h('article.hx-fp-card', { 'data-id': it.id },
          HX.h('div.hx-fp-name', null, it.name, HX.h('span.hx-fp-kind', null, it.plugin_type || it.kind || '')),
          HX.h('p.hx-fp-pitch', null, pitch(it)),
          HX.h('div.hx-fp-fmts', null, ...(it.formats || []).map((f) => HX.h('span.hx-fp-fmt', null, f))),
          HX.h('div.hx-fp-acts', null,
            HX.h('span.hx-fp-incl', null, '✓ Included with HypnoMix'),
            HX.h('button.hx-fp-open', { type: 'button', 'data-info': 'Setup → Extras installs every Hypno Suite plug-in',
              onclick: () => { if (HX.closeAppOverlay) HX.closeAppOverlay(); if (typeof window.openSetup === 'function') window.openSetup('extras'); else if (HX.openAppOverlay) HX.openAppOverlay('setup'); } }, 'Open in Setup → Extras')));
        return { it, card, h: hay(it) };
      });
      grid.append(...cards.map((c) => c.card));
      const api = {
        el,
        filter(words, type) {
          let n = 0;
          cards.forEach((c) => { const on = (!type || type === 'all' || c.it.plugin_type === type) && (!words.length || words.every((w) => c.h.includes(w))); c.card.hidden = !on; if (on) n++; });
          count.textContent = n + ' of ' + cards.length;
          el.hidden = n === 0;
          return n;
        },
      };
      api.filter([]);
      return api;
    },
  };
})();
