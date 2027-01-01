/* HypnoDAW · Producer Style-DNA & PhaseIt v1.0 Studio Drawer
   Scans a local folder of DAW projects (.als, .rpp, .flp, .hypnomix) via
   POST /api/daw/style-dna/scan, renders summary cards and a MUSIC.md preview
   safely with textContent only, saves Taste Memory profiles via
   POST /api/daw/style-dna/save-profile, and displays live PhaseIt v1.0
   odd-meter beat-grid readiness via GET /api/daw/phaseit/status. */
(function () {
  'use strict';
  var root = typeof window !== 'undefined' ? window : globalThis;
  var HX = root.HX = root.HX || {};

  var DAW_LABELS = {
    ableton: 'Ableton Live (.als)',
    reaper: 'REAPER (.rpp)',
    flp: 'FLP (.flp)',
    hypnomix: 'HypnoMix (.hypnomix)'
  };

  var state = {
    layer: null,
    folder: '',
    producerName: '',
    scanning: false,
    saving: false,
    report: null,
    musicMd: '',
    lastSaved: null,
    phaseit: null
  };

  /* ---- DOM helpers (zero HTML string injection) ---------------------- */

  function el(tag, cls) {
    var node = document.createElement(tag);
    if (cls && node.classList && typeof node.classList.add === 'function') {
      cls.split(/\s+/).forEach(function (name) {
        if (name) node.classList.add(name);
      });
    }
    return node;
  }

  function text(node, value) {
    if (node) node.textContent = value == null ? '' : String(value);
    return node;
  }

  function append(parent, child) {
    if (!parent || !child) return child;
    if (typeof parent.appendChild === 'function') {
      parent.appendChild(child);
    } else if (typeof parent.append === 'function') {
      parent.append(child);
    }
    return child;
  }

  function clear(node) {
    if (!node) return;
    if (typeof node.removeChild === 'function') {
      while (node.firstChild) {
        node.removeChild(node.firstChild);
      }
    }
    if (Array.isArray(node.kids)) {
      node.kids.length = 0;
    } else if (Array.isArray(node.children) && !node.firstChild) {
      node.children.length = 0;
    }
    if (node.textContent) node.textContent = '';
  }

  function detach(node) {
    if (!node) return;
    if (typeof node.remove === 'function') {
      try { node.remove(); return; } catch (err) { /* stand-in DOM fallback */ }
    }
    if (node.parentNode && typeof node.parentNode.removeChild === 'function') {
      try { node.parentNode.removeChild(node); return; } catch (err) { /* ignore */ }
    }
    var parent = node.parent;
    if (parent && Array.isArray(parent.kids)) {
      var idx = parent.kids.indexOf(node);
      if (idx >= 0) parent.kids.splice(idx, 1);
    }
  }

  function qs(selector) {
    return (state.layer && typeof state.layer.querySelector === 'function')
      ? state.layer.querySelector(selector)
      : null;
  }

  /* ---- HTTP helpers (existing HX.api / X-Hypnomix token only) -------- */

  function authToken() {
    if (typeof root.HX_TOKEN === 'string' && root.HX_TOKEN) return root.HX_TOKEN;
    if (HX.api && typeof HX.api.token === 'string' && HX.api.token) return HX.api.token;
    return '';
  }

  function parseJsonResponse(res) {
    return res.json().catch(function () { return {}; }).then(function (data) {
      if (!res.ok) {
        var msg = (data && data.error) ? String(data.error) : ('Request failed (' + res.status + ')');
        var err = new Error(msg);
        err.status = res.status;
        err.body = data;
        throw err;
      }
      return data;
    });
  }

  function apiGet(url) {
    if (HX.api && typeof HX.api.get === 'function') {
      return Promise.resolve(HX.api.get(url));
    }
    var headers = {};
    var tok = authToken();
    if (tok) headers['X-Hypnomix'] = tok;
    return fetch(url, { method: 'GET', cache: 'no-store', headers: headers }).then(parseJsonResponse);
  }

  function apiPost(url, body) {
    if (HX.api && typeof HX.api.post === 'function') {
      return Promise.resolve(HX.api.post(url, body));
    }
    var headers = { 'Content-Type': 'application/json' };
    var tok = authToken();
    if (tok) headers['X-Hypnomix'] = tok;
    return fetch(url, {
      method: 'POST',
      cache: 'no-store',
      headers: headers,
      body: JSON.stringify(body || {})
    }).then(parseJsonResponse);
  }

  /* ---- UI status & rendering helpers --------------------------------- */

  function setStatus(message, isError) {
    var node = qs('.hx-sdna-status');
    if (!node) return;
    text(node, message || '');
    if (node.classList && typeof node.classList.toggle === 'function') {
      node.classList.toggle('is-error', !!isError);
    }
  }

  function setBusy() {
    var scanBtn = qs('.hx-sdna-scan-btn');
    var saveBtn = qs('.hx-sdna-save-btn');
    if (scanBtn) {
      scanBtn.disabled = !!state.scanning;
      text(scanBtn, state.scanning ? 'Scanning…' : 'Scan Library');
    }
    if (saveBtn) {
      saveBtn.disabled = !!state.saving || !state.musicMd;
      text(saveBtn, state.saving ? 'Saving…' : 'Save to Taste Memory (MUSIC.md)');
    }
  }

  function formatPairList(pairs, maxItems) {
    if (!Array.isArray(pairs) || !pairs.length) return [];
    var limit = maxItems || 8;
    var out = [];
    for (var i = 0; i < pairs.length && i < limit; i++) {
      var item = pairs[i];
      if (Array.isArray(item) && item.length >= 2) {
        out.push(String(item[0]) + ' (' + String(item[1]) + ')');
      } else if (item != null && String(item).trim()) {
        out.push(String(item));
      }
    }
    return out;
  }

  function renderCard(titleText, primaryText, items, emptyText) {
    var card = el('section', 'hx-sdna-card');
    var heading = el('h3', 'hx-sdna-card-title');
    text(heading, titleText);
    append(card, heading);

    if (primaryText) {
      var primary = el('p', 'hx-sdna-card-value');
      text(primary, primaryText);
      append(card, primary);
    }

    if (items && items.length) {
      var list = el('ul', 'hx-sdna-chip-list');
      for (var i = 0; i < items.length; i++) {
        var li = el('li', 'hx-sdna-chip');
        text(li, items[i]);
        append(list, li);
      }
      append(card, list);
    } else if (!primaryText) {
      var empty = el('p', 'hx-sdna-card-empty');
      text(empty, emptyText || 'None detected');
      append(card, empty);
    }
    return card;
  }

  function renderPhaseitBadge(info) {
    var badge = qs('.hx-sdna-phaseit-badge');
    var detail = qs('.hx-sdna-phaseit-detail');
    if (!badge || !detail) return;

    var ready = !!(info && (info.ready || info.available));
    if (badge.classList) {
      if (typeof badge.classList.remove === 'function') {
        badge.classList.remove('is-ready');
        badge.classList.remove('is-optional');
      }
      if (typeof badge.classList.add === 'function') {
        badge.classList.add(ready ? 'is-ready' : 'is-optional');
      }
    }
    text(badge, ready ? 'Ready' : 'Optional Extra — Install in Setup → Extras');

    if (ready) {
      text(
        detail,
        'PhaseIt v1.0 neural beat & odd-meter tracker (2/4 through 7/8, Apache-2.0) is ready for tempomap --backend phaseit and Arrange Tempo Map.'
      );
    } else {
      var missing = [];
      if (info && info.onnxruntime === false) missing.push('onnxruntime');
      if (info && info.model_present === false) missing.push('phaseit.onnx (~78.5 MB opt-in)');
      var hint = missing.length
        ? ('Missing: ' + missing.join(', ') + '. ')
        : (info && info.reason ? (String(info.reason) + ' ') : '');
      text(
        detail,
        hint + 'Supports odd meters (2/4–7/8) and neural tempo ramps via ONNX Runtime. Never auto-downloads on startup.'
      );
    }
  }

  function renderReport(report, musicMd) {
    var grid = qs('.hx-sdna-cards');
    var preview = qs('.hx-sdna-preview');
    var previewWrap = qs('.hx-sdna-preview-wrap');
    if (!grid || !preview) return;

    clear(grid);
    if (!report) {
      clear(preview);
      if (previewWrap && previewWrap.classList && typeof previewWrap.classList.add === 'function') {
        previewWrap.classList.add('is-empty');
      }
      setBusy();
      return;
    }

    var dawsObj = (report.daws && typeof report.daws === 'object') ? report.daws : {};
    var dawChips = Object.keys(dawsObj).map(function (k) {
      var label = DAW_LABELS[k] || k;
      return label + ': ' + String(dawsObj[k]);
    });
    var scannedCount = Number(report.projects_scanned || 0);
    var scannedPrimary = scannedCount + ' project' + (scannedCount === 1 ? '' : 's') + ' scanned';
    if (report.files_skipped) {
      scannedPrimary += ' · ' + String(report.files_skipped) + ' skipped';
    }
    append(grid, renderCard('DAWs', scannedPrimary, dawChips, 'No supported projects found'));

    var bpmPrimary = report.bpm_median != null ? (String(report.bpm_median) + ' BPM median') : 'No tempo detected';
    var bpmChips = [];
    if (report.bpm_min != null && report.bpm_max != null) {
      bpmChips.push('Range ' + String(report.bpm_min) + '–' + String(report.bpm_max) + ' BPM');
    }
    if (Array.isArray(report.bpm_sweet_spot) && report.bpm_sweet_spot.length === 2) {
      bpmChips.push('Sweet spot ' + String(report.bpm_sweet_spot[0]) + '–' + String(report.bpm_sweet_spot[1]) + ' BPM');
    }
    if (report.avg_track_count) {
      bpmChips.push('Avg ' + String(report.avg_track_count) + ' tracks');
    }
    append(grid, renderCard('Median BPM', bpmPrimary, bpmChips, 'No tempo data'));

    append(grid, renderCard('Meters', '', formatPairList(report.top_meters, 6), 'No time signatures detected'));
    append(grid, renderCard('Keys', '', formatPairList(report.top_keys, 6), 'No key metadata detected'));
    append(grid, renderCard('Signature Plugins', '', formatPairList(report.top_plugins, 10), 'No named plugins detected'));

    var sectionItems = formatPairList(report.top_sections, 8);
    if (Array.isArray(report.top_flows) && report.top_flows.length && Array.isArray(report.top_flows[0])) {
      sectionItems.push('Flow: ' + String(report.top_flows[0][0]));
    }
    append(grid, renderCard('Common Sections', '', sectionItems, 'No markers or locators detected'));

    text(preview, musicMd || '');
    if (previewWrap && previewWrap.classList && typeof previewWrap.classList.remove === 'function') {
      previewWrap.classList.remove('is-empty');
    }
    setBusy();
  }

  /* ---- Core actions -------------------------------------------------- */

  function refreshPhaseitStatus() {
    return apiGet('/api/daw/phaseit/status').then(function (st) {
      state.phaseit = st && typeof st === 'object' ? st : { ok: true, available: false, ready: false };
      renderPhaseitBadge(state.phaseit);
      return state.phaseit;
    }).catch(function (err) {
      var fallback = {
        ok: false,
        available: false,
        ready: false,
        reason: (err && err.message) ? String(err.message) : 'Could not check PhaseIt status.'
      };
      state.phaseit = fallback;
      renderPhaseitBadge(fallback);
      return fallback;
    });
  }

  function scan(opts) {
    var folderInput = qs('.hx-sdna-folder-input');
    var producerInput = qs('.hx-sdna-producer-input');
    var folder = (opts && typeof opts.folder === 'string')
      ? opts.folder.trim()
      : (folderInput && typeof folderInput.value === 'string' ? folderInput.value.trim() : state.folder.trim());
    var producerName = (opts && typeof opts.producerName === 'string')
      ? opts.producerName.trim()
      : ((opts && typeof opts.producer_name === 'string')
        ? opts.producer_name.trim()
        : (producerInput && typeof producerInput.value === 'string' ? producerInput.value.trim() : state.producerName.trim()));

    if (folderInput && folderInput.value !== folder) folderInput.value = folder;
    if (producerInput && producerInput.value !== producerName) producerInput.value = producerName;

    if (!folder) {
      var emptyMsg = 'Enter a project folder path to scan (.als, .rpp, .flp, .hypnomix).';
      setStatus(emptyMsg, true);
      return Promise.resolve({ ok: false, error: emptyMsg });
    }

    state.folder = folder;
    state.producerName = producerName;
    state.scanning = true;
    setBusy();
    setStatus('Scanning project library…', false);

    var body = { folder: folder };
    if (producerName) body.producer_name = producerName;
    if (opts && opts.max_files != null) body.max_files = opts.max_files;

    return apiPost('/api/daw/style-dna/scan', body).then(function (res) {
      state.scanning = false;
      if (!res || res.ok === false || !res.report) {
        var msg = (res && res.error) ? String(res.error) : 'Style-DNA scan failed.';
        setStatus(msg, true);
        setBusy();
        return { ok: false, error: msg };
      }
      state.report = res.report;
      state.musicMd = typeof res.music_md === 'string' ? res.music_md : '';
      renderReport(state.report, state.musicMd);
      var count = Number(res.report.projects_scanned || 0);
      setStatus(
        count > 0
          ? ('Scanned ' + count + ' project' + (count === 1 ? '' : 's') + '. Review MUSIC.md and save to Taste Memory.')
          : 'Scan finished: no readable projects (.als, .rpp, .flp, .hypnomix) were found in that folder.',
        false
      );
      return res;
    }).catch(function (err) {
      state.scanning = false;
      var msg = (err && err.message) ? String(err.message) : 'Style-DNA scan failed.';
      setStatus(msg, true);
      setBusy();
      if (HX.toast) HX.toast(msg);
      return { ok: false, error: msg };
    });
  }

  function saveProfile(opts) {
    var producerInput = qs('.hx-sdna-producer-input');
    var producerName = (opts && typeof opts.producerName === 'string')
      ? opts.producerName.trim()
      : ((opts && typeof opts.producer_name === 'string')
        ? opts.producer_name.trim()
        : (producerInput && typeof producerInput.value === 'string' ? producerInput.value.trim() : state.producerName.trim()));
    var musicMd = (opts && typeof opts.music_md === 'string')
      ? opts.music_md
      : ((opts && typeof opts.musicMd === 'string') ? opts.musicMd : state.musicMd);
    var folder = (opts && typeof opts.folder === 'string') ? opts.folder.trim() : state.folder.trim();

    if (!musicMd && !folder) {
      var msg = 'Scan a project folder first before saving MUSIC.md.';
      setStatus(msg, true);
      return Promise.resolve({ ok: false, error: msg });
    }

    state.producerName = producerName;
    state.saving = true;
    setBusy();
    setStatus('Saving MUSIC.md to Taste Memory…', false);

    var body = { producer_name: producerName };
    if (musicMd) body.music_md = musicMd;
    else if (folder) body.folder = folder;

    return apiPost('/api/daw/style-dna/save-profile', body).then(function (res) {
      state.saving = false;
      if (!res || res.ok === false) {
        var errMsg = (res && res.error) ? String(res.error) : 'Could not save MUSIC.md profile.';
        setStatus(errMsg, true);
        setBusy();
        return { ok: false, error: errMsg };
      }
      state.lastSaved = res;
      var savedMsg = 'Saved Taste Memory profile: ' + String(res.path || 'MUSIC.md') +
        (res.bytes != null ? (' (' + String(res.bytes) + ' bytes)') : '');
      setStatus(savedMsg, false);
      setBusy();
      if (HX.toast) HX.toast('Saved Style-DNA profile (MUSIC.md).');
      return res;
    }).catch(function (err) {
      state.saving = false;
      var msg = (err && err.message) ? String(err.message) : 'Could not save MUSIC.md profile.';
      setStatus(msg, true);
      setBusy();
      if (HX.toast) HX.toast(msg);
      return { ok: false, error: msg };
    });
  }

  /* ---- Drawer construction ------------------------------------------- */

  function buildDrawer() {
    detach(state.layer);

    var backdrop = el('div', 'hx-sdna-back');
    backdrop.setAttribute('role', 'presentation');

    var dialog = el('div', 'hx-sdna');
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    dialog.setAttribute('aria-labelledby', 'hx-sdna-title');

    // Header
    var head = el('div', 'hx-sdna-head');
    var titleWrap = el('div', 'hx-sdna-title-wrap');
    var title = el('h2', 'hx-sdna-title');
    title.id = 'hx-sdna-title';
    title.setAttribute('id', 'hx-sdna-title');
    text(title, 'Producer Style-DNA & PhaseIt Studio');
    var sub = el('p', 'hx-sdna-sub');
    text(sub, 'Analyze local projects (.als, .rpp, .flp, .hypnomix) into Taste Memory (MUSIC.md) and check odd-meter beat tracking.');
    append(titleWrap, title);
    append(titleWrap, sub);

    var closeBtn = el('button', 'hx-sdna-close');
    closeBtn.setAttribute('type', 'button');
    text(closeBtn, 'Close');
    closeBtn.addEventListener('click', function (ev) {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      close();
    });
    append(head, titleWrap);
    append(head, closeBtn);

    // PhaseIt v1.0 readiness banner
    var phaseitBar = el('div', 'hx-sdna-phaseit');
    var phaseitTop = el('div', 'hx-sdna-phaseit-top');
    var phaseitLabel = el('span', 'hx-sdna-phaseit-label');
    text(phaseitLabel, 'PhaseIt v1.0 Beat & Odd-Meter Grid');
    var phaseitBadge = el('span', 'hx-sdna-phaseit-badge is-optional');
    phaseitBadge.setAttribute('role', 'status');
    text(phaseitBadge, 'Checking…');
    var refreshBtn = el('button', 'hx-sdna-refresh-btn');
    refreshBtn.setAttribute('type', 'button');
    text(refreshBtn, 'Refresh');
    refreshBtn.addEventListener('click', function (ev) {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      refreshPhaseitStatus();
    });
    append(phaseitTop, phaseitLabel);
    append(phaseitTop, phaseitBadge);
    append(phaseitTop, refreshBtn);

    var phaseitDetail = el('p', 'hx-sdna-phaseit-detail');
    text(phaseitDetail, 'Supports odd meters (2/4–7/8) and neural tempo ramps via ONNX Runtime. Never auto-downloads on startup.');
    append(phaseitBar, phaseitTop);
    append(phaseitBar, phaseitDetail);

    // Controls row
    var form = el('div', 'hx-sdna-controls');

    var folderLabel = el('label', 'hx-sdna-field hx-sdna-field-folder');
    var folderCap = el('span', 'hx-sdna-field-label');
    text(folderCap, 'Projects folder');
    var folderInput = el('input', 'hx-sdna-input hx-sdna-folder-input');
    folderInput.setAttribute('type', 'text');
    folderInput.setAttribute('placeholder', '~/Music/Projects (.als, .rpp, .flp, .hypnomix)');
    folderInput.setAttribute('aria-label', 'Projects folder path');
    folderInput.value = state.folder || '';
    folderInput.addEventListener('input', function () { state.folder = folderInput.value; });
    append(folderLabel, folderCap);
    append(folderLabel, folderInput);

    var prodLabel = el('label', 'hx-sdna-field hx-sdna-field-producer');
    var prodCap = el('span', 'hx-sdna-field-label');
    text(prodCap, 'Producer name (optional)');
    var prodInput = el('input', 'hx-sdna-input hx-sdna-producer-input');
    prodInput.setAttribute('type', 'text');
    prodInput.setAttribute('placeholder', 'Producer');
    prodInput.setAttribute('aria-label', 'Producer name');
    prodInput.value = state.producerName || '';
    prodInput.addEventListener('input', function () { state.producerName = prodInput.value; });
    append(prodLabel, prodCap);
    append(prodLabel, prodInput);

    var actions = el('div', 'hx-sdna-actions');
    var scanBtn = el('button', 'hx-sdna-scan-btn');
    scanBtn.setAttribute('type', 'button');
    text(scanBtn, 'Scan Library');
    scanBtn.addEventListener('click', function (ev) {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      scan();
    });

    var saveBtn = el('button', 'hx-sdna-save-btn');
    saveBtn.setAttribute('type', 'button');
    saveBtn.disabled = !state.musicMd;
    text(saveBtn, 'Save to Taste Memory (MUSIC.md)');
    saveBtn.addEventListener('click', function (ev) {
      if (ev && ev.stopPropagation) ev.stopPropagation();
      saveProfile();
    });
    append(actions, scanBtn);
    append(actions, saveBtn);

    append(form, folderLabel);
    append(form, prodLabel);
    append(form, actions);

    // Status
    var status = el('p', 'hx-sdna-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    text(status, 'Choose a folder of DAW projects and click Scan Library.');

    // Summary cards
    var cards = el('div', 'hx-sdna-cards');

    // MUSIC.md preview
    var previewWrap = el('div', 'hx-sdna-preview-wrap is-empty');
    var previewHead = el('div', 'hx-sdna-preview-head');
    var previewTitle = el('span', 'hx-sdna-preview-title');
    text(previewTitle, 'MUSIC.md Preview');
    append(previewHead, previewTitle);
    var preview = el('pre', 'hx-sdna-preview');
    append(previewWrap, previewHead);
    append(previewWrap, preview);

    append(dialog, head);
    append(dialog, phaseitBar);
    append(dialog, form);
    append(dialog, status);
    append(dialog, cards);
    append(dialog, previewWrap);
    append(backdrop, dialog);

    backdrop.addEventListener('click', function (ev) {
      if (ev && ev.target === backdrop) close();
    });

    var host = document.body || document.documentElement;
    append(host, backdrop);
    state.layer = backdrop;

    if (state.report) renderReport(state.report, state.musicMd);
    if (state.phaseit) renderPhaseitBadge(state.phaseit);
    setBusy();
  }

  function open(opts) {
    if (opts && typeof opts === 'object') {
      if (typeof opts.folder === 'string') state.folder = opts.folder.trim();
      if (typeof opts.producerName === 'string') state.producerName = opts.producerName.trim();
      else if (typeof opts.producer_name === 'string') state.producerName = opts.producer_name.trim();
    }
    if (!state.layer) {
      buildDrawer();
    } else {
      var folderInput = qs('.hx-sdna-folder-input');
      var prodInput = qs('.hx-sdna-producer-input');
      if (folderInput && opts && typeof opts.folder === 'string') folderInput.value = state.folder;
      if (prodInput && opts && (typeof opts.producerName === 'string' || typeof opts.producer_name === 'string')) {
        prodInput.value = state.producerName;
      }
    }
    return refreshPhaseitStatus();
  }

  function close() {
    detach(state.layer);
    state.layer = null;
  }

  function toggle(opts) {
    if (state.layer) {
      close();
      return false;
    }
    return open(opts);
  }

  if (typeof document !== 'undefined' && document && typeof document.addEventListener === 'function') {
    document.addEventListener('keydown', function (ev) {
      if (!state.layer) return;
      if (ev && (ev.key === 'Escape' || ev.key === 'Esc')) close();
    });
  }

  HX.styleDna = {
    open: open,
    close: close,
    toggle: toggle,
    scan: scan,
    saveProfile: saveProfile,
    refreshPhaseitStatus: refreshPhaseitStatus,
    state: function () {
      return {
        open: !!state.layer,
        folder: state.folder,
        producerName: state.producerName,
        scanning: state.scanning,
        saving: state.saving,
        report: state.report,
        musicMd: state.musicMd,
        lastSaved: state.lastSaved,
        phaseit: state.phaseit
      };
    }
  };
})();
