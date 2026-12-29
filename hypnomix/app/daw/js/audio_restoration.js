/* HypnoDAW · Audio Restoration
   One drawer for the repairs a take usually needs: clipped tops, clicks, hiss,
   plosives, and a long room tail. The original file is never replaced. */
(function () {
  'use strict';
  var root = typeof window !== 'undefined' ? window : globalThis;
  var HX = root.HX = root.HX || {};

  var OPS = [
    { id: 'clip_fix', name: 'Clipped peaks', hint: 'Rebuild flat digital tops' },
    { id: 'declick', name: 'Clicks / pops', hint: 'Repair isolated ticks' },
    { id: 'dehiss', name: 'Noise floor', hint: 'Turn down steady hiss' },
    { id: 'deplosive', name: 'Plosives', hint: 'Ease low thumps on P and B' },
    { id: 'dereverb', name: 'Room reverb', hint: 'Shorten a long room tail' }
  ];
  var LEVELS = ['subtle', 'standard', 'strong'];
  var LEVEL_LABEL = { subtle: 'Subtle', standard: 'Standard', strong: 'Strong' };

  var state = {
    clip: null,
    path: '',
    originalPath: '',
    sessionDir: '',
    intensity: 'standard',
    report: null,
    previewPath: '',
    hearingRestored: false,
    layer: null
  };

  function el(tag, cls) {
    var node = document.createElement(tag);
    if (cls) {
      cls.split(/\s+/).forEach(function (name) {
        if (name) node.classList.add(name);
      });
    }
    return node;
  }

  function text(node, value) {
    node.textContent = value;
    return node;
  }

  function post(url, body) {
    if (HX.api && typeof HX.api.post === 'function') return Promise.resolve(HX.api.post(url, body));
    return fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    }).then(function (res) { return res.json(); });
  }

  function clipPath(ctx) {
    if (!ctx) return '';
    if (typeof ctx === 'string') return ctx;
    if (ctx.path && !ctx.clip) return String(ctx.path);
    var clip = ctx.clip || ctx;
    return String((clip && (clip.path || clip.sourcePath || clip.source)) || ctx.path || '');
  }

  function clipObj(ctx) {
    if (!ctx || typeof ctx === 'string') return null;
    if (ctx.clip) return ctx.clip;
    if (ctx.path || ctx.sourcePath) return ctx;
    return null;
  }

  function sessionDir(ctx) {
    if (ctx && ctx.sessionDir) return String(ctx.sessionDir);
    var session = HX.S && HX.S.session;
    if (!session) return '';
    return String(session.dir || session.folder || '');
  }

  function detach(node) {
    if (!node) return;
    if (typeof node.remove === 'function') {
      try { node.remove(); return; } catch (err) { /* a stand-in DOM may not remove */ }
    }
    var parent = node.parent;
    if (parent && parent.kids) {
      var index = parent.kids.indexOf(node);
      if (index >= 0) parent.kids.splice(index, 1);
    }
  }

  function close() {
    detach(state.layer);
    state.layer = null;
    if (state.clip && state.originalPath && state.hearingRestored) {
      state.clip.path = state.originalPath;
      state.hearingRestored = false;
    }
  }

  function setStatus(message) {
    var node = state.layer && state.layer.querySelector
      ? state.layer.querySelector('.hx-restore-status')
      : null;
    if (node) text(node, message);
  }

  function pillCopy(id, report) {
    var part = (report && report[id]) || {};
    if (id === 'clip_fix') return part.clipped_samples ? (part.clipped_samples + ' clipped') : 'Clear';
    if (id === 'declick') return part.clicks ? (part.clicks + ' found') : 'Clear';
    if (id === 'dehiss') {
      return part.noise_floor_dbfs != null ? (Math.round(part.noise_floor_dbfs) + ' dB') : 'n/a';
    }
    if (id === 'deplosive') return part.bursts ? (part.bursts + ' thumps') : 'Clear';
    if (id === 'dereverb') {
      var tail = part.suggested ? 'Long tail' : 'Short tail';
      var model = part.model_installed ? 'Model installed' : 'Model not installed';
      return tail + ' · ' + model;
    }
    return 'n/a';
  }

  function pillHot(id, report) {
    var part = (report && report[id]) || {};
    return !!part.suggested;
  }

  function selectedOps() {
    if (!state.layer || !state.layer.querySelectorAll) return [];
    var boxes = state.layer.querySelectorAll('input');
    var ids = [];
    for (var i = 0; i < boxes.length; i++) {
      var box = boxes[i];
      if (box.getAttribute && box.getAttribute('type') === 'checkbox' && box.checked && box.getAttribute('data-op')) {
        ids.push(box.getAttribute('data-op'));
      }
    }
    return ids;
  }

  function payload(preview) {
    return {
      path: state.path,
      session_dir: state.sessionDir,
      operations: selectedOps(),
      intensity: state.intensity,
      preview: !!preview
    };
  }

  function fail(err) {
    var message = (err && err.message) ? err.message : 'Restoration could not finish';
    setStatus(message);
    if (HX.toast) HX.toast(message);
  }

  function rememberTake(res, undoable) {
    var clip = state.clip;
    var after = res && (res.output_path || res.path);
    if (!clip || !after) return;
    var before = state.originalPath || clip.path;
    function setPath(next) { clip.path = next; if (clip.sourcePath) clip.sourcePath = next; }
    setPath(after);
    state.hearingRestored = true;
    if (undoable && typeof HX.commitUndoable === 'function') {
      HX.commitUndoable('Audio restoration', {
        alreadyApplied: true,
        undo: function () { setPath(before); state.hearingRestored = false; },
        redo: function () { setPath(after); state.hearingRestored = true; }
      });
    }
  }

  function onPreview() {
    if (state.previewPath && state.clip) {
      state.hearingRestored = !state.hearingRestored;
      state.clip.path = state.hearingRestored ? state.previewPath : state.originalPath;
      var button = state.layer.querySelector('.hx-restore-preview');
      if (button) text(button, state.hearingRestored ? 'Hearing: Restored' : 'Hearing: Original');
      return;
    }
    var ops = selectedOps();
    if (!ops.length) { setStatus('Choose at least one repair.'); return; }
    setStatus('Making a preview…');
    post('/api/daw/restoration/apply', payload(true)).then(function (res) {
      if (!res || res.ok === false) throw new Error((res && res.error) || 'Preview failed');
      state.previewPath = res.output_path;
      rememberTake(res, false);
      var button = state.layer.querySelector('.hx-restore-preview');
      if (button) text(button, 'Hearing: Restored');
      setStatus('Preview is on the clip. Press again to hear the original.');
    }).catch(fail);
  }

  function onApply() {
    var ops = selectedOps();
    if (!ops.length) { setStatus('Choose at least one repair.'); return; }
    setStatus('Writing a new take…');
    post('/api/daw/restoration/apply', payload(false)).then(function (res) {
      if (!res || res.ok === false) throw new Error((res && res.error) || 'Restore failed');
      rememberTake(res, true);
      setStatus('New take is ready. Undo puts the original back.');
    }).catch(fail);
  }

  function onIntensity(event) {
    var raw = event && event.target ? event.target.value : '1';
    var index = parseInt(raw, 10);
    if (isNaN(index) || index < 0 || index > 2) index = 1;
    state.intensity = LEVELS[index];
    var label = state.layer && state.layer.querySelector('.hx-restore-intensity');
    if (label) text(label, LEVEL_LABEL[state.intensity]);
    if (event && event.target && event.target.setAttribute) {
      event.target.setAttribute('aria-valuetext', LEVEL_LABEL[state.intensity]);
    }
  }

  function render(report) {
    detach(state.layer);
    var backdrop = el('div', 'hx-restore-back');
    backdrop.setAttribute('role', 'presentation');
    var dialog = el('div', 'hx-restore');
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'hx-restore-title');

    var head = el('div', 'hx-restore-head');
    var title = el('h2', 'hx-restore-title');
    title.id = 'hx-restore-title';
    title.setAttribute('id', 'hx-restore-title');
    text(title, 'Audio Restoration');
    var sub = el('p', 'hx-restore-sub');
    text(sub, 'A new take is written beside the song. The original recording stays as it is.');
    var closer = el('button', 'hx-restore-close');
    closer.setAttribute('type', 'button');
    text(closer, 'Close');
    closer.addEventListener('click', function (event) {
      if (event && event.stopPropagation) event.stopPropagation();
      close();
    });
    head.append(title);
    head.append(sub);
    head.append(closer);

    var pills = el('div', 'hx-restore-pills');
    pills.setAttribute('role', 'list');
    OPS.forEach(function (op) {
      var pill = el('div', 'hx-restore-pill');
      if (pillHot(op.id, report)) pill.classList.add('is-hot');
      else pill.classList.add('is-ok');
      pill.setAttribute('role', 'listitem');
      var name = el('span', 'hx-restore-pill-name');
      text(name, op.name);
      var value = el('span', 'hx-restore-pill-value');
      text(value, pillCopy(op.id, report));
      pill.append(name);
      pill.append(value);
      pills.append(pill);
    });

    var rows = el('div', 'hx-restore-rows');
    OPS.forEach(function (op) {
      var row = el('label', 'hx-restore-row');
      var box = el('input', 'hx-restore-check');
      box.setAttribute('type', 'checkbox');
      box.setAttribute('data-op', op.id);
      var part = (report && report[op.id]) || {};
      box.checked = !!part.suggested;
      var name = el('span', 'hx-restore-name');
      text(name, op.name);
      var hint = el('span', 'hx-restore-hint');
      text(hint, op.hint);
      row.append(box);
      row.append(name);
      row.append(hint);
      rows.append(row);
    });

    var level = el('div', 'hx-restore-level');
    var levelName = el('span', 'hx-restore-level-label');
    text(levelName, 'Strength');
    var slider = el('input', 'hx-restore-slider');
    slider.setAttribute('type', 'range');
    slider.setAttribute('min', '0');
    slider.setAttribute('max', '2');
    slider.setAttribute('step', '1');
    slider.setAttribute('aria-valuemin', '0');
    slider.setAttribute('aria-valuemax', '2');
    slider.setAttribute('aria-valuenow', '1');
    slider.setAttribute('aria-valuetext', 'Standard');
    slider.value = '1';
    slider.addEventListener('input', onIntensity);
    slider.addEventListener('change', onIntensity);
    var levelValue = el('span', 'hx-restore-intensity');
    text(levelValue, 'Standard');
    var ticks = el('span', 'hx-restore-ticks');
    text(ticks, 'Subtle · Standard · Strong');
    level.append(levelName);
    level.append(slider);
    level.append(levelValue);
    level.append(ticks);

    var note = el('p', 'hx-restore-note');
    text(note, 'Preview lets you A/B before you commit. Apply makes one undoable take.');

    var actions = el('div', 'hx-restore-actions');
    var preview = el('button', 'hx-restore-preview');
    preview.setAttribute('type', 'button');
    text(preview, 'Preview A/B');
    preview.addEventListener('click', function (event) {
      if (event && event.stopPropagation) event.stopPropagation();
      onPreview();
    });
    var apply = el('button', 'hx-restore-apply');
    apply.setAttribute('type', 'button');
    text(apply, 'Apply to New Take (Undoable)');
    apply.addEventListener('click', function (event) {
      if (event && event.stopPropagation) event.stopPropagation();
      onApply();
    });
    actions.append(preview);
    actions.append(apply);

    var status = el('p', 'hx-restore-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    text(status, 'Choose the repairs, then preview or apply.');

    dialog.append(head);
    dialog.append(pills);
    dialog.append(rows);
    dialog.append(level);
    dialog.append(note);
    dialog.append(actions);
    dialog.append(status);
    backdrop.append(dialog);
    backdrop.addEventListener('click', function (event) {
      if (event && event.target === backdrop) close();
    });
    var host = document.body || document.documentElement;
    if (host && host.append) host.append(backdrop);
    state.layer = backdrop;
    state.intensity = 'standard';
  }

  function open(clipCtx) {
    var path = clipPath(clipCtx);
    if (!path) {
      if (HX.toast) HX.toast('Choose an audio clip first.');
      return Promise.resolve(null);
    }
    state.clip = clipObj(clipCtx);
    state.path = path;
    state.originalPath = (state.clip && state.clip.path) || path;
    state.sessionDir = sessionDir(clipCtx);
    state.previewPath = '';
    state.hearingRestored = false;
    state.intensity = 'standard';
    return post('/api/daw/restoration/analyze', { path: path, session_dir: state.sessionDir }).then(function (report) {
      if (!report || report.ok === false) throw new Error((report && report.error) || 'Could not measure this clip');
      state.report = report;
      render(report);
      return report;
    }).catch(function (err) {
      fail(err);
      throw err;
    });
  }

  if (document && document.addEventListener) {
    document.addEventListener('keydown', function (event) {
      if (!state.layer) return;
      if (event && (event.key === 'Escape' || event.key === 'Esc')) close();
    });
  }

  HX.restoration = {
    open: open,
    close: close,
    operations: OPS.map(function (op) { return op.id; })
  };
})();
