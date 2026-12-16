/* HypnoDAW · Strip Silence & Dynamic Transient Split (v1.8.0)
   Silence remover and dynamic transient splitter with live waveform
   threshold preview, min-silence, pre/post pad, auto-fade, and 1-click split. */
(function () {
  'use strict';
  const HX = window.HX;
  if (!HX || !HX.h) return;
  const h = HX.h;

  const DEFAULTS = {
    thresholdDb: -34,
    minSilenceMs: 220,
    minActiveMs: 90,
    prePadMs: 25,
    postPadMs: 75,
    fadeMs: 12,
  };

  let overlay = null;
  let opts = Object.assign({}, DEFAULTS);
  let activeClip = null;
  let activeTrack = null;
  let activePeaks = null;

  function dbToLin(db) {
    const n = Number(db);
    return Math.pow(10, (Number.isFinite(n) ? n : -34) / 20);   /* 0 dB is a real threshold, not "missing" */
  }

  /**
   * Pure deterministic silence stripper.
   * peaks: array of normalized peak amplitudes [0..1] across totalDurSec.
   * Returns { kept: [{startSec, endSec}], removedSec: number, gapCount: number }.
   */
  function isPeakSequence(p) {
    return !!(p && (Array.isArray(p) || ArrayBuffer.isView(p)) && p.length > 0);
  }

  function detectActiveRegions(peaks, totalDurSec, cfg) {
    const c = Object.assign({}, DEFAULTS, cfg || {});
    const dur = Math.max(0.05, Number(totalDurSec) || 1);
    if (!isPeakSequence(peaks)) return { kept: [{ startSec: 0, endSec: dur }], removedSec: 0, gapCount: 0 };

    const n = peaks.length;
    const binSec = dur / n;
    const thresh = dbToLin(c.thresholdDb);
    const minSilBins = Math.max(1, Math.round((c.minSilenceMs / 1000) / binSec));
    const minActBins = Math.max(1, Math.round((c.minActiveMs / 1000) / binSec));

    // Mark active bins (works for both plain Array and Float32Array)
    const active = new Array(n);
    for (let idx = 0; idx < n; idx++) active[idx] = Math.abs(Number(peaks[idx]) || 0) >= thresh;

    // Bridge short silent gaps (< minSilenceMs) so breaths/pauses shorter than threshold stay intact
    let i = 0;
    while (i < n) {
      if (!active[i]) {
        let j = i;
        while (j < n && !active[j]) j++;
        if (i > 0 && j < n && (j - i) < minSilBins) {
          for (let k = i; k < j; k++) active[k] = true;
        }
        i = j;
      } else {
        i++;
      }
    }

    // Extract active spans >= minActiveMs
    const rawSpans = [];
    i = 0;
    while (i < n) {
      if (active[i]) {
        let j = i;
        while (j < n && active[j]) j++;
        if ((j - i) >= minActBins) {
          const s = Math.max(0, i * binSec - c.prePadMs / 1000);
          const e = Math.min(dur, j * binSec + c.postPadMs / 1000);
          rawSpans.push({ startSec: s, endSec: e });
        }
        i = j;
      } else {
        i++;
      }
    }

    // Merge overlapping padded spans
    const kept = [];
    for (const sp of rawSpans) {
      if (kept.length && sp.startSec <= kept[kept.length - 1].endSec + 0.002) {
        kept[kept.length - 1].endSec = Math.max(kept[kept.length - 1].endSec, sp.endSec);
      } else {
        kept.push({ startSec: +sp.startSec.toFixed(4), endSec: +sp.endSec.toFixed(4) });
      }
    }

    const keptSec = kept.reduce((acc, sp) => acc + (sp.endSec - sp.startSec), 0);
    const removedSec = Math.max(0, +(dur - keptSec).toFixed(3));
    let gapCount = 0;
    if (kept.length) {
      if (kept[0].startSec > 0.01) gapCount++;
      for (let g = 1; g < kept.length; g++) gapCount++;
      if (dur - kept[kept.length - 1].endSec > 0.01) gapCount++;
    } else {
      gapCount = 1;
    }
    return { kept, removedSec, gapCount };
  }

  function synthDemoPeaks(len) {
    const n = Math.max(64, len || 160);
    const out = new Array(n);
    for (let i = 0; i < n; i++) {
      const p = i / n;
      // 3 distinct vocal phrases separated by quiet noise floor
      const phrase = (p > 0.06 && p < 0.28) || (p > 0.38 && p < 0.64) || (p > 0.74 && p < 0.93);
      out[i] = phrase
        ? Math.min(0.95, 0.25 + 0.55 * Math.abs(Math.sin(i * 0.42)) + 0.15 * Math.abs(Math.cos(i * 1.13)))
        : 0.006 + 0.004 * Math.abs(Math.sin(i * 1.7));
    }
    return out;
  }

  function findSelectedClip() {
    const S = HX.S || {};
    const tracks = HX.allTracks ? HX.allTracks() : (S.tracks || []);
    const cid = S.ui && S.ui.clipId;
    if (cid) {
      for (const t of tracks) {
        const c = (t && t.clips || []).find((x) => x && x.id === cid);
        if (c) return { track: t, clip: c };
      }
    }
    return { track: null, clip: null };
  }

  function clipDurSec(clip) {
    const bpm = (HX.S && HX.S.session && (HX.S.session.tempo || HX.S.session.bpm)) || 120;
    const beats = (clip && Number(clip.len)) || 8;
    return Math.max(0.25, (beats * 60) / bpm);
  }

  function drawPreview(analysis) {
    if (!overlay || overlay.hidden) return;
    const canvas = overlay.querySelector('#hxSsCanvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const w = canvas.width = canvas.clientWidth || 600;
    const ht = canvas.height = canvas.clientHeight || 116;
    const mid = ht / 2;
    const dur = clipDurSec(activeClip);

    ctx.clearRect(0, 0, w, ht);

    // Highlight kept regions
    ctx.fillStyle = 'rgba(16, 185, 129, 0.18)';
    for (const sp of analysis.kept) {
      const x0 = (sp.startSec / dur) * w;
      const x1 = (sp.endSec / dur) * w;
      ctx.fillRect(x0, 0, Math.max(1, x1 - x0), ht);
    }

    // Draw waveform
    const n = activePeaks.length;
    for (let i = 0; i < n; i++) {
      const tSec = ((i + 0.5) / n) * dur;
      const inKept = analysis.kept.some((sp) => tSec >= sp.startSec && tSec <= sp.endSec);
      const x = (i / n) * w;
      const barW = Math.max(1, w / n - 0.5);
      const amp = Math.min(1, Math.abs(activePeaks[i] || 0));
      const hBar = Math.max(1, amp * (mid - 6));
      ctx.fillStyle = inKept ? '#34d399' : 'rgba(239, 68, 68, 0.38)';
      ctx.fillRect(x, mid - hBar, barW, hBar * 2);
    }

    // Threshold lines
    const thY = dbToLin(opts.thresholdDb) * (mid - 6);
    ctx.strokeStyle = '#f59e0b';
    ctx.setLineDash([4, 3]);
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(0, mid - thY); ctx.lineTo(w, mid - thY);
    ctx.moveTo(0, mid + thY); ctx.lineTo(w, mid + thY);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  let usingRealPeaks = false;

  function applyStripSilence() {
    if (!activeClip || !activeTrack) {
      if (HX.toast) HX.toast('Select an audio clip in Arrangement first', 2200);
      return { ok: false, keptCount: 0, reason: 'no_clip' };
    }
    if (activeClip.kind === 'midi') {
      if (HX.toast) HX.toast('Strip Silence works on audio clips (not MIDI clips)', 2400);
      return { ok: false, keptCount: 0, reason: 'midi_clip' };
    }
    if (!usingRealPeaks) {
      if (HX.toast) HX.toast('Waveform peaks are not loaded for this clip yet — cannot cut safely', 2600);
      return { ok: false, keptCount: 0, reason: 'no_peaks' };
    }
    const dur = clipDurSec(activeClip);
    const res = detectActiveRegions(activePeaks, dur, opts);
    if (!res.kept.length) {
      if (HX.toast) HX.toast('Threshold removed entire clip — lower threshold to keep audio', 2400);
      return { ok: false, keptCount: 0, reason: 'all_removed' };
    }
    const bpm = (HX.S && HX.S.session && (HX.S.session.tempo || HX.S.session.bpm)) || 120;
    const secToBeats = (sec) => (sec * bpm) / 60;
    const baseStart = Number(activeClip.start) || 0;
    /* a clip the engine owns: cut the gaps out through the Arrangement's undoable range carve (the same engine steps as
       Delete Selection), right to left so the original region keeps its id for every cut. Splicing only the page's copy
       would show a cut the engine never made (gone on the next session read, and not in the export). */
    if (activeClip.real && HX.mcp && HX.mcp.connected) {
      if (typeof HX.deleteTimeSelection !== 'function') {
        if (HX.toast) HX.toast('Strip Silence needs the Arrangement editor loaded to cut an engine clip', 3200);
        return { ok: false, keptCount: 0, reason: 'no_carve' };
      }
      if (typeof HX.editBlocked === 'function' && HX.editBlocked()) {
        if (HX.toast) HX.toast(HX.editBlocked(), 3600);
        return { ok: false, keptCount: 0, reason: 'blocked' };
      }
      const lenBeats = Number(activeClip.len) || secToBeats(dur);
      const gaps = [];
      let at = 0;
      for (const sp of res.kept) {
        const a = secToBeats(sp.startSec), b = secToBeats(sp.endSec);
        if (a - at > 1e-4) gaps.push([at, a]);
        at = Math.max(at, b);
      }
      if (lenBeats - at > 1e-4) gaps.push([at, lenBeats]);
      const S = HX.S || {};
      const ui = S.ui || (S.ui = {});
      const prevSel = ui.timeSel;
      let cut = 0;
      try {
        for (let gi = gaps.length - 1; gi >= 0; gi--) {
          ui.timeSel = { start: baseStart + gaps[gi][0], end: baseStart + gaps[gi][1], trackIds: [activeTrack.id] };
          if (HX.deleteTimeSelection() !== false) cut++;
        }
      } finally {
        ui.timeSel = prevSel && cut === 0 ? prevSel : null;
        if (HX.arrange) HX.arrange.dirty = true;
      }
      if (HX.toast) HX.toast(cut ? `Strip Silence: cut ${cut} silent gap${cut === 1 ? '' : 's'} (${res.removedSec.toFixed(2)}s) — ⌘Z undoes each cut` : 'Strip Silence: nothing to cut', 3000);
      close();
      return { ok: cut > 0, keptCount: res.kept.length, removedSec: res.removedSec, cuts: cut };
    }
    const baseOffs = Number(activeClip.offs) || 0;
    const fadeBeats = +secToBeats(opts.fadeMs / 1000).toFixed(4);
    const newClips = res.kept.map((sp, idx) => Object.assign({}, activeClip, {
      id: activeClip.id + '_ss_' + idx,
      name: (activeClip.name || 'Clip') + ' #' + (idx + 1),
      start: +(baseStart + secToBeats(sp.startSec)).toFixed(4),
      offs: +(baseOffs + secToBeats(sp.startSec)).toFixed(4),
      len: +(Math.max(0.0625, secToBeats(sp.endSec - sp.startSec))).toFixed(4),
      fadeIn: fadeBeats,
      fadeOut: fadeBeats,
    }));

    const ix = (activeTrack.clips || []).findIndex((c) => c && c.id === activeClip.id);
    if (ix >= 0) {
      activeTrack.clips.splice(ix, 1, ...newClips);
      if (HX.emit) HX.emit('session');
    }
    if (HX.toast) {
      HX.toast(`Strip Silence: kept ${newClips.length} clips, removed ${res.removedSec.toFixed(2)}s silence`, 2600);
    }
    close();
    return { ok: true, keptCount: newClips.length, removedSec: res.removedSec };
  }

  function ensureOverlay() {
    if (overlay) return overlay;
    overlay = h('div.hx-ss-overlay', { id: 'stripSilenceOverlay', hidden: true });
    overlay.addEventListener('click', (e) => { if (e.target === overlay) close(); });
    document.body.appendChild(overlay);
    return overlay;
  }

  function updateLivePreview() {
    if (!overlay || overlay.hidden) return;
    const dur = clipDurSec(activeClip);
    const analysis = detectActiveRegions(activePeaks, dur, opts);
    const statEl = overlay.querySelector('#hxSsStat');
    if (statEl) {
      statEl.textContent = `Keep ${analysis.kept.length} clip${analysis.kept.length === 1 ? '' : 's'} · Remove ${analysis.gapCount} gap${analysis.gapCount === 1 ? '' : 's'} (${analysis.removedSec.toFixed(2)}s)`;
    }
    drawPreview(analysis);
  }

  function render() {
    const o = ensureOverlay();
    const dur = clipDurSec(activeClip);
    const analysis = detectActiveRegions(activePeaks, dur, opts);

    const slider = (id, label, key, min, max, step, unit) => {
      const valEl = h('strong', { id: id + 'Val' }, opts[key] + ' ' + unit);
      const inp = h('input', {
        id, type: 'range', min: String(min), max: String(max), step: String(step), value: String(opts[key]),
        oninput: (e) => {
          opts[key] = Number(e.target.value);
          valEl.textContent = opts[key] + ' ' + unit;
          updateLivePreview();
        },
      });
      return h('label.hx-ss-ctl', null,
        h('span.hx-ss-ctl-top', null, h('span', null, label), valEl),
        inp,
      );
    };

    const canApply = !!(activeClip && activeTrack && activeClip.kind !== 'midi' && usingRealPeaks);
    const dlg = h('div.hx-ss-dlg', { role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Strip Silence' },
      h('div.hx-ss-head', null,
        h('h3', null, 'Strip Silence & Dynamic Split'),
        h('span.hx-ss-clip-tag', null, activeClip ? (activeClip.name || 'Selected Clip') : 'Demo Preview (select audio clip to apply)'),
        h('span.hx-ss-spacer'),
        h('button.hx-ss-btn', { type: 'button', 'aria-label': 'Close Strip Silence', onclick: close }, '✕'),
      ),
      h('div.hx-ss-body', null,
        h('div.hx-ss-wave-wrap', null,
          h('canvas.hx-ss-canvas', { id: 'hxSsCanvas' }),
          h('span.hx-ss-stat', { id: 'hxSsStat' },
            `Keep ${analysis.kept.length} clip${analysis.kept.length === 1 ? '' : 's'} · Remove ${analysis.gapCount} gap${analysis.gapCount === 1 ? '' : 's'} (${analysis.removedSec.toFixed(2)}s)`),
        ),
        h('div.hx-ss-grid', null,
          slider('hxSsThresh', 'Threshold', 'thresholdDb', -60, -6, 1, 'dB'),
          slider('hxSsMinSil', 'Min Silence', 'minSilenceMs', 20, 1200, 10, 'ms'),
          slider('hxSsPrePad', 'Pre-Pad (Attack)', 'prePadMs', 0, 200, 5, 'ms'),
          slider('hxSsPostPad', 'Post-Pad (Release)', 'postPadMs', 0, 400, 5, 'ms'),
          slider('hxSsMinAct', 'Min Clip Length', 'minActiveMs', 20, 600, 10, 'ms'),
          slider('hxSsFade', 'Auto Fade In/Out', 'fadeMs', 0, 80, 2, 'ms'),
        ),
      ),
      h('div.hx-ss-foot', null,
        h('button.hx-ss-btn', { type: 'button', id: 'hxSsResetBtn', onclick: () => { opts = Object.assign({}, DEFAULTS); render(); } }, 'Reset'),
        h('button.hx-ss-btn', { type: 'button', id: 'hxSsCancelBtn', onclick: close }, 'Cancel'),
        h('button.hx-ss-btn.is-primary', { type: 'button', id: 'hxSsApplyBtn', disabled: !canApply, title: canApply ? 'Apply Strip Silence to selected clip' : 'Select an audio clip with loaded waveform peaks to apply', onclick: applyStripSilence }, 'Apply Strip Silence'),
      ),
    );
    o.replaceChildren(dlg);
    drawPreview(analysis);
  }

  function open(clipArg, trackArg) {
    if (clipArg) {
      activeClip = clipArg;
      activeTrack = trackArg || null;
    } else {
      const found = findSelectedClip();
      activeClip = found.clip;
      activeTrack = found.track;
    }
    usingRealPeaks = !!(activeClip && activeClip.kind !== 'midi' && isPeakSequence(activeClip.peaks) && activeClip.peaks.length >= 16);
    activePeaks = usingRealPeaks ? activeClip.peaks : synthDemoPeaks(160);
    const o = ensureOverlay();
    o.hidden = false;
    render();
  }

  function close() {
    if (overlay) overlay.hidden = true;
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && overlay && !overlay.hidden) {
      e.preventDefault();
      e.stopPropagation();
      close();
      return;
    }
    if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
    if (e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && e.code === 'KeyX') {
      const t = e.target;
      if (t && /^(INPUT|TEXTAREA|SELECT)$/i.test(t.tagName || '')) return;
      e.preventDefault();
      open();
    }
  });

  HX.stripSilence = {
    open,
    close,
    isOpen: () => !!(overlay && !overlay.hidden),
    detectActiveRegions,
    apply: applyStripSilence,
    getOptions: () => Object.assign({}, opts),
  };
})();
