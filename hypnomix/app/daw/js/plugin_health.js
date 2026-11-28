/* Hypnomix · calm plug-in crash / scan-failure / watchdog-bypass notices.
   Reads tools/list at runtime and hides itself when plugin_scan_status and plugin_blocklist are missing.
   Shows a calm message once per plug-in: what happened, that the session is safe, and Keep it off / Try again. */
(function () {
  'use strict';
  const HX = window.HX;
  const STORAGE_KEY = 'hx_plugin_health_kept_off_v1';

  function loadKeptOff() {
    const s = new Set();
    try {
      if (typeof localStorage !== 'undefined') {
        const raw = localStorage.getItem(STORAGE_KEY);
        if (raw) JSON.parse(raw).forEach((k) => s.add(String(k)));
      }
    } catch (e) {}
    return s;
  }
  function saveKeptOff(s) {
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(Array.from(s)));
      }
    } catch (e) {}
  }
  function basename(p) {
    if (!p) return '';
    const parts = String(p).replace(/[\\/]+$/, '').split(/[\\/]/);
    return parts[parts.length - 1] || String(p);
  }

  const seen = loadKeptOff();
  const showing = new Set();   // plug-ins whose dialog is open now
  let running = null;          // the check under way, if any
  const PH = (HX.pluginHealth = {
    lastCrashed: '',
    seen,
    noteLoading(name) { if (name) PH.lastCrashed = String(name); },
    clearKeptOff(id) {
      if (id) { seen.delete(String(id)); } else { seen.clear(); }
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
      const name = item.name || item.id || 'A plug-in';
      const st = item.kind || item.status || 'failed';
      let what = name + ' could not be loaded.';
      if (st === 'bypassed') what = name + ' was bypassed by the watchdog to keep audio running.';
      else if (st === 'blocklisted') what = name + ' was blocklisted after a crash.';
      else what = name + ' failed during plug-in scanning.';
      const reason = item.reason ? ' (' + item.reason + ')' : '';
      return what + reason + ' Your session is safe.';
    },
    formatStoppedMessage(st) {
      const last = (st && st.lastPlugin) || PH.lastCrashed;
      if (last) return 'The engine stopped unexpectedly while loading ' + last + ': press Start (top right) to open the session again. Changes you had not saved may be lost with it, and the undo history is dropped when the session is read again.';
      return 'The engine stopped unexpectedly: press Start (top right) to open the session again. Changes you had not saved may be lost with it, and the undo history is dropped when the session is read again.';
    },
    async tryAgain(item) {
      const id = item.id || item.name;
      const kind = item.kind || item.status;
      seen.delete(String(id));
      saveKeptOff(seen);
      /* a refused or failed call says so: never 'Removed' or 'Rescanning' when the engine did not do it */
      const failed = (e) => { HX.toast && HX.toast('Could not try ' + (item.name || id) + ' again: ' + ((e && e.message) || 'the engine did not answer') + '.', 5000); return false; };
      if (kind === 'blocklisted' && PH.hasTool('plugin_blocklist')) {
        if (await PH.call('plugin_blocklist', { action: 'remove', id }).then(() => true, failed))
          HX.toast && HX.toast('Removed ' + (item.name || id) + ' from the blocklist.', 3200);
      } else if (kind === 'failed' && PH.hasTool('plugin_rescan')) {
        if (await PH.call('plugin_rescan', { force: true }).then(() => true, failed))
          HX.toast && HX.toast('Rescanning ' + (item.name || id) + '…', 3200);
      } else {
        HX.toast && HX.toast('Re-enable ' + (item.name || id) + ' in the device chain to try it again.', 3200);
      }
    },
    async notifyOne(item) {
      const key = String(item.id || item.name || '');
      if (seen.has(key) || showing.has(key)) return null;   // remembered, or its dialog is already open
      showing.add(key);
      try { return await PH._notify(item, key); } finally { showing.delete(key); }
    },
    async _notify(item, key) {
      const kind = item.kind || item.status;
      const body = PH.describeIssue(item);
      const title = 'Plug-in turned off: ' + (item.name || item.id || 'Plug-in');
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
    check() {
      if (!running) running = PH._check().finally(() => { running = null; });
      return running;
    },
    async _check() {
      if (!PH.available()) return [];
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
        const k = id + ':' + kind;
        if (!byKey.has(k)) byKey.set(k, Object.assign({}, x, { id, name, kind, status: kind, reason: x.reason || '' }));
      };
      if (PH.hasTool('plugin_scan_status')) {
        try {
          const st = await PH.call('plugin_scan_status', {});
          ((st && st.failed) || []).forEach((x) => add(x, 'failed'));
          ((st && st.bypassed) || []).forEach((x) => add(x, 'bypassed'));
        } catch (e) {}
      }
      if (PH.hasTool('plugin_blocklist')) {
        try {
          const bl = await PH.call('plugin_blocklist', { action: 'list' });
          const entries = (bl && bl.entries) || [];
          entries.forEach((x) => {
            if (x && x.id && x.reason && /crash/i.test(x.reason)) PH.lastCrashed = x.name || x.id;
            add(x, 'blocklisted');
          });
        } catch (e) {}
      }
      for (const item of byKey.values()) {
        if (!seen.has(String(item.id)) && !showing.has(String(item.id))) {
          items.push(item);
          await PH.notifyOne(item);
        }
      }
      return items;
    },
  });

  HX.on && HX.on('live', () => { if (HX.mcp && HX.mcp.connected) PH.check(); });
})();
