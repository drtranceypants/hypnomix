/* HypnoDAW · Audio Restoration
   One drawer for the repairs a take usually needs: clipped tops, clicks, hiss,
   plosives, and a long room tail. The original file is never replaced.

   The clip's audio is swapped through one op (`clipAudioSource`): `path` and `sourcePath`
   always move together. Preview A/B swaps it live without an undo entry (Close always puts
   the original back); Apply is one HX.commit step, so Undo restores both fields.

   After Apply the take is offered to the running engine (POST /api/daw/restoration/swap-live):
   when the engine imports it onto the clip's track and mutes the original region, the same
   undo step afterwards flips the two regions' mute (`region_mute`) on Undo / Redo. With no
   engine the page's clip swap is all there is, and the status line says so. */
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
  var PARAM = 'clipAudioSource';
  var SWAP_URL = '/api/daw/restoration/swap-live';
  var MSG_LIVE = 'Swapped live in engine (original muted). Undo puts the original back.';
  var MSG_LOCAL = 'Saved restored take & updated clip. Undo puts the original back.';

  var state = {
    clip: null,
    track: null,
    path: '',
    original: null,          // { path, sourcePath } the clip goes back to on Original / Close
    originalPath: '',
    sessionDir: '',
    intensity: 'standard',
    report: null,
    previewPath: '',
    previewKey: '',
    hearingRestored: false,
    applied: false,
    appliedPath: '',
    swappedLive: false,
    activeRegionId: '',
    swapChain: Promise.resolve(),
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

  function authToken() {
    if (typeof root.HX_TOKEN === 'string' && root.HX_TOKEN) return root.HX_TOKEN;
    if (HX.api && typeof HX.api.token === 'string' && HX.api.token) return HX.api.token;
    return '';
  }

  function post(url, body) {
    if (HX.api && typeof HX.api.post === 'function') return Promise.resolve(HX.api.post(url, body));
    var headers = { 'Content-Type': 'application/json' };
    var tok = authToken();
    if (tok) headers['X-Hypnomix'] = tok;
    return fetch(url, {
      method: 'POST',
      headers: headers,
      body: JSON.stringify(body)
    }).then(function (res) { return res.json(); });
  }

  /* ---- which clip ---------------------------------------------------- */

  function audioPathOf(clip) {
    if (!clip || typeof clip !== 'object') return '';
    return String(clip.path || clip.sourcePath || '');
  }

  function isAudioClip(clip) {
    if (!clip || typeof clip !== 'object') return false;
    if (clip.kind && clip.kind !== 'audio') return false;
    return !!audioPathOf(clip);
  }

  function hit(id) {
    if (!id || typeof HX.findClip !== 'function') return null;
    try {
      var f = HX.findClip(id);
      return f && f.clip && isAudioClip(f.clip) ? { clip: f.clip, track: f.track || null } : null;
    } catch (err) { return null; }
  }

  function sessionTracks() {
    var session = HX.S && HX.S.session;
    return (session && Array.isArray(session.tracks)) ? session.tracks : [];
  }

  /* The selected audio clip (HX.S.ui / HX.selectedClip / HX.arrange), or the only audio clip there is. */
  function selectedClipCtx() {
    var ui = (HX.S && HX.S.ui) || {};
    var ids = [];
    if (ui.clipId) ids.push(ui.clipId);
    if (typeof HX.selectedClipIds === 'function') {
      try { (HX.selectedClipIds() || []).forEach(function (id) { if (ids.indexOf(id) < 0) ids.push(id); }); } catch (err) { /* none */ }
    }
    (Array.isArray(ui.clipSel) ? ui.clipSel : []).forEach(function (id) { if (ids.indexOf(id) < 0) ids.push(id); });
    for (var i = 0; i < ids.length; i++) {
      var found = hit(ids[i]);
      if (found) return found;
    }
    var picked = HX.selectedClip;
    if (typeof picked === 'function') { try { picked = picked(); } catch (err) { picked = null; } }
    if (picked) {
      if (picked.clip && isAudioClip(picked.clip)) return { clip: picked.clip, track: picked.track || null };
      if (isAudioClip(picked)) return hit(picked.id) || { clip: picked, track: null };
      if (typeof picked === 'string') { var byId = hit(picked); if (byId) return byId; }
    }
    var arr = HX.arrange || {};
    var arrSel = arr.selectedClip || arr.selected || null;
    if (arrSel) {
      if (arrSel.clip && isAudioClip(arrSel.clip)) return { clip: arrSel.clip, track: arrSel.track || null };
      if (isAudioClip(arrSel)) return hit(arrSel.id) || { clip: arrSel, track: null };
    }
    var all = [];
    var onSelectedTrack = [];
    sessionTracks().forEach(function (track) {
      if (!track || track.isMaster) return;
      (track.clips || []).forEach(function (clip) {
        if (!isAudioClip(clip)) return;
        all.push({ clip: clip, track: track });
        if (ui.trackId && track.id === ui.trackId) onSelectedTrack.push({ clip: clip, track: track });
      });
    });
    if (onSelectedTrack.length === 1) return onSelectedTrack[0];
    if (all.length === 1) return all[0];
    return null;
  }

  function isEmptyCtx(ctx) {
    if (!ctx) return true;
    if (typeof ctx === 'string') return !ctx.trim();
    if (typeof ctx !== 'object') return true;
    return !ctx.clip && !ctx.path && !ctx.sourcePath;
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
    if (ctx && typeof ctx === 'object' && ctx.sessionDir) return String(ctx.sessionDir);
    var session = HX.S && HX.S.session;
    if (!session) return '';
    return String(session.path || session.dir || session.folder || '');
  }

  /* ---- the clip-audio op: page, engine, undo -------------------------- */

  function sourceOf(clip) {
    return { path: clip ? (clip.path || '') : '', sourcePath: clip ? (clip.sourcePath || clip.path || '') : '' };
  }

  function take(path) { return { path: String(path || ''), sourcePath: String(path || '') }; }

  function opClip(op) {
    var found = op && op.key && typeof HX.findClip === 'function' ? (function () {
      try { return HX.findClip(op.key); } catch (err) { return null; }
    })() : null;
    if (found && found.clip) return { clip: found.clip, track: found.track || null };
    return { clip: (op && op.clip) || null, track: (op && op.track) || null };
  }

  var handler = {
    storeOwned: true,
    get: function (op) { var f = opClip(op); return f.clip ? sourceOf(f.clip) : op.before; },
    apply: function (op, v) {
      var f = opClip(op);
      var clip = f.clip;
      if (!clip || !v) return;
      clip.path = v.path;
      clip.sourcePath = v.sourcePath || v.path;
      if (HX.arrange) HX.arrange.dirty = true;
      if (typeof HX.emit === 'function') {
        try { HX.emit('clip-audio', { trackId: op.trackId, key: op.key, path: clip.path }); } catch (err) { /* listeners only */ }
      }
    },
    send: function (op, v) {
      if (op && op.engineSwap) return sendEngineSwap(op, v);
      var f = opClip(op);
      var clip = f.clip;
      var path = v && v.path;
      if (!clip || !path) return null;
      if (typeof HX.swapClipAudio === 'function') return HX.swapClipAudio(f.track, clip, path, op);
      if (typeof HX.refreshClipAudio === 'function') return HX.refreshClipAudio(clip, path, f.track);
      if (typeof HX.log === 'function') HX.log('mock', 'clip_audio_source ' + JSON.stringify({ regionId: clip.id, path: path }));
      return null;
    }
  };
  HX.opHandlers = HX.opHandlers || {};
  HX.opHandlers[PARAM] = handler;

  /* An Apply the engine took live: two regions, one heard. Undo hears the original again, Redo the take. */
  function sendEngineSwap(op, v) {
    var M = HX.mcp;
    var ids = op.engineSwap;
    if (!M || !M.connected || typeof M.call !== 'function' || !ids) return null;
    var restored = !!(v && op.after && v.path === op.after.path);
    if (state.clip && op.key != null && String(op.key) === String(state.clip.id)) {
      state.activeRegionId = restored ? ids.restoredRegionId : ids.originalRegionId;
    }
    return Promise.all([
      M.call('region_mute', { region_id: ids.originalRegionId, muted: restored }),
      M.call('region_mute', { region_id: ids.restoredRegionId, muted: !restored })
    ]);
  }

  function makeOp(before, after) {
    var clip = state.clip;
    return {
      trackId: state.track ? state.track.id : (clip && clip.trackId) || null,
      param: PARAM,
      key: clip ? clip.id : null,
      clip: clip,
      track: state.track,
      before: before,
      after: after
    };
  }

  /* Preview / Original / Close: heard at once, no undo entry. */
  function swapLive(next) {
    if (!state.clip) return;
    var op = makeOp(sourceOf(state.clip), next);
    handler.apply(op, next);
    try {
      Promise.resolve(handler.send(op, next)).catch(function (err) {
        if (HX.log) HX.log('err', 'restoration preview · ' + ((err && err.message) || err));
      });
    } catch (err) {
      if (HX.log) HX.log('err', 'restoration preview · ' + ((err && err.message) || err));
    }
  }

  /* Apply: one undo step through HX.commit (setLocal + send), falling back to commitUndoable. */
  function commitTake(op, before, after) {
    if (typeof HX.commit === 'function') return Promise.resolve(HX.commit('Audio restoration', [op]));
    handler.apply(op, after);
    try { Promise.resolve(handler.send(op, after)).catch(function () {}); } catch (err) { /* page copy is right */ }
    if (typeof HX.commitUndoable === 'function') {
      return Promise.resolve(HX.commitUndoable('Audio restoration', {
        alreadyApplied: true,
        ops: [op],
        undo: function () { handler.apply(op, before); return handler.send(op, before); },
        redo: function () { handler.apply(op, after); return handler.send(op, after); }
      }));
    }
    return Promise.resolve(null);
  }

  /* ---- drawer -------------------------------------------------------- */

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
    if (state.clip && state.original && state.hearingRestored) swapLive(state.original);
    state.hearingRestored = false;
  }

  function setStatus(message) {
    var node = state.layer && state.layer.querySelector
      ? state.layer.querySelector('.hx-restore-status')
      : null;
    if (node) text(node, message);
  }

  function setPreviewButton(label) {
    var button = state.layer && state.layer.querySelector ? state.layer.querySelector('.hx-restore-preview') : null;
    if (button) text(button, label);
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

  function settingsKey() {
    return selectedOps().join(',') + '|' + state.intensity + '|' + state.path;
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

  /* A repair box or the strength changed: the old preview no longer matches. */
  function invalidatePreview() {
    var had = !!state.previewPath;
    state.previewPath = '';
    state.previewKey = '';
    if (state.hearingRestored && state.original) swapLive(state.original);
    state.hearingRestored = false;
    if (had) {
      setPreviewButton('Preview A/B');
      setStatus('Settings changed. Press Preview A/B to hear them.');
    }
  }

  function onPreview() {
    var key = settingsKey();
    if (state.previewPath && state.previewKey === key && state.clip) {
      state.hearingRestored = !state.hearingRestored;
      swapLive(state.hearingRestored ? take(state.previewPath) : state.original);
      setPreviewButton(state.hearingRestored ? 'Hearing: Restored' : 'Hearing: Original');
      return Promise.resolve(state.hearingRestored);
    }
    var ops = selectedOps();
    if (!ops.length) { setStatus('Choose at least one repair.'); return Promise.resolve(null); }
    setStatus('Making a preview…');
    return post('/api/daw/restoration/apply', payload(true)).then(function (res) {
      if (!res || res.ok === false) throw new Error((res && res.error) || 'Preview failed');
      if (settingsKey() !== key || !state.layer) return null;   // changed (or closed) while it rendered
      var out = res.output_path || res.path;
      if (!out) throw new Error('Preview failed');
      state.previewPath = out;
      state.previewKey = key;
      if (state.clip) {
        swapLive(take(out));
        state.hearingRestored = true;
      }
      setPreviewButton('Hearing: Restored');
      setStatus('Preview is on the clip. Press again to hear the original.');
      return true;
    }).catch(fail);
  }

  function clipNumber(clip, key) {
    var v = clip ? Number(clip[key]) : NaN;
    return isFinite(v) && v >= 0 ? v : null;
  }

  /* The applied take, offered to the engine: on the clip's track at the clip's place (the engine knows its exact samples
     and trim), the original muted. Undo may come before the answer: then the engine is put back to the original too.
     Consecutive Applies in one open drawer chain on swapChain and target the currently active engine region id. */
  function swapInEngine(op, out, originalPath) {
    var run = function () {
      var clip = op.clip;
      var body = { restored_path: out, session_dir: state.sessionDir };
      if (originalPath && originalPath !== out) body.original_path = originalPath;
      if (op.trackId != null && op.trackId !== '') body.track_id = String(op.trackId);
      var targetRegionId = state.activeRegionId || (clip && clip.id != null && clip.id !== '' ? String(clip.id) : '');
      if (targetRegionId) body.region_id = targetRegionId;
      var start = clipNumber(clip, 'start');
      if (start !== null) body.start_beat = start;
      var len = clipNumber(clip, 'len');
      if (len) body.length_beats = len;
      return post(SWAP_URL, body).then(function (res) {
        var live = !!(res && res.ok !== false && res.swapped_live === true && res.restored_region_id && body.region_id);
        if (live) op.engineSwap = { originalRegionId: body.region_id, restoredRegionId: String(res.restored_region_id) };
        if (live && sourceOf(opClip(op).clip).path !== out) {
          return Promise.resolve(sendEngineSwap(op, op.before)).catch(function (err) {
            if (HX.log) HX.log('err', 'restoration swap · ' + ((err && err.message) || err));
          }).then(function () { return res; });
        }
        if (live) state.activeRegionId = String(res.restored_region_id);
        state.swappedLive = live;
        setStatus(live ? MSG_LIVE : MSG_LOCAL);
        if (!live && res && (res.note || res.error) && HX.log) HX.log('info', 'restoration swap · ' + (res.note || res.error));
        return res;
      }, function (err) {
        state.swappedLive = false;
        setStatus(MSG_LOCAL);
        if (HX.log) HX.log('err', 'restoration swap · ' + ((err && err.message) || err));
        return null;
      });
    };
    var next = state.swapChain.then(run, run);
    state.swapChain = next.then(function () {}, function () {});
    return next;
  }

  function onApply() {
    var ops = selectedOps();
    if (!ops.length) { setStatus('Choose at least one repair.'); return Promise.resolve(null); }
    setStatus('Writing a new take…');
    return post('/api/daw/restoration/apply', payload(false)).then(function (res) {
      if (!res || res.ok === false) throw new Error((res && res.error) || 'Restore failed');
      var out = res.output_path || res.path;
      if (!out) throw new Error('Restore failed');
      var before = state.original || (state.clip ? sourceOf(state.clip) : take(state.path));
      var after = take(out);
      var originalPath = (before && before.path) || state.originalPath;
      state.applied = true;
      state.appliedPath = out;
      state.swappedLive = false;
      state.hearingRestored = false;
      state.previewPath = '';
      state.previewKey = '';
      state.original = after;
      state.originalPath = out;
      state.path = out;
      setPreviewButton('Preview A/B');
      var op = state.clip ? makeOp(before, after) : null;
      var done = op ? commitTake(op, before, after) : Promise.resolve(null);
      setStatus(MSG_LOCAL);
      var live = op && state.sessionDir ? swapInEngine(op, out, originalPath) : Promise.resolve(null);
      return Promise.all([done, live]).then(function (both) { return both[0]; });
    }).catch(fail);
  }

  function onIntensity(event) {
    var raw = event && event.target ? event.target.value : '1';
    var index = parseInt(raw, 10);
    if (isNaN(index) || index < 0 || index > 2) index = 1;
    var next = LEVELS[index];
    var changed = next !== state.intensity;
    state.intensity = next;
    var label = state.layer && state.layer.querySelector('.hx-restore-intensity');
    if (label) text(label, LEVEL_LABEL[state.intensity]);
    if (event && event.target && event.target.setAttribute) {
      event.target.setAttribute('aria-valuetext', LEVEL_LABEL[state.intensity]);
      event.target.setAttribute('aria-valuenow', String(index));
    }
    if (changed) invalidatePreview();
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
      box.addEventListener('change', invalidatePreview);
      box.addEventListener('input', invalidatePreview);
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
    var ctx = clipCtx;
    if (isEmptyCtx(ctx)) ctx = selectedClipCtx();
    var path = clipPath(ctx);
    if (!path) {
      if (HX.toast) HX.toast('Choose an audio clip first.');
      return Promise.resolve(null);
    }
    if (state.layer) close();
    state.clip = clipObj(ctx);
    state.track = (ctx && typeof ctx === 'object' && ctx.track) || null;
    state.path = path;
    state.original = state.clip ? sourceOf(state.clip) : take(path);
    state.originalPath = state.original.path || path;
    state.sessionDir = sessionDir(ctx);
    state.previewPath = '';
    state.previewKey = '';
    state.hearingRestored = false;
    state.applied = false;
    state.appliedPath = '';
    state.swappedLive = false;
    state.activeRegionId = (state.clip && state.clip.id != null && state.clip.id !== '') ? String(state.clip.id) : '';
    state.swapChain = Promise.resolve();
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

  if (typeof document !== 'undefined' && document && document.addEventListener) {
    document.addEventListener('keydown', function (event) {
      if (!state.layer) return;
      if (event && (event.key === 'Escape' || event.key === 'Esc')) close();
    });
  }

  HX.restoration = {
    open: open,
    close: close,
    preview: onPreview,
    apply: onApply,
    selectedClip: selectedClipCtx,
    state: function () {
      return {
        path: state.path,
        originalPath: state.originalPath,
        previewPath: state.previewPath,
        hearingRestored: state.hearingRestored,
        applied: state.applied,
        appliedPath: state.appliedPath,
        swappedLive: state.swappedLive,
        open: !!state.layer
      };
    },
    operations: OPS.map(function (op) { return op.id; })
  };
})();
