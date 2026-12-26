/* Hypnomix · Review: the "Recommended plug-ins" checklist (every scan mode).
   After the scan the server (hypnomix/app/dawrecs.py) says which of HypnoMix's own plug-ins each track and Main could
   use, each with a plain reason. They are all ticked; clear the ones you do not want, then Apply adds the ticked ones
   to the open session (one backup snapshot first; Undo takes them all away again). The cleared ticks are kept per
   scan (POST /api/dawreview/recs_save), so a reload shows the list as it was left.
   A plug-in that starts cleared (HypnoMaster, `default: false`) is kept as "ticked" when the person ticks it.
   Review's Apply All adds the ticked ones too (HX.reviewRecs.pending / applyQuiet).
   review.js only calls HX.reviewRecs.card(data, { draw }) and appends what it returns. */
(function () {
  'use strict';
  const HX = window.HX, h = HX.h;
  const ui = { open: true, busy: '', msg: '' };       // folded or not, what is running, the last answer in words

  const cards = (rec) => ((rec && rec.tracks) || []).concat(rec && rec.master ? [rec.master] : []);
  const every = (rec) => cards(rec).reduce((a, c) => a.concat((c.plugins || []).map((p) => ({ card: c, p }))), []);
  const checkedCount = (rec) => every(rec).filter((x) => x.p.checked).length;
  const uncheckedOf = (rec) => every(rec).filter((x) => !x.p.checked).map((x) => ({ track: x.card.track, id: x.p.id }));
  const tickedOf = (rec) => every(rec).filter((x) => x.p.default === false && x.p.checked).map((x) => ({ track: x.card.track, id: x.p.id }));
  /* how many ticked plug-ins Apply All would still add (none once they are in the session) */
  const pending = (data) => { const rec = data && data.recommendations; return rec && !rec.applied ? checkedCount(rec) : 0; };
  const plural = (n, w) => n + ' ' + w + (n === 1 ? '' : 's');

  function say(ctx, text) { ui.msg = text; if (HX.toast) HX.toast(text); if (ctx && ctx.draw) ctx.draw(); }

  /* ticks clicked quickly are saved one at a time, newest last: two saves on their way at once could land in the wrong
     order and keep the older list */
  const saving = { on: false, next: null };
  async function save(data) {
    if (saving.on) { saving.next = data; return; }
    saving.on = true;
    try { await HX.api.post('/api/dawreview/recs_save', { dir: data.dir, unchecked: uncheckedOf(data.recommendations), ticked: tickedOf(data.recommendations) }); }
    catch (e) { ui.msg = 'Could not keep your ticks: ' + (e && e.message ? e.message : e); }
    saving.on = false;
    if (saving.next) { const d = saving.next; saving.next = null; return save(d); }
  }

  async function applyAll(data, ctx) {
    const rec = data.recommendations;
    if (ui.busy || !checkedCount(rec)) return;
    ui.busy = 'apply'; ui.msg = ''; if (ctx.draw) ctx.draw();
    try {
      const r = (await HX.api.post('/api/dawreview/recs_apply', { dir: data.dir, unchecked: uncheckedOf(rec), ticked: tickedOf(rec) })) || {};   // an empty reply reads as nothing added
      const n = (r.added || []).length, k = (r.skipped || []).length;
      rec.applied = n > 0;
      ui.busy = '';
      say(ctx, n ? 'Added ' + plural(n, 'plug-in') + (k ? ' (' + k + ' left out: ' + ((r.skipped[0] && r.skipped[0].reason) || '') + ')' : '') + (r.snapshot ? ', after saving a backup snapshot' : '') + ((r.warnings || []).length ? '. ' + r.warnings[0].reason : '')
        : (k ? 'Nothing was added: ' + ((r.skipped[0] && r.skipped[0].reason) || '') : 'Nothing is ticked'));
    } catch (e) { ui.busy = ''; say(ctx, 'Could not add the plug-ins: ' + (e && e.message ? e.message : e)); }
  }

  /* Review's Apply All: the same call without the card's own messages; returns what was added and left out */
  async function applyQuiet(data) {
    const rec = data && data.recommendations;
    if (!pending(data)) return { added: [], skipped: [] };
    const r = (await HX.api.post('/api/dawreview/recs_apply', { dir: data.dir, unchecked: uncheckedOf(rec), ticked: tickedOf(rec) })) || {};
    if ((r.added || []).length) rec.applied = true;
    return r;
  }

  async function undoAll(data, ctx) {
    if (ui.busy) return;
    ui.busy = 'undo'; ui.msg = ''; if (ctx.draw) ctx.draw();
    try {
      const r = (await HX.api.post('/api/dawreview/recs_undo', { dir: data.dir })) || {};
      data.recommendations.applied = !!(r.errors && r.errors.length);
      ui.busy = '';
      const notes = (r.notes || []).length ? '. ' + r.notes.join('. ') + '.' : '';   /* already gone / record cleared: say so */
      say(ctx, (r.errors && r.errors.length ? 'Some plug-ins could not be taken away: ' + r.errors[0] : 'Took away ' + plural(r.undone || 0, 'plug-in')) + notes);
    } catch (e) { ui.busy = ''; say(ctx, 'Could not take them away: ' + (e && e.message ? e.message : e)); }
  }

  function tickAll(data, ctx, on) {
    every(data.recommendations).forEach((x) => { x.p.checked = on; });
    save(data); if (ctx.draw) ctx.draw();
  }

  function pluginRow(data, card, p, ctx) {
    const id = 'rvRec-' + (card.track + '-' + p.id).replace(/[^A-Za-z0-9_-]+/g, '_');
    const box = h('input', {
      type: 'checkbox', id, checked: !!p.checked, disabled: !!(ui.busy || data.recommendations.applied),
      onchange: (e) => { p.checked = !!e.target.checked; save(data); if (ctx.draw) ctx.draw(); },
    });
    return h('li.rv-recs-plug', null,
      box,
      h('label', { for: id, title: p.settings ? 'Starts: ' + p.settings : '' },
        h('span.rv-recs-name', null, p.name),
        h('span.rv-recs-why', null, p.why)));
  }

  function trackCard(data, card, ctx, isMaster) {
    return h('section.rv-recs-card' + (isMaster ? '.master' : ''), { 'aria-label': isMaster ? 'Master' : card.track },
      h('header', null, h('b', null, isMaster ? 'Master' : card.track), card.role && !isMaster ? h('small', null, card.role) : null),
      h('ul', null, (card.plugins || []).map((p) => pluginRow(data, card, p, ctx))));
  }

  /* the section review.js puts under the summary: null when this scan has no checklist or nothing to add */
  function card(data, ctx) {
    const rec = data && data.recommendations;
    if (!rec || !rec.count) return null;
    ctx = ctx || {};
    if (ui.dir !== data.dir) { if (ui.dir !== undefined) ui.msg = ''; ui.dir = data.dir; }   /* another scan: the last scan's answer ("Added 3 plug-ins") is not about this list */
    const n = checkedCount(rec), total = every(rec).length;
    const head = h('div.rv-recs-head', null,
      h('div.rv-recs-title', null, h('b', null, h('span.rv-recs-step', null, 'Next step'), 'Recommended plug-ins'),
        h('span.rv-recs-sub', null, n + ' of ' + total + ' ticked. Untick any you do not want; nothing is added until you press Apply (or Apply All).')),
      h('div.rv-recs-acts', null,
        h('button.btn.ghost.rv-recs-all', { type: 'button', disabled: !!ui.busy || !!rec.applied, onclick: () => tickAll(data, ctx, n < total) },
          n < total ? 'Tick all' : 'Untick all'),
        rec.applied ? h('button.btn.rv-recs-undo', { type: 'button', disabled: !!ui.busy, onclick: () => undoAll(data, ctx) }, ui.busy === 'undo' ? 'Taking away…' : 'Undo') : null,
        h('button.btn.primary.rv-recs-apply', { type: 'button', disabled: !!ui.busy || !n || !!rec.applied, onclick: () => applyAll(data, ctx),
          'data-info': 'Add the ticked plug-ins to the open session. A backup snapshot is saved first and Undo takes them away again.' },
          ui.busy === 'apply' ? 'Adding…' : (rec.applied ? 'Added' : 'Apply ' + plural(n, 'plug-in'))),
        h('button.btn.ghost.rv-recs-fold', { type: 'button', 'aria-expanded': String(ui.open),
          onclick: () => { ui.open = !ui.open; if (ctx.draw) ctx.draw(); } }, ui.open ? 'Hide' : 'Show')));
    const body = ui.open ? h('div.rv-recs-body', null,
      (rec.tracks || []).map((c) => trackCard(data, c, ctx, false))
        .concat(rec.master ? [trackCard(data, rec.master, ctx, true)] : [])) : null;
    return h('div.rv-recs#rvRecs', null, head, ui.msg ? h('p.rv-recs-msg', { role: 'status' }, ui.msg) : null, body);
  }

  HX.reviewRecs = { card, checkedCount, uncheckedOf, tickedOf, pending, applyQuiet, ui };
})();
