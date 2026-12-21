/* Hypnomix · calm plug-in crash / hang / scan-failure / watchdog-bypass notices.
   Reads tools/list at runtime and hides itself when plugin_scan_status and plugin_blocklist are missing.
   Shows a calm message once per plug-in: what happened, that the session is safe, and Keep it off / Try again. */
(function () {
  'use strict';
  const HX = window.HX;
  const STORAGE_KEY = 'hx_plugin_health_kept_off_v1';
  const HANG_RE = /hung|watchdog/i;
  const HUNG_KEY = 'hx_plugin_health_hung_seen_v1';   /* the app's hung_at last acted on: a reload does not ask again */
  const SAFE_LOAD_KEY = 'hx_plugin_health_safe_load_seen_v1';
  const RESCAN_FORMATS = ['vst3', 'au', 'vst', 'lv2'];  /* the formats plugin_rescan takes (others: rescan them all) */

  function loadKeptOff() {
    const s = new Set();
    /* two sources, read apart: a damaged browser copy must not lose the choices kept in the app's settings */
    try {
      if (typeof localStorage !== 'undefined') {
        const raw = localStorage.getItem(STORAGE_KEY);
        const arr = raw ? JSON.parse(raw) : null;
        if (Array.isArray(arr)) arr.forEach((k) => { if (k != null) s.add(String(k)); });
      }
    } catch (e) {}
    try {
      if (HX && HX.prefs && typeof HX.prefs.get === 'function') {
        const saved = HX.prefs.get('pluginHealthKeptOff', null);
        if (Array.isArray(saved)) saved.forEach((k) => s.add(String(k)));
      }
    } catch (e) {}
    return s;
  }
  function saveKeptOff(s) {
    const arr = Array.from(s);
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(arr));
      }
      if (HX && HX.prefs && typeof HX.prefs.set === 'function') {
        HX.prefs.set('pluginHealthKeptOff', arr);
      }
    } catch (e) {}
  }
  function loadHungSeen() {
    try {
      if (HX && HX.prefs && typeof HX.prefs.get === 'function') {
        const p = HX.prefs.get('pluginHealthHungSeen', '');
        if (p) return String(p);
      }
      return (typeof localStorage !== 'undefined' && localStorage.getItem(HUNG_KEY)) || '';
    } catch (e) { return ''; }
  }
  function saveHungSeen(v) {
    try {
      if (typeof localStorage !== 'undefined') localStorage.setItem(HUNG_KEY, String(v));
      if (HX && HX.prefs && typeof HX.prefs.set === 'function') HX.prefs.set('pluginHealthHungSeen', String(v));
    } catch (e) {}
  }
  let safeLoadSeenMem = '';
  function loadSafeSeen() {
    try {
      if (HX && HX.prefs && typeof HX.prefs.get === 'function') {
        const p = HX.prefs.get('pluginHealthSafeLoadSeen', '');
        if (p) return String(p);
      }
      const ls = (typeof localStorage !== 'undefined' && localStorage.getItem(SAFE_LOAD_KEY)) || '';
      return ls || safeLoadSeenMem;
    } catch (e) { return safeLoadSeenMem; }
  }
  function saveSafeSeen(v) {
    const val = String(v || '');
    safeLoadSeenMem = val;
    try {
      if (typeof localStorage !== 'undefined') {
        if (val) localStorage.setItem(SAFE_LOAD_KEY, val);
        else if (typeof localStorage.removeItem === 'function') localStorage.removeItem(SAFE_LOAD_KEY);
      }
      if (HX && HX.prefs && typeof HX.prefs.set === 'function') HX.prefs.set('pluginHealthSafeLoadSeen', val);
    } catch (e) {}
  }
  function basename(p) {
    if (!p) return '';
    const parts = String(p).replace(/[\\/]+$/, '').split(/[\\/]/);
    return parts[parts.length - 1] || String(p);
  }
  const AU_KINDS = { aufx: 'AU effect', aumf: 'AU effect', aumu: 'AU instrument', aumi: 'AU MIDI effect' };
  /* The engine's reason, made fit to show: an [Info] progress line is no reason at all, and a file path (a cache in the
     person's Library, with their user name in it) is left out. */
  function friendlyReason(reason) {
    let r = String(reason || '').replace(/\s+/g, ' ').trim();
    if (!r || /^\(?\s*\[(info|debug)\]/i.test(r) || /^scanning\b/i.test(r)) return '';
    r = r.replace(/(^|\s)(?:~|\/)[^\s'"()]*\/[^\s'"()]*/g, '$1').replace(/\s+([:,.])/g, '$1').replace(/\s+/g, ' ').trim();
    r = r.replace(/[\s:,]+$/, '');
    if (r.length > 120) r = r.slice(0, 117).trimEnd() + '\u2026';
    return r;
  }
  function friendlyName(item) {
    const rawId = String((item && (item.id || item.uniqueId || item.pluginId)) || '').trim();
    if (HX && HX.liveEngine && Array.isArray(HX.liveEngine.plugins) && rawId) {
      const hit = HX.liveEngine.plugins.find((p) => p && (p.uniqueId === rawId || p.pluginId === rawId || p.id === rawId));
      if (hit && hit.name) return String(hit.name).trim();
    }
    const raw = String((item && (item.name || item.id)) || 'Plug-in').trim();
    /* an Audio Unit id (type-subtype-maker, e.g. aufx-ampr-FuMo): its kind, its code and its maker */
    const au = /^(au[a-z]{2})-(.{4})-(.{4})$/i.exec(raw);
    if (au) {
      const kind = AU_KINDS[au[1].toLowerCase()] || 'Audio Unit';
      return kind + ' \u2018' + au[2].trim() + '\u2019 (' + au[3].trim() + ')';
    }
    if (/^[0-9a-fA-F]{32}$/.test(raw)) {
      try {
        /* JUCE VST3 class IDs begin with ABCDEF019182FAEB followed by 4-char vendor + 4-char subtype */
        if (/^ABCDEF019182FAEB/i.test(raw)) {
          let tail = '';
          for (let i = 16; i < 32; i += 2) {
            const code = parseInt(raw.slice(i, i + 2), 16);
            if (code >= 32 && code <= 126) tail += String.fromCharCode(code);
          }
          if (tail.length === 8) {
            const mfg = tail.slice(0, 4).trim(), sub = tail.slice(4, 8).trim();
            if (mfg === 'Matm' && sub === 'Limo') return 'LIMITER.vst3';
            return sub + ' (' + mfg + ')';
          }
        }
        let ascii = '';
        for (let i = 0; i < raw.length; i += 2) {
          const code = parseInt(raw.slice(i, i + 2), 16);
          if (code >= 32 && code <= 126) ascii += String.fromCharCode(code);
        }
        const cleaned = ascii.replace(/^VST.{4}/, '').replace(/[^A-Za-z0-9 ._\-+()]/g, '').trim();
        if (cleaned.length >= 3) return cleaned;
      } catch (e) {}
    }
    return raw;
  }
  function seenKey(item) {
    const kind = (item && (item.kind || item.status)) || 'failed';
    const id = (item && (item.id || item.name)) || '';
    return kind + ':' + id;
  }

  const seen = loadKeptOff();
  const showing = new Set();   /* kind:id whose dialog is open now */
  let running = null;          /* the check under way, if any */
  let safeDialogOpen = false;
  let missingWarnedKey = '';
  let missingWarnedSession = '';

  function safeLoadEpisodeKey(st) {
    if (!st) return '';
    const sess = String(st.session || '(session)');
    const stamp = st.load_crashed_at ? String(st.load_crashed_at) : '';
    const tier = st.safe_mode_tier != null ? String(st.safe_mode_tier) : (st.safe_mode_active ? '1' : '0');
    return (stamp ? (sess + '@' + stamp) : sess) + ':t' + tier;
  }

  function nodeText(el) {
    if (!el) return '';
    if (typeof el.textContent === 'string' && el.textContent) return el.textContent.trim();
    if (Array.isArray(el.kids)) return el.kids.map((k) => (k && k.text) || '').join('').trim();
    return '';
  }

  function findNoEngineBtns() {
    if (typeof document !== 'undefined') {
      if (typeof document.getElementById === 'function') {
        const el = document.getElementById('noEngineBtns');
        if (el) return el;
      }
      if (document.body && typeof document.body.querySelector === 'function') {
        const el = document.body.querySelector('#noEngineBtns');
        if (el) return el;
      }
      if (document.body && typeof document.body.all === 'function') {
        const el = document.body.all((k) => k && (k.id === 'noEngineBtns' || (k.attrs && k.attrs.id === 'noEngineBtns')))[0];
        if (el) return el;
      }
    }
    return (HX.$ && HX.$('#noEngineBtns')) || null;
  }

  function findSafeBtn(btns) {
    if (!btns) return null;
    const kids = Array.from(btns.children || btns.kids || []);
    return kids.find((k) => k && (
      k.id === 'btnOpenSafeNoEngine' ||
      (k.attrs && k.attrs.id === 'btnOpenSafeNoEngine') ||
      (k.classList && k.classList.contains('hx-open-safe-btn'))
    )) || null;
  }

  async function openSafeSession(opts) {
    if (!(HX.api && typeof HX.api.post === 'function')) return null;
    try {
      const payload = (opts && typeof opts === 'object') ? opts : {};
      const res = await HX.api.post('/api/daw/open-safe', payload);
      const count = res && Array.isArray(res.removed) ? res.removed.length : 0;
      let msg;
      if (res && res.mode === 'isolate' && count) {
        const who = res.crashed_plugin || res.removed[0] || 'crashing plug-in';
        msg = 'Opening safe copy without "' + who + '" — all other plug-ins stay on (original untouched)\u2026';
      } else {
        const modeVerb = (res && res.mode === 'strip') ? 'removed' : 'turned off';
        msg = count
          ? 'Opening safe copy with ' + count + ' plug-in' + (count === 1 ? '' : 's') + ' ' + modeVerb + ' (original untouched)\u2026'
          : 'Opening safe copy with plug-ins off (original untouched)\u2026';
      }
      HX.toast && HX.toast(msg, 5000);
      return res;
    } catch (e) {
      HX.toast && HX.toast('Could not open safe copy: ' + ((e && e.message) || 'error'), 6000);
      return null;
    }
  }

  async function retrySessionLoad() {
    if (!(HX.api && typeof HX.api.post === 'function')) return null;
    try {
      const res = await HX.api.post('/api/daw/restart', {});
      HX.toast && HX.toast('Trying to start the engine again\u2026', 3200);
      return res;
    } catch (e) {
      HX.toast && HX.toast('Could not restart engine: ' + ((e && e.message) || 'error'), 6000);
      return null;
    }
  }

  function syncNoEngineSafeButton(st) {
    const btns = findNoEngineBtns();
    if (!btns) return;
    const want = !!(st && st.safe_mode_available);
    const existing = findSafeBtn(btns);
    if (!want) {
      if (existing) {
        if (typeof existing.remove === 'function') existing.remove();
        else if (typeof btns.removeChild === 'function') btns.removeChild(existing);
        else if (Array.isArray(btns.kids)) {
          const idx = btns.kids.indexOf(existing);
          if (idx >= 0) btns.kids.splice(idx, 1);
        }
      }
      return;
    }
    const rawPlug = String((st && st.crashed_plugin) || '').trim();
    const plugName = rawPlug ? friendlyName({ id: rawPlug, name: rawPlug }) : '';
    const btnLabel = plugName ? ('Open without ' + plugName) : 'Open with plug-ins off';
    if (existing) {
      if (existing.textContent !== btnLabel) existing.textContent = btnLabel;
      return;
    }
    let safeBtn = null;
    if (typeof HX.h === 'function') {
      safeBtn = HX.h('button.btn.primary.hx-open-safe-btn#btnOpenSafeNoEngine', {
        type: 'button',
        onclick: () => openSafeSession(rawPlug ? { mode: 'isolate', plugin: rawPlug } : {}),
      }, btnLabel);
    } else if (typeof document !== 'undefined' && typeof document.createElement === 'function') {
      safeBtn = document.createElement('button');
      safeBtn.id = 'btnOpenSafeNoEngine';
      safeBtn.className = 'btn primary hx-open-safe-btn';
      safeBtn.type = 'button';
      safeBtn.textContent = btnLabel;
      safeBtn.addEventListener('click', () => openSafeSession(rawPlug ? { mode: 'isolate', plugin: rawPlug } : {}));
    }
    if (!safeBtn) return;
    const kids = Array.from(btns.children || btns.kids || []);
    const startBtn = kids.find((k) => nodeText(k) === 'Start the engine');
    if (startBtn && typeof btns.insertBefore === 'function') {
      btns.insertBefore(safeBtn, startBtn.nextSibling || null);
    } else if (startBtn && Array.isArray(btns.kids)) {
      const idx = btns.kids.indexOf(startBtn);
      safeBtn.parent = btns;
      btns.kids.splice(idx + 1, 0, safeBtn);
    } else if (typeof btns.append === 'function') {
      btns.append(safeBtn);
    }
  }

  async function handleSafeLoadPrompt(st) {
    if (!st) return null;
    if (!st.load_crashed) {
      if ('load_crashed' in st) saveSafeSeen('');
      return null;
    }
    if (!st.safe_mode_available) return null;
    const key = safeLoadEpisodeKey(st);
    if (!key || key === loadSafeSeen() || safeDialogOpen) return null;
    safeDialogOpen = true;
    saveSafeSeen(key);
    try {
      const sessName = basename(st.session || '');
      const rawPlug = String(st.crashed_plugin || '').trim();
      const plugName = rawPlug ? friendlyName({ id: rawPlug, name: rawPlug }) : '';
      const title = 'Plug-in crash prevented session load';
      const lead = plugName
        ? ('Plug-in "' + plugName + '" crashed while loading ' + (sessName || 'this session') + '.')
        : ('A plug-in may have crashed while loading ' + (sessName || 'this session') + '.');
      const primaryLabel = plugName ? ('Open without ' + plugName) : 'Open with plug-ins off';
      const actionDesc = plugName
        ? ('Your original session file is untouched. Open without "' + plugName + '" so every other plug-in stays on, or try loading again.')
        : ((st.safe_mode_active || (st.safe_mode_tier || 0) >= 1)
          ? 'Your original session file is untouched. Opening with plug-ins off again will remove crashing third-party plug-ins from the safe copy so the session can load.'
          : 'Your original session file is untouched. Open with plug-ins off so the session can load safely, or try loading again.');
      const body = [lead, actionDesc];
      const safeOpts = rawPlug ? { mode: 'isolate', plugin: rawPlug } : {};
      if (typeof HX.dialog === 'function') {
        const choice = await HX.dialog({
          title,
          body,
          cancel: 'cancel',
          buttons: [
            { label: 'Keep closed', value: 'cancel' },
            { label: 'Try again', value: 'retry' },
            { label: primaryLabel, value: 'safe', kind: 'primary', focus: true },
          ],
        });
        if (choice === 'safe') return await openSafeSession(safeOpts);
        if (choice === 'retry') return await retrySessionLoad();
        return choice;
      }
      if (typeof HX.showEngineNotice === 'function') {
        const extra = (typeof HX.h === 'function')
          ? [
              HX.h('button.btn.sm.primary', { type: 'button', onclick: () => openSafeSession(safeOpts) }, primaryLabel),
              HX.h('button.btn.sm', { type: 'button', onclick: () => retrySessionLoad() }, 'Try again'),
            ]
          : [];
        HX.showEngineNotice(body.join(' '), extra);
      }
      HX.toast && HX.toast(title + ': ' + body.join(' '), 8000, {
        action: { label: primaryLabel, onClick: () => openSafeSession(safeOpts) },
      });
      return 'toast';
    } finally {
      safeDialogOpen = false;
    }
  }

  function formatMissingMediaMessage(missing) {
    const list = Array.isArray(missing) ? missing.filter(Boolean) : [];
    const n = list.length;
    if (!n) return '';
    const sample = list.slice(0, 3).map(basename).join(', ');
    const more = n > 3 ? ' (+' + (n - 3) + ' more)' : '';
    return n === 1
      ? '1 audio file referenced by this session is missing (' + sample + '). Tracks using it may play silent.'
      : n + ' audio files referenced by this session are missing (' + sample + more + '). Tracks using them may play silent.';
  }

  function handleMissingMediaWarning(st) {
    const list = (st && Array.isArray(st.missing_media)) ? st.missing_media.filter(Boolean) : [];
    const sess = String((st && st.session) || '');
    if (!list.length) {
      if (st && ('missing_media' in st || (sess && missingWarnedSession && sess !== missingWarnedSession))) {
        missingWarnedKey = '';
        missingWarnedSession = '';
      }
      return null;
    }
    const key = sess + '|' + list.join(',');
    if (key === missingWarnedKey) return null;
    missingWarnedKey = key;
    missingWarnedSession = sess;
    const msg = formatMissingMediaMessage(list);
    if (typeof HX.toast === 'function') {
      HX.toast(msg, 8000);
    } else if (typeof HX.showEngineNotice === 'function') {
      HX.showEngineNotice(msg);
    }
    HX.log && HX.log('err', msg);
    return msg;
  }
  const PH = (HX.pluginHealth = {
    hungPlugin: false,
    seen,
    seenKey,
    friendlyName,
    friendlyReason,
    clearKeptOff(key) {
      if (key) { seen.delete(String(key)); } else { seen.clear(); }
      saveKeptOff(seen);
    },
    available() {
      if (HX.mcp && HX.mcp.connected) {
        return HX.mcp.has('plugin_scan_status') || HX.mcp.has('plugin_blocklist');
      }
      return !!HX.mockPluginHealthTools;
    },
    hasTool(name) {
      if (HX.mcp && HX.mcp.connected) return HX.mcp.has(name);
      return !!HX.mockPluginHealthTools;
    },
    call(name, args) {
      if (HX.mcp && HX.mcp.connected) return HX.mcp.call(name, args || {});
      if (HX.mockPluginHealthTools) return HX.mockPluginHealthTools.call(name, args || {});
      return Promise.reject(new Error('Tool unavailable: ' + name));
    },
    describeIssue(item) {
      item = item || {};
      const name = friendlyName(item);
      const st = item.kind || item.status || 'failed';
      let what = name + ' could not be loaded.';
      if (st === 'bypassed') what = name + ' was switched off to keep the audio running.';
      else if (st === 'blocklisted') {
        what = HANG_RE.test(item.reason || '')
          ? name + ' froze the audio, so it was switched off.'
          : name + ' was switched off after a crash.';
      } else what = name + ' failed during plug-in scanning.';
      /* the engine's own words ("Hung audio thread past watchdog limit", "Process call stalled", "Crashed engine during
         previous load") only repeat the sentence above in jargon; any other reason is shown */
      const said = (st === 'blocklisted' || st === 'bypassed') && /hung|watchdog|stall|time.?out|crash/i.test(item.reason || '');
      const why = said ? '' : friendlyReason(item.reason);
      const reason = why ? ' (' + why + ')' : '';
      return what + reason + ' Your session is safe.';
    },
    formatStoppedMessage() {
      return 'The engine stopped unexpectedly: press Start (top right) to open the session again. Changes you had not saved may be lost with it, and the undo history is dropped when the session is read again.';
    },
    formatMissingMediaMessage,
    openSafeSession,
    retrySessionLoad,
    syncNoEngineSafeButton,
    async tryAgain(item) {
      const id = item.id || item.name;
      const kind = item.kind || item.status;
      seen.delete(seenKey(item));
      saveKeptOff(seen);
      /* a refused or failed call says so: never 'Removed' or 'Rescanning' when the engine did not do it */
      const failed = (e) => { HX.toast && HX.toast('Could not try ' + (item.name || id) + ' again: ' + ((e && e.message) || 'the engine did not answer') + '.', 5000); return false; };
      if (kind === 'blocklisted' && PH.hasTool('plugin_blocklist')) {
        if (await PH.call('plugin_blocklist', { action: 'remove', id }).then(() => true, failed))
          HX.toast && HX.toast((item.name || id) + ' can load again the next time you open the session.', 3200);
      } else if (kind === 'failed' && PH.hasTool('plugin_rescan')) {
        const args = { force: true };
        let fmt = item.format ? String(item.format).toLowerCase() : '';
        if (RESCAN_FORMATS.indexOf(fmt) < 0) fmt = '';
        if (fmt) args.formats = [fmt];
        if (await PH.call('plugin_rescan', args).then(() => true, failed)) {
          HX.toast && HX.toast(fmt ? 'Rescanning ' + fmt.toUpperCase() + ' plug-ins for ' + (item.name || id) + '…' : 'Rescanning plug-ins…', 3200);
        }
      } else {
        HX.toast && HX.toast('Re-enable ' + (item.name || id) + ' in the device chain to try it again.', 3200);
      }
    },
    async notifyOne(item) {
      const key = seenKey(item);
      if (seen.has(key) || showing.has(key)) return null;   /* remembered, or its dialog is already open */
      showing.add(key);
      try { return await PH._notify(item, key); } finally { showing.delete(key); }
    },
    async _notify(item, key) {
      const kind = item.kind || item.status;
      const body = PH.describeIssue(item);
      const title = 'Plug-in turned off: ' + friendlyName(item);
      const buttons = [{ label: 'Keep it off', value: 'keep', focus: true }];
      if (kind === 'blocklisted' || kind === 'failed') {
        buttons.push({ label: 'Try again', value: 'retry' });
      }
      if (typeof HX.dialog === 'function') {
        const choice = await HX.dialog({ title, body, cancel: 'keep', buttons });
        if (choice === 'retry') {
          await PH.tryAgain(item);
        } else {
          seen.add(key);
          saveKeptOff(seen);
          if (kind === 'bypassed' && PH.hasTool('plugin_blocklist')) {
            PH.call('plugin_blocklist', { action: 'clear_bypassed', id: item.id || item.name }).catch(() => {});
          }
        }
        return choice;
      }
      seen.add(key);
      saveKeptOff(seen);
      HX.toast && HX.toast(body, 6000);
      return 'keep';
    },
    /* one check at a time: the view says 'live' more than once as it connects (the poll, then the meter stream), and
       two checks at once would each open a dialog for the same plug-in */
    check(opts) {
      if (opts && opts.hungPlugin) PH.hungPlugin = true;
      if (!running) running = PH._check().finally(() => { running = null; });
      return running;
    },
    async _check() {
      /* without a real engine the only data is the built-in demo list: never pop up a notice about a plug-in that does not exist */
      if (!(HX.mcp && HX.mcp.connected)) return [];
      if (!PH.available()) return [];
      const hung = PH.hungPlugin;
      const items = [];
      const byKey = new Map();
      const add = (x, kind) => {
        if (!x) return;
        const id = x.id || x.path || x.pluginId || x.uniqueId || x.name;
        if (!id) return;
        const name = x.name || (x.path ? basename(x.path) : id);
        if (kind === 'failed') {
          const st = x.status || 'error';
          if (st !== 'error' && st !== 'timeout' && st !== 'incompatible' && st !== 'blacklisted' && st !== 'failed') return;
        }
        const k = kind + ':' + id;
        if (!byKey.has(k)) byKey.set(k, Object.assign({}, x, { id, name, kind, status: kind, reason: x.reason || '' }));
      };
      if (PH.hasTool('plugin_scan_status')) {
        try {
          const st = await PH.call('plugin_scan_status', {});
          if (!(st && st.scanning)) {
            ((st && st.failed) || []).forEach((x) => add(x, 'failed'));
          }
          ((st && st.bypassed) || []).forEach((x) => add(x, 'bypassed'));
        } catch (e) {}
      }
      if (PH.hasTool('plugin_blocklist')) {
        try {
          const bl = await PH.call('plugin_blocklist', { action: 'list' });
          const entries = (bl && bl.entries) || [];
          entries.forEach((x) => {
            add(x, 'blocklisted');
            if (hung && x && x.id && HANG_RE.test(x.reason || '')) {
              seen.delete('blocklisted:' + x.id);
            }
          });
          if (hung) {
            PH.hungPlugin = false;
            if (PH._hungStamp) saveHungSeen(PH._hungStamp);
          }
        } catch (e) {}
      }
      const scanFailed = [];
      for (const item of byKey.values()) {
        const key = seenKey(item);
        if (seen.has(key) || showing.has(key)) continue;
        items.push(item);
        if ((item.kind || item.status) === 'failed') {
          scanFailed.push(item);
          seen.add(key);
        } else {
          await PH.notifyOne(item);
        }
      }
      if (scanFailed.length) {
        saveKeptOff(seen);
        const sample = scanFailed.slice(0, 3).map(friendlyName).join(', ');
        const more = scanFailed.length > 3 ? (' +' + (scanFailed.length - 3) + ' more') : '';
        const msg = scanFailed.length === 1
          ? ('1 plug-in skipped during scan (' + sample + '). Your session is safe.')
          : (scanFailed.length + ' plug-ins skipped during scan (' + sample + more + '). Your session is safe.');
        HX.toast && HX.toast(msg, 5000);
      }
      return items;
    },
  });

  HX.on && HX.on('live', () => { if (HX.mcp && HX.mcp.connected) PH.check(); });
  HX.on && HX.on('engine-app', (st) => {
    /* the app's flag stays up until the engine is started by hand: act on it once, when it first rises, and not
       again for the same hang after a reload of the page (hung_at is remembered once its notice was read) */
    const up = !!(st && st.hung_plugin);
    const stamp = up && st.hung_at ? String(st.hung_at) : '';
    if (up && !PH._hungUp && !(stamp && stamp === loadHungSeen())) {
      PH.hungPlugin = true;
      PH._hungStamp = stamp;
      if (HX.mcp && HX.mcp.connected) PH.check();
    }
    PH._hungUp = up;
    syncNoEngineSafeButton(st);
    handleSafeLoadPrompt(st);
    handleMissingMediaWarning(st);
  });
})();
