/* Hypnomix · Undo history panel: lists S.history and S.future (newest at top),
   click or Enter jumps by undoing/redoing in order, stopping and saying so on the first failure.
   Keyboard: ArrowUp / ArrowDown / Home / End move through the list, Enter jumps. */
(function () {
  'use strict';
  const HX = window.HX, S = HX.S, h = HX.h;
  /* a jump by keyboard re-renders the list: the focus goes to the new current step, so the keyboard stays on it */
  let keepFocus = false;

  /* Build the display list, newest at top:
     - S.future[0 .. last] (redoable future steps, newest first)
     - S.history[last .. 0] (applied steps, most recent = current)
     - Initial state (undo all) */
  HX.historyItems = function () {
    const items = [];
    const fut = S.future || [];
    const hist = S.history || [];
    for (let i = 0; i < fut.length; i++) {
      items.push({
        kind: 'future',
        label: fut[i].label || '(edit)',
        steps: fut.length - i,
        dir: 'redo',
        entry: fut[i],
      });
    }
    for (let i = hist.length - 1; i >= 0; i--) {
      const isCur = i === hist.length - 1;
      items.push({
        kind: isCur ? 'current' : 'past',
        label: hist[i].label || '(edit)',
        steps: hist.length - 1 - i,
        dir: 'undo',
        entry: hist[i],
      });
    }
    items.push({
      kind: hist.length === 0 ? 'current' : 'past',
      label: 'Initial state',
      steps: hist.length,
      dir: 'undo',
      entry: null,
    });
    return items;
  };

  /* Jump to a history item: runs `steps` undos or redos in order, stopping on the first failure. */
  /* how far the item is from where the history is now (the list can be older than the stacks: a second click while
     a jump is on its way); null when its step is not in the history any more */
  function stepsNow(item) {
    if (!item.entry) return { dir: 'undo', steps: (S.history || []).length };
    const hi = (S.history || []).indexOf(item.entry);
    if (hi >= 0) return { dir: 'undo', steps: S.history.length - 1 - hi };
    const fi = (S.future || []).indexOf(item.entry);
    if (fi >= 0) return { dir: 'redo', steps: S.future.length - fi };
    return null;
  }
  let jumping = false;
  HX.jumpHistory = async function (item) {
    if (!item) return { ok: true, done: 0, total: 0 };
    if (jumping) return { ok: false, done: 0, total: 0, error: 'busy' };   /* a double click or a second Enter: one jump at a time */
    const at = stepsNow(item);
    if (!at) { HX.toast('That step is not in the history any more'); return { ok: false, done: 0, total: 0, error: 'gone' }; }
    if (!at.steps) return { ok: true, done: 0, total: 0 };
    if (HX.editBlocked && HX.editBlocked()) {
      const why = HX.editBlocked();
      HX.toast(why, 3600);
      return { ok: false, done: 0, total: at.steps, error: why };
    }
    jumping = true;
    try { return await run(at.dir, at.steps, item); } finally { jumping = false; }
  };
  async function run(dir, total, item) {
    let done = 0, left = total;
    const stopped = (why) => {
      const msg = 'Stopped after ' + done + ' of ' + total + ' ' + dir + (total === 1 ? '' : 's') + ': ' + why;
      HX.toast(msg, 4200);
      HX.log('err', 'history · ' + msg);
      return { ok: false, done, total, error: msg };
    };
    while (left > 0) {
      const stack = dir === 'undo' ? S.history : S.future;
      const beforeLen = stack.length;
      if (!beforeLen) break;
      /* an undo that throws (the engine went away mid-jump) ends the jump with a message, not an unhandled rejection */
      try { await (dir === 'undo' ? HX.undo() : HX.redo()); }
      catch (e) { return stopped('step failed' + (e && e.message ? ' (' + e.message + ')' : '')); }
      const afterLen = (dir === 'undo' ? S.history : S.future).length;
      if (afterLen >= beforeLen) return stopped('step failed');
      done++; left--;
      /* one step can take more than one entry off the stack (undoing a plug-in drops the steps that pointed at it):
         the distance to the chosen step is measured again, so the jump stops AT it and never runs past it */
      const now = item ? stepsNow(item) : null;
      if (now) left = now.dir === dir ? Math.min(left, now.steps) : 0;
    }
    return { ok: true, done, total };
  }

  HX.renderHistory = function (container) {
    if (!container) return;
    container.innerHTML = '';
    const items = HX.historyItems();
    const list = h('div.hist-list', { role: 'listbox', 'aria-label': 'Undo history' });
    if (items.length <= 1 && !S.history.length && !S.future.length) {
      container.append(h('div.msg.sys', null, 'No edits yet. Changes you make appear here so you can jump back or forward.'));
    }
    const curIdx = Math.max(0, items.findIndex((it) => it.kind === 'current'));
    const rows = items.map((it, idx) => {
      const cls = 'button.hist-item' + (it.kind === 'current' ? '.cur' : it.kind === 'future' ? '.fut' : '');
      const tag = it.kind === 'current' ? 'current' : it.kind === 'future' ? 'redo +' + it.steps : 'undo ' + it.steps;
      const row = h(cls, {
        type: 'button',
        role: 'option',
        'aria-selected': it.kind === 'current' ? 'true' : 'false',
        tabindex: idx === curIdx ? '0' : '-1',
        'data-info': it.kind === 'current' ? 'Current state' : (it.dir === 'redo' ? 'Redo ' + it.steps + ' step' + (it.steps === 1 ? '' : 's') + ' to ' + it.label : 'Undo ' + it.steps + ' step' + (it.steps === 1 ? '' : 's') + ' to ' + it.label),
        onclick: () => HX.jumpHistory(it),
      }, h('span.hist-lbl', null, it.label), h('small.hist-tag', null, tag));
      list.append(row);
      return row;
    });

    list.addEventListener('keydown', (e) => {
      const cur = rows.indexOf(document.activeElement);
      if (cur < 0) return;
      let next = -1;
      if (e.key === 'ArrowDown') next = Math.min(rows.length - 1, cur + 1);
      else if (e.key === 'ArrowUp') next = Math.max(0, cur - 1);
      else if (e.key === 'Home') next = 0;
      else if (e.key === 'End') next = rows.length - 1;
      else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        e.stopPropagation();
        keepFocus = true;
        Promise.resolve(HX.jumpHistory(items[cur])).finally(() => { keepFocus = false; });
        return;
      } else return;
      e.preventDefault();
      e.stopPropagation();
      rows.forEach((r, i) => { r.tabIndex = i === next ? 0 : -1; });
      rows[next].focus();
    });

    container.append(list);
    if (keepFocus && rows[curIdx]) rows[curIdx].focus();
  };
})();
