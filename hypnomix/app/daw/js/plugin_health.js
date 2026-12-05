/* Hypnomix · calm plug-in crash / hang / scan-failure / watchdog-bypass notices.
   Reads tools/list at runtime and hides itself when plugin_scan_status and plugin_blocklist are missing.
   Shows a calm message once per plug-in: what happened, that the session is safe, and Keep it off / Try again. */
(function () {
  'use strict';
  const HX = window.HX;
  const STORAGE_KEY = 'hx_plugin_health_kept_off_v1';
  const HANG_RE = /hung|watchdog/i;
  const HUNG_KEY = 'hx_plugin_health_hung_seen_v1';   /* the app's hung_at last acted on: a reload does not ask again */
  const RESCAN_FORMATS = ['vst3', 'au', 'vst', 'lv2'];  /* the formats plugin_rescan takes (others: rescan them all) */

  function loadKeptOff() {
    const s = new Set();
    try {
      if (typeof localStorage !== 'undefined') {
        const raw = localStorage.getItem(STORAGE_KEY);
        if (raw) JSON.parse(raw).forEach((k) => s.add(String(k)));
      }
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
      const name = friendlyName(item);
      const st = item.kind || item.status || 'failed';
      let what = name + ' could not be loaded.';
      if (st === 'bypassed') what = name + ' was bypassed by the watchdog to keep audio running.';
      else if (st === 'blocklisted') {
        what = HANG_RE.test(item.reason || '')
          ? name + ' hung the audio thread and was blocklisted.'
          : name + ' was blocklisted after a crash.';
      } else what = name + ' failed during plug-in scanning.';
      const why = friendlyReason(item.reason);
      const reason = why ? ' (' + why + ')' : '';
      return what + reason + ' Your session is safe.';
    },
    formatStoppedMessage() {
      return 'The engine stopped unexpectedly: press Start (top right) to open the session again. Changes you had not saved may be lost with it, and the undo history is dropped when the session is read again.';
    },
    async tryAgain(item) {
      const id = item.id || item.name;
      const kind = item.kind || item.status;
      seen.delete(seenKey(item));
      saveKeptOff(seen);
      /* a refused or failed call says so: never 'Removed' or 'Rescanning' when the engine did not do it */
      const failed = (e) => { HX.toast && HX.toast('Could not try ' + (item.name || id) + ' again: ' + ((e && e.message) || 'the engine did not answer') + '.', 5000); return false; };
      if (kind === 'blocklisted' && PH.hasTool('plugin_blocklist')) {
        if (await PH.call('plugin_blocklist', { action: 'remove', id }).then(() => true, failed))
          HX.toast && HX.toast('Removed ' + (item.name || id) + ' from the blocklist.', 3200);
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
      for (const item of byKey.values()) {
        const key = seenKey(item);
        if (!seen.has(key) && !showing.has(key)) {
          items.push(item);
          await PH.notifyOne(item);
        }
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
  });
})();
