/* Hypnomix · calm plug-in crash / scan-failure / watchdog-bypass notices.
   Reads tools/list at runtime and hides itself when plugin_scan_status and plugin_blocklist are missing.
   Shows a calm message once per plug-in: what happened, that the session is safe, and Keep it off / Try again. */
(function () {
  'use strict';
  const HX = window.HX;

  const seen = new Set();
  const PH = (HX.pluginHealth = {
    lastLoading: '',
    seen,
    noteLoading(name) { if (name) PH.lastLoading = String(name); },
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
      const name = item.name || item.pluginId || 'A plug-in';
      const st = item.status || 'failed';
      let what = name + ' could not be loaded.';
      if (st === 'bypassed') what = name + ' was bypassed by the watchdog to keep audio running.';
      else if (st === 'blocklisted') what = name + ' was blocklisted after a crash.';
      else if (st === 'failed') what = name + ' failed during plug-in scanning.';
      const reason = item.reason ? ' (' + item.reason + ')' : '';
      return what + reason + ' Your session is safe.';
    },
    formatStoppedMessage(st) {
      const last = (st && st.lastPlugin) || PH.lastLoading;
      if (last) return 'The engine stopped unexpectedly while loading ' + last + ': press Start (top right) to open the session again. Changes you had not saved may be lost with it, and the undo history is dropped when the session is read again.';
      return 'The engine stopped unexpectedly: press Start (top right) to open the session again. Changes you had not saved may be lost with it, and the undo history is dropped when the session is read again.';
    },
    async tryAgain(item) {
      const id = item.pluginId || item.uniqueId || item.name;
      if (PH.hasTool('plugin_blocklist')) {
        await PH.call('plugin_blocklist', { action: 'remove', pluginId: id }).catch(() => {});
      }
      if (PH.hasTool('plugin_rescan')) {
        await PH.call('plugin_rescan', {}).catch(() => {});
      }
      HX.toast && HX.toast('Retrying ' + (item.name || id) + '…', 3200);
    },
    async notifyOne(item) {
      const key = (item.pluginId || item.name || '') + ':' + (item.status || 'failed');
      if (seen.has(key)) return null;
      seen.add(key);
      const body = PH.describeIssue(item);
      const title = 'Plug-in turned off: ' + (item.name || item.pluginId || 'Plug-in');
      if (typeof HX.dialog === 'function') {
        const choice = await HX.dialog({
          title,
          body,
          cancel: 'keep',
          buttons: [
            { label: 'Keep it off', value: 'keep', focus: true },
            { label: 'Try again', value: 'retry' },
          ],
        });
        if (choice === 'retry') await PH.tryAgain(item);
        return choice;
      }
      HX.toast && HX.toast(body, 6000);
      return 'keep';
    },
    async check() {
      if (!PH.available()) return [];
      const items = [];
      const byKey = new Map();
      const add = (x, fallbackStatus) => {
        if (!x) return;
        const id = x.pluginId || x.uniqueId || x.name;
        if (!id) return;
        const status = x.status || fallbackStatus;
        if (status !== 'failed' && status !== 'bypassed' && status !== 'blocklisted') return;
        const k = id + ':' + status;
        if (!byKey.has(k)) byKey.set(k, Object.assign({ pluginId: id, name: x.name || id, status, reason: x.reason || '' }, x));
      };
      if (PH.hasTool('plugin_scan_status')) {
        try {
          const st = await PH.call('plugin_scan_status', {});
          if (st && (st.lastLoading || st.current)) PH.noteLoading(st.lastLoading || st.current);
          ((st && st.failed) || []).forEach((x) => add(x, 'failed'));
          ((st && st.bypassed) || []).forEach((x) => add(x, 'bypassed'));
        } catch (e) {}
      }
      if (PH.hasTool('plugin_blocklist')) {
        try {
          const bl = await PH.call('plugin_blocklist', {});
          ((bl && (bl.entries || bl.plugins)) || []).forEach((x) => add(x, 'blocklisted'));
        } catch (e) {}
      }
      for (const item of byKey.values()) {
        const key = item.pluginId + ':' + item.status;
        if (!seen.has(key)) {
          items.push(item);
          await PH.notifyOne(item);
        }
      }
      return items;
    },
  });

  HX.on && HX.on('live', () => { if (HX.mcp && HX.mcp.connected) PH.check(); });
})();
