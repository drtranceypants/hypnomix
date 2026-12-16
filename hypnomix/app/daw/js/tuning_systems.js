/* HypnoMix Studio · Ableton Live 12 Tuning Systems & Scala (.scl) Microtonal Engine
   - 13 built-in tuning systems (12-TET, 432 Hz, 444 Hz, 5-Limit Just Intonation, Pythagorean,
     Quarter-Comma Meantone, 19-TET, 24-TET Quarter-Tone, 31-TET, Bohlen-Pierce, Pelog, Slendro, Maqam Rast)
   - Full Scala (.scl) file parser (cents and ratio intervals) + custom .scl import
   - Adjustable A4 reference pitch (415–466 Hz)
   - Persists to localStorage (hx_tuning_system, hx_tuning_a4, hx_tuning_custom_scl)
   - Injects clean Tuning System controls into #songKeyPop */
(function () {
  'use strict';

  const rootWin = typeof window !== 'undefined' ? window : globalThis;
  const HX = rootWin.HX || (rootWin.HX = {});

  const STORAGE_SYS = 'hx_tuning_system';
  const STORAGE_A4 = 'hx_tuning_a4';
  const STORAGE_CUSTOM = 'hx_tuning_custom_scl';

  const PRESETS = [
    { id: '12-tet',        name: '12-TET (Standard)',         a4: 440, cents: [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200] },
    { id: '12-tet-432',    name: '12-TET (A4 = 432 Hz)',      a4: 432, cents: [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200] },
    { id: '12-tet-444',    name: '12-TET (A4 = 444 Hz)',      a4: 444, cents: [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200] },
    { id: 'just-5',        name: 'Just Intonation (5-Limit)', a4: 440, ratios: ['16/15', '9/8', '6/5', '5/4', '4/3', '45/32', '3/2', '8/5', '5/3', '9/5', '15/8', '2/1'] },
    { id: 'pythagorean',   name: 'Pythagorean',               a4: 440, ratios: ['256/243', '9/8', '32/27', '81/64', '4/3', '729/512', '3/2', '128/81', '27/16', '16/9', '243/128', '2/1'] },
    { id: 'meantone-q',    name: 'Quarter-Comma Meantone',    a4: 440, cents: [76.05, 193.16, 310.26, 386.31, 503.42, 579.47, 696.58, 772.63, 889.74, 1006.84, 1082.89, 1200] },
    { id: '19-tet',        name: '19-TET Equal',              a4: 440, edo: 19 },
    { id: '24-tet',        name: '24-TET Quarter-Tone',       a4: 440, edo: 24 },
    { id: '31-tet',        name: '31-TET Meantone',           a4: 440, edo: 31 },
    { id: 'bohlen-pierce', name: 'Bohlen-Pierce (3:1)',       a4: 440, ratios: ['27/25', '25/21', '9/7', '7/5', '75/49', '5/3', '9/5', '49/25', '15/7', '7/3', '63/25', '25/9', '3/1'] },
    { id: 'pelog',         name: 'Pelog (Gamelan 7)',         a4: 440, cents: [120, 270, 540, 670, 785, 950, 1200] },
    { id: 'slendro',       name: 'Slendro (Gamelan 5)',       a4: 440, cents: [240, 480, 720, 960, 1200] },
    { id: 'rast',          name: 'Arabic Maqam Rast',         a4: 440, cents: [200, 350, 500, 700, 900, 1050, 1200] },
  ];

  function ratioToCents(str) {
    const s = String(str || '').trim();
    if (!s) return NaN;
    if (s.includes('.')) {
      const c = parseFloat(s);
      return Number.isFinite(c) ? c : NaN;
    }
    if (s.includes('/')) {
      const [num, den] = s.split('/').map(Number);
      if (Number.isFinite(num) && Number.isFinite(den) && num > 0 && den > 0) {
        return 1200 * Math.log2(num / den);
      }
      return NaN;
    }
    const n = Number(s);
    if (Number.isFinite(n) && n > 0) return 1200 * Math.log2(n);
    return NaN;
  }

  function resolveCentsArray(preset) {
    if (!preset) return [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200];
    if (Array.isArray(preset.cents) && preset.cents.length) return preset.cents.slice();
    if (Array.isArray(preset.ratios) && preset.ratios.length) {
      return preset.ratios.map(ratioToCents).filter((v) => Number.isFinite(v));
    }
    if (preset.edo && preset.edo >= 2) {
      const out = [];
      for (let i = 1; i <= preset.edo; i++) out.push((1200 * i) / preset.edo);
      return out;
    }
    return [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200];
  }

  function parseScl(text) {
    if (typeof text !== 'string') return null;
    const rawLines = text.replace(/^\uFEFF/, '').split(/\r\n|\r|\n/);
    const lines = [];
    let haveDesc = false;
    for (let i = 0; i < rawLines.length; i++) {
      const line = rawLines[i].trim();
      if (line.startsWith('!')) continue;
      /* Scala: the first line that is not a comment is the description, and it may be blank. Skipping a blank one
         read the note count from it and the first pitch as the count */
      if (!haveDesc) { haveDesc = true; lines.push(line); continue; }
      if (!line) continue;
      lines.push(line);
    }
    if (lines.length < 2) return null;
    const description = lines[0] || 'Custom Scala Tuning';
    const count = parseInt(lines[1], 10);
    if (!Number.isFinite(count) || count < 1 || count > 128) return null;
    const cents = [];
    for (let i = 2; i < lines.length && cents.length < count; i++) {
      const tok = lines[i].split(/\s+/)[0];
      const val = ratioToCents(tok);
      if (Number.isFinite(val) && val > 0) cents.push(val);
    }
    if (!cents.length) return null;
    return { description, count: cents.length, cents };
  }

  function readStorage(k) {
    try { return typeof localStorage !== 'undefined' ? localStorage.getItem(k) : null; } catch (_) { return null; }
  }
  function writeStorage(k, v) {
    try { if (typeof localStorage !== 'undefined') localStorage.setItem(k, String(v)); } catch (_) {}
  }

  let activeId = readStorage(STORAGE_SYS) || '12-tet';
  let refA4 = (() => {
    const n = parseFloat(readStorage(STORAGE_A4));
    return (Number.isFinite(n) && n >= 400 && n <= 480) ? n : 440;
  })();
  let customScl = (() => {
    try {
      const raw = readStorage(STORAGE_CUSTOM);
      if (!raw) return null;
      const obj = JSON.parse(raw);
      if (!obj || typeof obj !== 'object' || !Array.isArray(obj.cents)) return null;
      /* a stored scale edited by hand or cut short: only finite, positive steps (a NaN step makes every pitch NaN) */
      const cents = obj.cents.map(Number).filter((v) => Number.isFinite(v) && v > 0).slice(0, 128);
      if (!cents.length) return null;
      const name = typeof obj.name === 'string' && obj.name.trim() ? obj.name.trim() : '';
      const description = typeof obj.description === 'string' ? obj.description : '';
      return { name: name || description || 'Custom (.scl)', description, cents };
    } catch (_) { return null; }
  })();

  /* "custom" with no custom scale stored (cleared, or unreadable) is the standard tuning */
  if ((activeId === 'custom' && !customScl) || (activeId !== 'custom' && !PRESETS.some((p) => p.id === activeId))) {
    activeId = '12-tet';
  }

  function getActiveScale() {
    if (activeId === 'custom' && customScl && customScl.cents.length) {
      return { id: 'custom', name: customScl.name || customScl.description || 'Custom (.scl)', cents: customScl.cents, a4: refA4 };
    }
    const preset = PRESETS.find((p) => p.id === activeId) || PRESETS[0];
    return { id: preset.id, name: preset.name, cents: resolveCentsArray(preset), a4: refA4 };
  }

  function midiToHz(midiNote, refNote) {
    const note = Number(midiNote);
    if (!Number.isFinite(note)) return 440;
    const sc = getActiveScale();
    const steps = sc.cents;
    const n = steps.length;
    if (!n) return 440;
    const period = steps[n - 1] > 0 ? steps[n - 1] : 1200;
    const rootMidi = Number.isFinite(Number(refNote)) ? Number(refNote) : 60; /* C4 reference */
    const diff = note - rootMidi;
    const oct = Math.floor(diff / n);
    const deg = ((diff % n) + n) % n;
    const degCents = deg === 0 ? 0 : steps[deg - 1];
    const totalCentsFromC4 = oct * period + degCents;
    /* C4 relative to A4 (MIDI 69) in 12-TET anchor */
    const c4Hz = refA4 * Math.pow(2, -9 / 12);
    return c4Hz * Math.pow(2, totalCentsFromC4 / 1200);
  }

  function noteCentsOffset(midiNote) {
    if (!Number.isFinite(Number(midiNote))) return 0;   /* no note: no offset, never NaN */
    const hz = midiToHz(midiNote);
    const stdHz = 440 * Math.pow(2, (Number(midiNote) - 69) / 12);
    const c = 1200 * Math.log2(hz / stdHz);
    return Number.isFinite(c) ? Math.round(c * 10) / 10 : 0;
  }

  function setSystem(id) {
    if (id === 'custom' && customScl) {
      activeId = 'custom';
    } else {
      const p = PRESETS.find((x) => x.id === id);
      if (!p) return false;
      activeId = p.id;
      if (p.a4 && (p.id === '12-tet-432' || p.id === '12-tet-444' || p.id === '12-tet')) {
        refA4 = p.a4;
        writeStorage(STORAGE_A4, refA4);
      }
    }
    writeStorage(STORAGE_SYS, activeId);
    if (HX.S && HX.S.session) HX.S.session.tuning = { id: activeId, a4: refA4 };
    syncUi();
    if (HX.emit) HX.emit('tuning', { id: activeId, a4: refA4 });
    return true;
  }

  function setReferenceA4(hz) {
    /* an emptied field is no pitch (Number('') is 0, which clamped to 400 Hz): the reference stays */
    if (hz === null || hz === undefined || (typeof hz === 'string' && !hz.trim())) { syncUi(); return refA4; }
    const n = Math.max(400, Math.min(480, Math.round(Number(hz) * 10) / 10));
    if (!Number.isFinite(n)) return refA4;
    refA4 = n;
    writeStorage(STORAGE_A4, refA4);
    if (HX.S && HX.S.session) HX.S.session.tuning = { id: activeId, a4: refA4 };
    syncUi();
    if (HX.emit) HX.emit('tuning', { id: activeId, a4: refA4 });
    return refA4;
  }

  function loadScl(text, name) {
    const parsed = parseScl(text);
    if (!parsed) return null;
    customScl = {
      name: String(name || parsed.description || 'Custom (.scl)').trim(),
      description: parsed.description,
      cents: parsed.cents,
    };
    writeStorage(STORAGE_CUSTOM, JSON.stringify(customScl));
    setSystem('custom');
    return customScl;
  }

  function syncUi() {
    if (typeof document === 'undefined' || !document.querySelector) return;
    const sel = document.querySelector('#songTuningSel');
    if (sel) {
      if (customScl && !sel.querySelector('option[value="custom"]')) {
        const opt = document.createElement('option');
        opt.value = 'custom';
        opt.textContent = customScl.name + ' (.scl)';
        sel.appendChild(opt);
      } else if (customScl) {
        const opt = sel.querySelector('option[value="custom"]');
        if (opt) opt.textContent = customScl.name + ' (.scl)';
      }
      if (sel.value !== activeId) sel.value = activeId;
    }
    const a4Inp = document.querySelector('#songTuningA4');
    if (a4Inp && document.activeElement !== a4Inp) a4Inp.value = String(refA4);
    const info = document.querySelector('#songTuningInfo');
    if (info) {
      const sc = getActiveScale();
      info.textContent = sc.cents.length + ' notes/oct · A4 ' + refA4 + ' Hz';
    }
  }

  function mountInSongKeyPop() {
    if (typeof document === 'undefined' || !document.querySelector || !document.createElement) return;
    const pop = document.querySelector('#songKeyPop');
    if (!pop || pop.querySelector('#songTuningWrap')) return;
    const wrap = document.createElement('div');
    wrap.id = 'songTuningWrap';
    wrap.className = 'sk-tuning-wrap';

    const hdr = document.createElement('div');
    hdr.className = 'top-pop-h';
    hdr.textContent = 'Tuning System';
    wrap.appendChild(hdr);

    const sel = document.createElement('select');
    sel.id = 'songTuningSel';
    sel.className = 'sk-tuning-sel';
    sel.setAttribute('aria-label', 'Tuning system');
    PRESETS.forEach((p) => {
      const o = document.createElement('option');
      o.value = p.id;
      o.textContent = p.name;
      sel.appendChild(o);
    });
    if (customScl) {
      const o = document.createElement('option');
      o.value = 'custom';
      o.textContent = customScl.name + ' (.scl)';
      sel.appendChild(o);
    }
    sel.value = activeId;
    sel.addEventListener('change', (ev) => {
      setSystem(ev.target.value);
      if (HX.toast) HX.toast('Tuning: ' + getActiveScale().name);
    });
    wrap.appendChild(sel);

    const row = document.createElement('div');
    row.className = 'sk-tuning-row';
    const a4Lbl = document.createElement('label');
    a4Lbl.className = 'sk-tuning-a4-lbl';
    a4Lbl.textContent = 'A4 Hz';
    const a4Inp = document.createElement('input');
    a4Inp.id = 'songTuningA4';
    a4Inp.type = 'number';
    a4Inp.min = '400';
    a4Inp.max = '480';
    a4Inp.step = '0.5';
    a4Inp.value = String(refA4);
    a4Inp.className = 'sk-tuning-a4 num';
    a4Inp.setAttribute('aria-label', 'Reference pitch A4 in Hz');
    a4Inp.addEventListener('change', (ev) => {
      const hz = setReferenceA4(ev.target.value);
      if (HX.toast) HX.toast('Reference pitch: A4 = ' + hz + ' Hz');
    });
    const impBtn = document.createElement('button');
    impBtn.type = 'button';
    impBtn.className = 'btn sm';
    impBtn.textContent = 'Import .scl…';
    impBtn.title = 'Import a Scala (.scl) microtonal tuning file';
    impBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const fileInp = document.createElement('input');
      fileInp.type = 'file';
      fileInp.accept = '.scl,text/plain';
      fileInp.addEventListener('change', () => {
        const f = fileInp.files && fileInp.files[0];
        if (!f || typeof FileReader === 'undefined') return;
        const fr = new FileReader();
        fr.onload = () => {
          const loaded = loadScl(String(fr.result || ''), String(f.name || '').replace(/\.scl$/i, ''));
          if (loaded) {
            if (HX.toast) HX.toast('Loaded tuning: ' + loaded.name + ' (' + loaded.cents.length + ' notes)');
          } else if (HX.toast) {
            HX.toast('Could not parse .scl file');
          }
        };
        fr.onerror = () => { if (HX.toast) HX.toast('Could not read that .scl file'); };
        fr.readAsText(f);
      });
      fileInp.click();
    });
    row.appendChild(a4Lbl);
    row.appendChild(a4Inp);
    row.appendChild(impBtn);
    wrap.appendChild(row);

    const info = document.createElement('div');
    info.id = 'songTuningInfo';
    info.className = 'sk-tuning-info num';
    wrap.appendChild(info);

    pop.appendChild(wrap);
    syncUi();
  }

  HX.tuning = {
    PRESETS,
    parseScl,
    loadScl,
    getActiveScale,
    getSystem: () => activeId,
    setSystem,
    getReferenceA4: () => refA4,
    setReferenceA4,
    midiToHz,
    noteCentsOffset,
    mountInSongKeyPop,
  };

  if (typeof document !== 'undefined' && document) {
    if (document.readyState === 'loading' && typeof document.addEventListener === 'function') {
      document.addEventListener('DOMContentLoaded', mountInSongKeyPop);
    } else {
      mountInSongKeyPop();
    }
  }
})();
