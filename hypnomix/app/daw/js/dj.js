/* HypnoDAW — DJ Mode (The Entrancer live performance rack)
 * Full-screen performance surface: 3-Band DJ Isolator EQ + Sub Protect,
 * 11 Entrancer Performance Knobs/Faders, 3 Master Faders (Warmth, Dry/Wet, Trance),
 * 8 Momentary/Latching Release FX pads, narrow Arrange/Session peek strip, and Web MIDI Learn on every control.
 */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};

  function formatDjError(err) {
    const raw = (err && typeof err === 'object' && err.message != null) ? String(err.message) : String(err || '');
    const first = raw.split(/\r?\n/)[0].trim();
    if (!first || /^(undefined|null|nan|error)$/i.test(first) || /traceback|file\s+"|internal server error|http\s+5\d\d/i.test(raw)) {
      return 'the audio engine could not complete that request right now. Try again in a moment.';
    }
    if (/failed to fetch|networkerror|load failed|econnrefused/i.test(raw)) {
      return 'could not reach the audio engine. Make sure Studio is connected.';
    }
    return first.replace(/\bundefined\b|\bNaN\b/g, 'unknown');
  }

  /* Genre Modes menu: "Genres ▾" folder menu (Dubstep first, then every genre by group). */
  function genreList() {
    const d = HX.GENRE_DATA;
    return Array.isArray(d) ? d : ((d && Array.isArray(d.genres)) ? d.genres : []);
  }
  function genreById(id) { return genreList().find(g => g && g.id === id) || null; }
  HX.djGenreList = genreList;
  HX.djGenreById = genreById;
  HX.djGenresMenu = function (setRackMode, rackMode, genreId) {
    const h = HX.h;
    const active = rackMode === 'genre' ? genreById(genreId) : null;
    const label = active ? active.name : (rackMode === 'dubstep' ? 'Dubstep' : 'Genres');
    const menu = h('div.dj-genres-menu', { role: 'menu', 'aria-label': 'Genres', hidden: true });
    const wrap = h('div.dj-genres-wrap', null);
    const btn = h('button#djModeBtnGenres', {
      type: 'button',
      class: (rackMode === 'genre' || rackMode === 'dubstep') ? 'active' : '',
      'aria-haspopup': 'menu',
      'aria-expanded': 'false',
      'aria-pressed': String(rackMode === 'genre' || rackMode === 'dubstep'),
      title: 'Genre Modes: Dubstep Mode and genre FX racks',
    }, label + ' ▾');
    const items = () => Array.from(menu.querySelectorAll('[role="menuitem"]'));
    const onDoc = (e) => { if (!wrap.contains(e.target)) close(false); };
    function close(refocus) {
      menu.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
      document.removeEventListener('pointerdown', onDoc, true);
      if (refocus) btn.focus();
    }
    function open(focusIdx) {
      menu.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      document.addEventListener('pointerdown', onDoc, true);
      const it = items();
      if (it.length && focusIdx != null) (it[focusIdx < 0 ? it.length - 1 : focusIdx]).focus();
    }
    function pick(fn) { close(false); fn(); }
    const mkItem = (txt, on, isActive, title) => h('button.dj-genres-item', {
      type: 'button', role: 'menuitem', tabindex: '-1', title: title || null,
      class: isActive ? 'dj-genres-item active' : 'dj-genres-item', onclick: () => pick(on),
    }, txt);
    menu.appendChild(mkItem('⚡ Dubstep Mode', () => setRackMode('dubstep'), rackMode === 'dubstep', 'Open Dubstep Mode (HypnoMix Dubstep FX rack)'));
    const groups = [];
    genreList().forEach(g => {
      const gn = g.group || 'Genres';
      let grp = groups.find(x => x.name === gn);
      if (!grp) groups.push(grp = { name: gn, list: [] });
      grp.list.push(g);
    });
    groups.forEach(grp => {
      menu.appendChild(h('div.dj-genres-head', { role: 'presentation' }, grp.name));
      grp.list.forEach(g => menu.appendChild(mkItem(g.name, () => setRackMode('genre', g.id), rackMode === 'genre' && genreId === g.id, g.blurb || null)));
    });
    btn.addEventListener('click', () => { if (menu.hidden) open(null); else close(false); });
    btn.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(0); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); open(-1); }
      else if (e.key === 'Escape') close(false);
    });
    menu.addEventListener('keydown', (e) => {
      const it = items();
      const i = it.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); close(true); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); it[(i + 1) % it.length].focus(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); it[(i - 1 + it.length) % it.length].focus(); }
      else if (e.key === 'Home') { e.preventDefault(); it[0].focus(); }
      else if (e.key === 'End') { e.preventDefault(); it[it.length - 1].focus(); }
      else if (e.key === 'Tab') close(false);
    });
    wrap.appendChild(btn); wrap.appendChild(menu);
    return wrap;
  };

  const PRESET_GROUPS = HX.DJ_PRESET_GROUPS = [
    {
      genre: 'Neutral / Bypass',
      items: [
        { id: 'clean_flat',     label: 'Clean Flat (Off)',     cfg: { filter_pos: 0.0,   filter_mix: 0.85, filter_mode: 'lp_hp', filter_res: 0.0,  filter_drift: 0.0,  drift_bars: 16, washout: 0.0,  reverb_mix: 0.0,  reverb_size: 0.70, reverb_mode: 'hall',    delay_mix: 0.0,  delay_fb: 0.45, delay_mode: 'pingpong', delay_div: '3/16', delayDrumsOnly: false, phaser_mix: 0.0,  phaser_stages: 4, width_mod: 0.0,  pump_depth: 0.0,  pump_mix: 1.0, pump_rate: '1/4', pump_drums_dry: false, pump_auto_beat: false, saturation: 0.0,  sat_mode: 'tape', distortion: 0.0,  dist_mode: 'soft', gate_depth: 0.0, gate_rate: '1/16', gate_pattern: 'trance', warmth: 0.0,  mix: 1.0, trance: 0.0 } },
      ],
    },
    {
      genre: '✦ AI Genre Kits (FX + Auto)',
      items: [
        {
          id: 'genre_dubstep',
          label: '⚡ Dubstep / Bass Flip (FX + Auto)',
          cfg: { filter_pos: -0.22, filter_mix: 1.00, filter_mode: 'vowel', filter_res: 0.68, filter_drift: 0.78, drift_bars: 0.125, washout: 0.0, reverb_mix: 0.14, reverb_size: 0.48, reverb_mode: 'plate', delay_mix: 0.20, delay_fb: 0.44, delay_mode: 'dub', delay_div: '3/16', phaser_mix: 0.22, phaser_stages: 8, width_mod: 0.42, pump_depth: 0.56, pump_rate: '1/2', saturation: 0.48, sat_mode: 'tube', distortion: 0.42, dist_mode: 'fold', gate_depth: 0.0, gate_rate: '1/16', gate_pattern: 'chop', warmth: 0.30, mix: 1.0, trance: 0.85 },
          auto: { preset: 'genre_dubstep_auto', bars: 8, styles: { filter_drift: 'rhythmic', filter_pos: 'rhythmic', distortion: 'rhythmic' }, speeds: { filter_drift: 1.5, phaser_mix: 1.25 }, rhythmicLastUpbeat: 0.94, rhythmicRest: 0.18, rhythmicReturn: '1&3' },
        },
        {
          id: 'genre_house',
          label: 'House / Deep Club (FX + Auto)',
          cfg: { filter_pos: -0.08, filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.28, filter_drift: 0.18, drift_bars: 16, washout: 0.04, reverb_mix: 0.22, reverb_size: 0.58, reverb_mode: 'plate', delay_mix: 0.20, delay_fb: 0.40, delay_mode: 'pingpong', delay_div: '3/16', phaser_mix: 0.14, phaser_stages: 4, width_mod: 0.26, pump_depth: 0.58, pump_rate: '1/4', saturation: 0.34, sat_mode: 'tape', distortion: 0.06, dist_mode: 'soft', gate_depth: 0.0, warmth: 0.32, mix: 1.0, trance: 0.56 },
          auto: { preset: 'genre_house_auto', bars: 16, styles: {}, speeds: { filter_pos: 1.0, pump_depth: 0.75 } },
        },
        {
          id: 'genre_trance',
          label: 'Trance / Euphoric Gate (FX + Auto)',
          cfg: { filter_pos: 0.05, filter_mix: 0.82, filter_mode: 'lp_hp', filter_res: 0.36, filter_drift: 0.28, drift_bars: 16, washout: 0.14, reverb_mix: 0.44, reverb_size: 0.88, reverb_mode: 'shimmer', delay_mix: 0.34, delay_fb: 0.56, delay_mode: 'pingpong', delay_div: '3/16', phaser_mix: 0.22, phaser_stages: 4, width_mod: 0.55, pump_depth: 0.46, pump_rate: '1/4', saturation: 0.20, sat_mode: 'warm', distortion: 0.04, dist_mode: 'soft', gate_depth: 0.48, gate_rate: '1/16', gate_pattern: 'trance', warmth: 0.18, mix: 1.0, trance: 0.82 },
          auto: { preset: 'genre_trance_auto', bars: 16, styles: {}, speeds: { washout: 0.75, gate_depth: 1.25 } },
        },
        {
          id: 'genre_dnb',
          label: 'Drum & Bass / Liquid-Neuro (FX + Auto)',
          cfg: { filter_pos: 0.06, filter_mix: 0.85, filter_mode: 'lp_hp', filter_res: 0.48, filter_drift: 0.32, drift_bars: 8, washout: 0.06, reverb_mix: 0.26, reverb_size: 0.68, reverb_mode: 'shimmer', delay_mix: 0.18, delay_fb: 0.40, delay_mode: 'stereo', delay_div: '1/8', phaser_mix: 0.34, phaser_stages: 8, width_mod: 0.45, pump_depth: 0.36, pump_rate: '1/8', saturation: 0.44, sat_mode: 'tube', distortion: 0.24, dist_mode: 'hard', gate_depth: 0.0, warmth: 0.28, mix: 1.0, trance: 0.62 },
          auto: { preset: 'genre_dnb_auto', bars: 8, styles: { phaser_mix: 'rhythmic', filter_res: 'rhythmic' }, speeds: { filter_pos: 1.35, phaser_mix: 1.5 }, rhythmicLastUpbeat: 0.88, rhythmicRest: 0.25, rhythmicReturn: '1&3' },
        },
        {
          id: 'genre_trap',
          label: 'Trap / 808 Dark (FX + Auto)',
          cfg: { filter_pos: -0.26, filter_mix: 0.82, filter_mode: 'lp_hp', filter_res: 0.30, filter_drift: 0.22, drift_bars: 16, washout: 0.18, reverb_mix: 0.42, reverb_size: 0.84, reverb_mode: 'hall', delay_mix: 0.30, delay_fb: 0.52, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.16, phaser_stages: 4, width_mod: 0.38, pump_depth: 0.24, pump_rate: '1/2', saturation: 0.42, sat_mode: 'tube', distortion: 0.22, dist_mode: 'soft', gate_depth: 0.22, gate_rate: '1/16', gate_pattern: 'chop', warmth: 0.30, mix: 1.0, trance: 0.66 },
          auto: { preset: 'genre_trap_auto', bars: 16, styles: { gate_depth: 'rhythmic', delay_mix: 'rhythmic' }, speeds: { filter_pos: 0.85, reverb_mix: 0.75 }, rhythmicLastUpbeat: 0.85, rhythmicRest: 0.32, rhythmicReturn: '1' },
        },
        {
          id: 'genre_synthwave',
          label: 'Synthwave / 80s Outrun (FX + Auto)',
          cfg: { filter_pos: -0.06, filter_mix: 0.78, filter_mode: 'lp_hp', filter_res: 0.26, filter_drift: 0.26, drift_bars: 16, washout: 0.10, reverb_mix: 0.40, reverb_size: 0.78, reverb_mode: 'plate', delay_mix: 0.28, delay_fb: 0.48, delay_mode: 'tape', delay_div: '1/4', phaser_mix: 0.32, phaser_stages: 4, width_mod: 0.56, pump_depth: 0.42, pump_rate: '1/4', saturation: 0.44, sat_mode: 'tape', distortion: 0.08, dist_mode: 'soft', gate_depth: 0.0, warmth: 0.42, mix: 1.0, trance: 0.68 },
          auto: { preset: 'genre_synthwave_auto', bars: 16, styles: {}, speeds: { phaser_mix: 0.85, filter_pos: 0.9 } },
        },
        {
          id: 'genre_lofi',
          label: 'Lo-Fi / Dusty Chillhop (FX + Auto)',
          cfg: { filter_pos: -0.28, filter_mix: 0.76, filter_mode: 'lp_hp', filter_res: 0.16, filter_drift: 0.24, drift_bars: 16, washout: 0.06, reverb_mix: 0.26, reverb_size: 0.52, reverb_mode: 'plate', delay_mix: 0.22, delay_fb: 0.38, delay_mode: 'tape', delay_div: '1/4', phaser_mix: 0.14, phaser_stages: 2, width_mod: 0.28, pump_depth: 0.22, pump_rate: '1/4', saturation: 0.56, sat_mode: 'tape', distortion: 0.14, dist_mode: 'tape_crunch', gate_depth: 0.0, warmth: 0.58, mix: 1.0, trance: 0.40 },
          auto: { preset: 'genre_lofi_auto', bars: 24, styles: {}, speeds: { filter_pos: 0.65, saturation: 0.7 } },
        },
        {
          id: 'genre_ambient',
          label: 'Ambient / Shoegaze Halo (FX + Auto)',
          cfg: { filter_pos: 0.04, filter_mix: 0.72, filter_mode: 'lp_hp', filter_res: 0.18, filter_drift: 0.42, drift_bars: 32, washout: 0.42, reverb_mix: 0.68, reverb_size: 0.96, reverb_mode: 'shimmer', delay_mix: 0.44, delay_fb: 0.68, delay_mode: 'shimmer', delay_div: '1/2', phaser_mix: 0.26, phaser_stages: 4, width_mod: 0.72, pump_depth: 0.0, pump_rate: '1/2', saturation: 0.18, sat_mode: 'warm', distortion: 0.0, dist_mode: 'soft', gate_depth: 0.0, warmth: 0.26, mix: 1.0, trance: 0.90 },
          auto: { preset: 'genre_ambient_auto', bars: 32, styles: {}, speeds: { reverb_mix: 0.6, washout: 0.5 } },
        },
      ],
    },
    {
      genre: 'Trance & Hypnotic',
      items: [
        { id: 'trance_drift',    label: 'Trance Drift',         cfg: { filter_pos: 0.0,   filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.25, filter_drift: 0.20, drift_bars: 16, washout: 0.0,  reverb_mix: 0.25, reverb_size: 0.70, reverb_mode: 'hall',    delay_mix: 0.20, delay_fb: 0.45, delay_mode: 'pingpong', delay_div: '3/16', phaser_mix: 0.18, phaser_stages: 4, width_mod: 0.25, pump_depth: 0.20, pump_rate: '1/4', saturation: 0.15, sat_mode: 'tape', distortion: 0.0,  dist_mode: 'soft', warmth: 0.10, mix: 1.0, trance: 0.60 } },
        { id: 'acid_tunnel',     label: 'Acid Tunnel',          cfg: { filter_pos: -0.25, filter_mix: 0.90, filter_mode: 'lp_hp', filter_res: 0.68, filter_drift: 0.55, drift_bars: 8,  washout: 0.10, reverb_mix: 0.22, reverb_size: 0.65, reverb_mode: 'plate',   delay_mix: 0.30, delay_fb: 0.58, delay_mode: 'pingpong', delay_div: '1/8',  phaser_mix: 0.35, phaser_stages: 8, width_mod: 0.28, pump_depth: 0.45, pump_rate: '1/4', saturation: 0.38, sat_mode: 'tube', distortion: 0.24, dist_mode: 'hard', warmth: 0.22, mix: 1.0, trance: 0.78 } },
        { id: 'euphoric_riser',  label: 'Euphoric Riser',       cfg: { filter_pos: 0.38,  filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.42, filter_drift: 0.40, drift_bars: 4,  washout: 0.48, reverb_mix: 0.58, reverb_size: 0.92, reverb_mode: 'shimmer', delay_mix: 0.36, delay_fb: 0.62, delay_mode: 'shimmer',  delay_div: '3/16', phaser_mix: 0.25, phaser_stages: 4, width_mod: 0.60, pump_depth: 0.55, pump_rate: '1/4', saturation: 0.20, sat_mode: 'warm', distortion: 0.05, dist_mode: 'soft', warmth: 0.15, mix: 1.0, trance: 0.88 } },
        { id: 'hypnotic_dub',    label: 'Hypnotic Dub',         cfg: { filter_pos: -0.18, filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.35, filter_drift: 0.35, drift_bars: 32, washout: 0.18, reverb_mix: 0.42, reverb_size: 0.82, reverb_mode: 'hall',    delay_mix: 0.45, delay_fb: 0.68, delay_mode: 'dub',      delay_div: '3/16', phaser_mix: 0.28, phaser_stages: 4, width_mod: 0.35, pump_depth: 0.25, pump_rate: '1/4', saturation: 0.28, sat_mode: 'tape', distortion: 0.06, dist_mode: 'soft', warmth: 0.28, mix: 1.0, trance: 0.72 } },
      ],
    },
    {
      genre: 'House & Techno',
      items: [
        { id: 'deep_house_warm',   label: 'Deep House Warm',      cfg: { filter_pos: -0.12, filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.20, filter_drift: 0.15, drift_bars: 16, washout: 0.05, reverb_mix: 0.22, reverb_size: 0.55, reverb_mode: 'plate',   delay_mix: 0.18, delay_fb: 0.38, delay_mode: 'tape',     delay_div: '3/16', phaser_mix: 0.12, phaser_stages: 2, width_mod: 0.18, pump_depth: 0.38, pump_rate: '1/4', saturation: 0.32, sat_mode: 'warm', distortion: 0.0,  dist_mode: 'soft', warmth: 0.35, mix: 1.0, trance: 0.48 } },
        { id: 'berlin_warehouse',  label: 'Berlin Warehouse',     cfg: { filter_pos: 0.12,  filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.48, filter_drift: 0.25, drift_bars: 8,  washout: 0.15, reverb_mix: 0.34, reverb_size: 0.88, reverb_mode: 'hall',    delay_mix: 0.26, delay_fb: 0.52, delay_mode: 'dub',      delay_div: '1/8',  phaser_mix: 0.15, phaser_stages: 8, width_mod: 0.15, pump_depth: 0.65, pump_rate: '1/4', saturation: 0.45, sat_mode: 'tube', distortion: 0.28, dist_mode: 'hard', warmth: 0.30, mix: 1.0, trance: 0.62 } },
        { id: 'tech_house_pump',   label: 'Tech House Pump',      cfg: { filter_pos: 0.0,   filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.30, filter_drift: 0.12, drift_bars: 4,  washout: 0.0,  reverb_mix: 0.14, reverb_size: 0.45, reverb_mode: 'plate',   delay_mix: 0.16, delay_fb: 0.32, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.08, phaser_stages: 2, width_mod: 0.22, pump_depth: 0.72, pump_rate: '1/4', saturation: 0.28, sat_mode: 'tape', distortion: 0.10, dist_mode: 'soft', warmth: 0.22, mix: 1.0, trance: 0.45 } },
        { id: 'minimal_filter',    label: 'Minimal Filter Sweep', cfg: { filter_pos: -0.40, filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.52, filter_drift: 0.48, drift_bars: 16, washout: 0.08, reverb_mix: 0.18, reverb_size: 0.60, reverb_mode: 'plate',   delay_mix: 0.24, delay_fb: 0.48, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.20, phaser_stages: 4, width_mod: 0.28, pump_depth: 0.30, pump_rate: '1/4', saturation: 0.18, sat_mode: 'tape', distortion: 0.04, dist_mode: 'soft', warmth: 0.12, mix: 1.0, trance: 0.55 } },
      ],
    },
    {
      genre: 'Drum & Bass / Jungle',
      items: [
        { id: 'liquid_roller',   label: 'Liquid Roller',        cfg: { filter_pos: 0.0,   filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.22, filter_drift: 0.24, drift_bars: 16, washout: 0.12, reverb_mix: 0.36, reverb_size: 0.80, reverb_mode: 'shimmer', delay_mix: 0.25, delay_fb: 0.46, delay_mode: 'stereo',   delay_div: '1/4',  phaser_mix: 0.16, phaser_stages: 4, width_mod: 0.45, pump_depth: 0.18, pump_rate: '1/8', saturation: 0.22, sat_mode: 'warm', distortion: 0.05, dist_mode: 'soft', warmth: 0.24, mix: 1.0, trance: 0.64 } },
        { id: 'neuro_grit',      label: 'Neuro Grit',           cfg: { filter_pos: 0.15,  filter_mix: 0.85, filter_mode: 'lp_hp', filter_res: 0.62, filter_drift: 0.35, drift_bars: 4,  washout: 0.05, reverb_mix: 0.14, reverb_size: 0.42, reverb_mode: 'plate',   delay_mix: 0.15, delay_fb: 0.35, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.42, phaser_stages: 8, width_mod: 0.38, pump_depth: 0.35, pump_rate: '1/8', saturation: 0.52, sat_mode: 'tube', distortion: 0.38, dist_mode: 'hard', warmth: 0.32, mix: 1.0, trance: 0.50 } },
        { id: 'jungle_dub_echo', label: 'Jungle Dub Echo',      cfg: { filter_pos: -0.22, filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.38, filter_drift: 0.18, drift_bars: 8,  washout: 0.20, reverb_mix: 0.32, reverb_size: 0.72, reverb_mode: 'hall',    delay_mix: 0.44, delay_fb: 0.70, delay_mode: 'dub',      delay_div: '3/16', phaser_mix: 0.22, phaser_stages: 4, width_mod: 0.24, pump_depth: 0.12, pump_rate: '1/4', saturation: 0.40, sat_mode: 'tape', distortion: 0.18, dist_mode: 'soft', warmth: 0.36, mix: 1.0, trance: 0.58 } },
      ],
    },
    {
      genre: 'Hip-Hop & Trap',
      items: [
        { id: 'lofi_tape_haze',  label: 'Lo-Fi Tape Haze',      cfg: { filter_pos: -0.35, filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.18, filter_drift: 0.28, drift_bars: 8,  washout: 0.12, reverb_mix: 0.28, reverb_size: 0.58, reverb_mode: 'plate',   delay_mix: 0.22, delay_fb: 0.42, delay_mode: 'tape',     delay_div: '1/4',  phaser_mix: 0.14, phaser_stages: 2, width_mod: 0.30, pump_depth: 0.22, pump_rate: '1/4', saturation: 0.52, sat_mode: 'tape', distortion: 0.14, dist_mode: 'soft', warmth: 0.55, mix: 1.0, trance: 0.42 } },
        { id: 'trap_dark_wash',  label: 'Trap Dark Wash',       cfg: { filter_pos: -0.45, filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.28, filter_drift: 0.20, drift_bars: 16, washout: 0.32, reverb_mix: 0.45, reverb_size: 0.86, reverb_mode: 'hall',    delay_mix: 0.28, delay_fb: 0.50, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.18, phaser_stages: 4, width_mod: 0.40, pump_depth: 0.15, pump_rate: '1/2', saturation: 0.35, sat_mode: 'tube', distortion: 0.20, dist_mode: 'soft', warmth: 0.28, mix: 1.0, trance: 0.68 } },
        { id: 'boom_bap_crunch', label: 'Boom Bap Crunch',      cfg: { filter_pos: -0.15, filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.15, filter_drift: 0.08, drift_bars: 16, washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.36, reverb_mode: 'plate',   delay_mix: 0.12, delay_fb: 0.25, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.05, phaser_stages: 2, width_mod: 0.05, pump_depth: 0.10, pump_rate: '1/4', saturation: 0.58, sat_mode: 'tape', distortion: 0.24, dist_mode: 'tape_crunch', warmth: 0.48, mix: 1.0, trance: 0.25 } },
      ],
    },
    {
      genre: 'Dubstep, Wah & Bass',
      items: [
        { id: 'dubstep_wobble',       label: 'Dubstep Wobble (1/8)',     cfg: { filter_pos: -0.26, filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.62, filter_drift: 0.78, drift_bars: 0.125,  washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.48, reverb_mode: 'plate', delay_mix: 0.16, delay_fb: 0.38, delay_mode: 'pingpong', delay_div: '1/8',  phaser_mix: 0.24, phaser_stages: 4, width_mod: 0.35, pump_depth: 0.40, pump_rate: '1/2', saturation: 0.34, sat_mode: 'tube', distortion: 0.22, dist_mode: 'soft', warmth: 0.28, mix: 1.0, trance: 0.85 } },
        { id: 'triplet_wobble',       label: 'Triplet Wobble (1/8T)',    cfg: { filter_pos: -0.12, filter_mix: 0.78, filter_mode: 'vowel', filter_res: 0.64, filter_drift: 0.80, drift_bars: 0.0833, washout: 0.0,  reverb_mix: 0.14, reverb_size: 0.50, reverb_mode: 'plate', delay_mix: 0.18, delay_fb: 0.40, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.30, phaser_stages: 8, width_mod: 0.40, pump_depth: 0.32, pump_rate: '1/2', saturation: 0.36, sat_mode: 'tube', distortion: 0.24, dist_mode: 'tape_crunch', warmth: 0.25, mix: 1.0, trance: 0.88 } },
        { id: 'wah_auto_funk',        label: 'Wah-Wah Auto Filter',      cfg: { filter_pos: 0.05,  filter_mix: 1.00, filter_mode: 'wah',   filter_res: 0.66, filter_drift: 0.72, drift_bars: 0.25,   washout: 0.0,  reverb_mix: 0.16, reverb_size: 0.52, reverb_mode: 'plate', delay_mix: 0.18, delay_fb: 0.36, delay_mode: 'tape',     delay_div: '3/16', phaser_mix: 0.22, phaser_stages: 4, width_mod: 0.28, pump_depth: 0.18, pump_rate: '1/4', saturation: 0.28, sat_mode: 'warm', distortion: 0.16, dist_mode: 'soft', warmth: 0.22, mix: 1.0, trance: 0.80 } },
        { id: 'vowel_talk_bass',      label: 'Talking Formant Bass',     cfg: { filter_pos: 0.0,   filter_mix: 0.80, filter_mode: 'vowel', filter_res: 0.68, filter_drift: 0.75, drift_bars: 0.125,  washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.45, reverb_mode: 'plate', delay_mix: 0.14, delay_fb: 0.35, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.34, phaser_stages: 8, width_mod: 0.36, pump_depth: 0.28, pump_rate: '1/4', saturation: 0.36, sat_mode: 'tube', distortion: 0.26, dist_mode: 'soft', warmth: 0.24, mix: 1.0, trance: 0.85 } },
        { id: 'sub_cavern',           label: 'Sub Cavern',               cfg: { filter_pos: -0.30, filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.45, filter_drift: 0.30, drift_bars: 8,      washout: 0.25, reverb_mix: 0.48, reverb_size: 0.90, reverb_mode: 'hall',  delay_mix: 0.34, delay_fb: 0.60, delay_mode: 'dub',      delay_div: '3/16', phaser_mix: 0.24, phaser_stages: 4, width_mod: 0.35, pump_depth: 0.30, pump_rate: '1/2', saturation: 0.42, sat_mode: 'warm', distortion: 0.22, dist_mode: 'soft', warmth: 0.38, mix: 1.0, trance: 0.65 } },
        { id: 'wobble_phaser',        label: 'Wobble Phaser',            cfg: { filter_pos: 0.08,  filter_mix: 0.82, filter_mode: 'lp_hp', filter_res: 0.70, filter_drift: 0.65, drift_bars: 0.25,   washout: 0.08, reverb_mix: 0.18, reverb_size: 0.50, reverb_mode: 'plate', delay_mix: 0.20, delay_fb: 0.40, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.68, phaser_stages: 8, width_mod: 0.50, pump_depth: 0.42, pump_rate: '1/8', saturation: 0.42, sat_mode: 'tube', distortion: 0.26, dist_mode: 'hard', warmth: 0.25, mix: 1.0, trance: 0.58 } },
        { id: 'riddim_crush',         label: 'Riddim Crush',             cfg: { filter_pos: -0.18, filter_mix: 0.82, filter_mode: 'lp_hp', filter_res: 0.72, filter_drift: 0.68, drift_bars: 0.25,   washout: 0.0,  reverb_mix: 0.14, reverb_size: 0.38, reverb_mode: 'plate', delay_mix: 0.18, delay_fb: 0.45, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.54, phaser_stages: 8, width_mod: 0.42, pump_depth: 0.26, pump_rate: '1/2', gate_depth: 0.32, gate_rate: '1/8', gate_pattern: 'pulse', saturation: 0.40, sat_mode: 'tube', distortion: 0.30, dist_mode: 'hard', warmth: 0.32, mix: 1.0, trance: 0.52 } },
        { id: 'coupled_yoi_growl',    label: 'Coupled Yoi Growl',        cfg: { filter_pos: -0.10, filter_mix: 0.76, filter_mode: 'vowel', filter_res: 0.64, filter_drift: 0.82, drift_bars: 0.125,  washout: 0.0,  reverb_mix: 0.14, reverb_size: 0.42, reverb_mode: 'plate', delay_mix: 0.16, delay_fb: 0.38, delay_mode: 'dub',      delay_div: '3/16', phaser_mix: 0.34, phaser_stages: 8, width_mod: 0.42, pump_depth: 0.40, pump_rate: '1/2', saturation: 0.38, sat_mode: 'tube', distortion: 0.28, dist_mode: 'tape_crunch', warmth: 0.28, mix: 1.0, trance: 0.84 } },
        { id: 'fm_call_response',     label: 'FM Call & Response Fold',  cfg: { filter_pos: -0.04, filter_mix: 0.74, filter_mode: 'vowel', filter_res: 0.60, filter_drift: 0.84, drift_bars: 0.0833, washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.36, reverb_mode: 'plate', delay_mix: 0.16, delay_fb: 0.40, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.46, phaser_stages: 8, width_mod: 0.46, pump_depth: 0.44, pump_rate: '1/2', saturation: 0.40, sat_mode: 'tube', distortion: 0.32, dist_mode: 'fold', warmth: 0.26, mix: 1.0, trance: 0.86 } },
        { id: 'neuro_reese_notch',    label: 'Neuro Reese Notch Swell',  cfg: { filter_pos: -0.16, filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.68, filter_drift: 0.58, drift_bars: 0.5,    washout: 0.06, reverb_mix: 0.18, reverb_size: 0.50, reverb_mode: 'plate', delay_mix: 0.20, delay_fb: 0.42, delay_mode: 'stereo',   delay_div: '3/16', phaser_mix: 0.66, phaser_stages: 8, width_mod: 0.66, pump_depth: 0.32, pump_rate: '1/2', saturation: 0.42, sat_mode: 'tube', distortion: 0.22, dist_mode: 'soft', warmth: 0.34, mix: 1.0, trance: 0.68 } },
        { id: 'tearout_fold_stomp',   label: 'Tearout Fold Stomp',       cfg: { filter_pos: -0.14, filter_mix: 0.82, filter_mode: 'lp_hp', filter_res: 0.66, filter_drift: 0.86, drift_bars: 0.0625, washout: 0.0,  reverb_mix: 0.10, reverb_size: 0.32, reverb_mode: 'plate', delay_mix: 0.12, delay_fb: 0.34, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.48, phaser_stages: 8, width_mod: 0.44, pump_depth: 0.44, pump_rate: '1/2', gate_depth: 0.36, gate_rate: '1/16', gate_pattern: 'chop', saturation: 0.46, sat_mode: 'tube', distortion: 0.36, dist_mode: 'fold', warmth: 0.30, mix: 1.0, trance: 0.74 } },
        { id: 'sunburst_melodic_fm',  label: 'Sunburst Melodic FM',      cfg: { filter_pos: -0.08, filter_mix: 0.76, filter_mode: 'vowel', filter_res: 0.62, filter_drift: 0.78, drift_bars: 0.125,  washout: 0.0,  reverb_mix: 0.14, reverb_size: 0.46, reverb_mode: 'plate', delay_mix: 0.18, delay_fb: 0.40, delay_mode: 'dub',      delay_div: '3/16', phaser_mix: 0.36, phaser_stages: 8, width_mod: 0.58, pump_depth: 0.38, pump_rate: '1/2', saturation: 0.38, sat_mode: 'tube', distortion: 0.26, dist_mode: 'soft', warmth: 0.28, mix: 1.0, trance: 0.84 } },
        { id: 'sunburst_riddim_yoi',  label: 'Sunburst Riddim Yoi-Yoi',  cfg: { filter_pos: -0.04, filter_mix: 0.78, filter_mode: 'vowel', filter_res: 0.72, filter_drift: 0.84, drift_bars: 0.0833, washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.38, reverb_mode: 'plate', delay_mix: 0.16, delay_fb: 0.42, delay_mode: 'pingpong', delay_div: '1/8T', phaser_mix: 0.48, phaser_stages: 8, width_mod: 0.50, pump_depth: 0.30, pump_rate: '1/2', gate_depth: 0.28, gate_rate: '1/8', gate_pattern: 'pulse', saturation: 0.40, sat_mode: 'tube', distortion: 0.30, dist_mode: 'tape_crunch', warmth: 0.26, mix: 1.0, trance: 0.88 } },
        { id: 'sunburst_robot_talk',  label: 'Sunburst Robot Talker',    cfg: { filter_pos: -0.02, filter_mix: 0.76, filter_mode: 'vowel', filter_res: 0.70, filter_drift: 0.86, drift_bars: 0.125,  washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.36, reverb_mode: 'plate', delay_mix: 0.16, delay_fb: 0.38, delay_mode: 'slap',     delay_div: '1/8',  phaser_mix: 0.52, phaser_stages: 8, width_mod: 0.58, pump_depth: 0.42, pump_rate: '1/2', saturation: 0.44, sat_mode: 'tube', distortion: 0.34, dist_mode: 'fold', warmth: 0.28, mix: 1.0, trance: 0.88 } },
      ],
    },
    {
      genre: 'Ambient & Indie / Shoegaze',
      items: [
        { id: 'shoegaze_wall',   label: 'Shoegaze Wall',        cfg: { filter_pos: -0.08, filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.28, filter_drift: 0.32, drift_bars: 16, washout: 0.42, reverb_mix: 0.68, reverb_size: 0.94, reverb_mode: 'shimmer', delay_mix: 0.40, delay_fb: 0.64, delay_mode: 'stereo',   delay_div: '1/4',  phaser_mix: 0.36, phaser_stages: 4, width_mod: 0.65, pump_depth: 0.0,  pump_rate: '1/4', saturation: 0.44, sat_mode: 'warm', distortion: 0.28, dist_mode: 'fuzz', warmth: 0.42, mix: 1.0, trance: 0.82 } },
        { id: 'ambient_shimmer', label: 'Ambient Shimmer',      cfg: { filter_pos: 0.05,  filter_mix: 0.70, filter_mode: 'lp_hp', filter_res: 0.18, filter_drift: 0.45, drift_bars: 32, washout: 0.62, reverb_mix: 0.78, reverb_size: 0.98, reverb_mode: 'shimmer', delay_mix: 0.48, delay_fb: 0.72, delay_mode: 'shimmer',  delay_div: '1/2',  phaser_mix: 0.26, phaser_stages: 4, width_mod: 0.75, pump_depth: 0.0,  pump_rate: '1/2', saturation: 0.16, sat_mode: 'tape', distortion: 0.0,  dist_mode: 'soft', warmth: 0.24, mix: 1.0, trance: 0.92 } },
        { id: 'dream_pop_drift', label: 'Dream Pop Drift',      cfg: { filter_pos: -0.10, filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.22, filter_drift: 0.30, drift_bars: 16, washout: 0.22, reverb_mix: 0.48, reverb_size: 0.80, reverb_mode: 'hall',    delay_mix: 0.32, delay_fb: 0.50, delay_mode: 'tape',     delay_div: '3/16', phaser_mix: 0.32, phaser_stages: 4, width_mod: 0.50, pump_depth: 0.08, pump_rate: '1/4', saturation: 0.26, sat_mode: 'tape', distortion: 0.04, dist_mode: 'soft', warmth: 0.30, mix: 1.0, trance: 0.70 } },
      ],
    },
    {
      genre: 'Song Sections',
      items: [
        { id: 'intro',  label: 'Intro',  cfg: { filter_pos: -0.65, filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.25, filter_drift: 0.15, washout: 0.15, reverb_mix: 0.40, reverb_size: 0.75, delay_mix: 0.15, delay_fb: 0.40, phaser_mix: 0.08, width_mod: 0.10, pump_depth: 0.0,  warmth: 0.05, mix: 1.0, trance: 0.70 } },
        { id: 'verse',  label: 'Verse',  cfg: { filter_pos: -0.05, filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.20, filter_drift: 0.20, washout: 0.0,  reverb_mix: 0.12, reverb_size: 0.60, delay_mix: 0.10, delay_fb: 0.35, phaser_mix: 0.12, width_mod: 0.14, pump_depth: 0.0,  warmth: 0.05, mix: 1.0, trance: 0.45 } },
        { id: 'chorus', label: 'Chorus', cfg: { filter_pos: 0.0,   filter_mix: 0.75, filter_mode: 'lp_hp', filter_res: 0.25, filter_drift: 0.15, washout: 0.0,  reverb_mix: 0.20, reverb_size: 0.70, delay_mix: 0.22, delay_fb: 0.45, phaser_mix: 0.10, width_mod: 0.28, pump_depth: 0.25, warmth: 0.18, mix: 1.0, trance: 0.65 } },
        { id: 'bridge', label: 'Bridge', cfg: { filter_pos: 0.45,  filter_mix: 0.80, filter_mode: 'lp_hp', filter_res: 0.35, filter_drift: 0.30, washout: 0.35, reverb_mix: 0.50, reverb_size: 0.85, delay_mix: 0.32, delay_fb: 0.55, phaser_mix: 0.22, width_mod: 0.24, pump_depth: 0.15, warmth: 0.05, mix: 1.0, trance: 0.80 } },
        { id: 'outro',  label: 'Outro',  cfg: { filter_pos: -0.75, filter_mix: 0.85, filter_mode: 'lp_hp', filter_res: 0.30, filter_drift: 0.25, washout: 0.55, reverb_mix: 0.60, reverb_size: 0.90, delay_mix: 0.30, delay_fb: 0.60, phaser_mix: 0.15, width_mod: 0.16, pump_depth: 0.0,  warmth: 0.10, mix: 1.0, trance: 0.85 } },
      ],
    },
  ];
  const PRESETS = HX.DJ_PRESETS = {};
  const PRESET_AUTO = HX.DJ_PRESET_AUTO = {};
  PRESET_GROUPS.forEach((g) => g.items.forEach((it) => {
    PRESETS[it.id] = it.cfg;
    if (it.auto) PRESET_AUTO[it.id] = it.auto;
  }));

  const KNOBS = [
    { id: 'filter_pos',   label: 'DJ Filter',    min: -1,  max: 1,   step: 0.01, def: 0.0,  fmt: v => Math.abs(v) < 0.005 ? 'Flat' : (v < 0 ? `LP ${Math.round(-v * 100)}%` : `HP ${Math.round(v * 100)}%`) },
    { id: 'filter_res',   label: 'Resonance',    min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'filter_drift', label: 'LFO Drift',    min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%`, hasDriftOpts: true },
    { id: 'washout',      label: 'Washout',      min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'reverb_mix',   label: 'Reverb Mix',   min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'reverb_size',  label: 'Reverb Size',  min: 0.1, max: 1,   step: 0.01, def: 0.70, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'delay_mix',    label: 'Delay Mix',    min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%`, hasDelayOpts: true },
    { id: 'delay_fb',     label: 'Delay FB',     min: 0,   max: 0.85, step: 0.01, def: 0.45, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'phaser_mix',   label: 'Phaser',       min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'width_mod',    label: 'Width',        min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'pump_depth',   label: 'Pump 1/4',     min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'saturation',   label: 'Saturation',   min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'distortion',   label: 'Distortion',   min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'gate_depth',   label: 'Trance Gate',  min: 0,   max: 1,   step: 0.01, def: 0.0,  fmt: v => `${Math.round(v * 100)}%` },
    ...Array.from({ length: 16 }, (_, idx) => ({
      id: 'macro_' + (idx + 1),
      label: 'Custom',
      min: 0,
      max: 1,
      step: 0.01,
      def: 0.0,
      fmt: v => `${Math.round(v * 100)}%`,
      isCustom: true,
      extraFill: idx >= 4,
    })),
  ];

  const KNOB_PRESETS = HX.DJ_KNOB_PRESETS = {
    filter_pos: [
      { id: 'deep_kill',   label: 'Deep Kill (LP/HP)',    set: { filter_mode: 'lp_hp', filter_mix: 1.00 } },
      { id: 'club_smooth', label: 'Club Smooth (75%)',    set: { filter_mode: 'lp_hp', filter_mix: 0.75 } },
      { id: 'acid_303',    label: 'Acid 303 Peak',        set: { filter_mode: 'lp_hp', filter_mix: 0.90 } },
      { id: 'wah_bp',      label: 'Wah-Wah Bandpass',     set: { filter_mode: 'wah',   filter_mix: 1.00 } },
      { id: 'vowel_talk',  label: 'Talking Vowel Formant', set: { filter_mode: 'vowel', filter_mix: 1.00 } },
      { id: 'subtle_air',  label: 'Subtle Air (50%)',     set: { filter_mode: 'lp_hp', filter_mix: 0.50 } },
    ],
    filter_res: [
      { id: 'butterworth',  label: 'Butterworth Smooth', set: { filter_mode: 'lp_hp' } },
      { id: 'warm_vocal',   label: 'Warm Vocal Peak',    set: { filter_mode: 'lp_hp' } },
      { id: 'acid_whistle', label: 'Acid Whistle Q',     set: { filter_mode: 'lp_hp' } },
      { id: 'wah_throat',   label: 'Wah Throat Q',       set: { filter_mode: 'wah' } },
      { id: 'self_osc',     label: 'Formant Vowel Q',    set: { filter_mode: 'vowel' } },
    ],
    filter_drift: [
      { id: 'hypnosis_16', label: '16-Bar Hypnosis',     set: { drift_bars: 16 } },
      { id: 'wobble_4',    label: '4-Bar Sweep',         set: { drift_bars: 4 } },
      { id: 'glacial_32',  label: '32-Bar Glacial',      set: { drift_bars: 32 } },
      { id: 'wob_1_4',     label: 'Dubstep Wobble 1/4',  set: { drift_bars: 0.25 } },
      { id: 'wob_1_8',     label: 'Dubstep Wobble 1/8',  set: { drift_bars: 0.125 } },
      { id: 'wob_1_8t',    label: 'Triplet Wobble 1/8T', set: { drift_bars: 0.0833 } },
      { id: 'wob_1_16',    label: 'Fast Wobble 1/16',    set: { drift_bars: 0.0625 } },
      { id: 'still_off',   label: '64-Bar Horizon',      set: { drift_bars: 64 } },
    ],
    washout: [
      { id: 'clean_riser',  label: 'Clean Club Riser', set: { reverb_mode: 'hall', delay_mode: 'pingpong' } },
      { id: 'shimmer_lift', label: 'Shimmer Lift',     set: { reverb_mode: 'shimmer' } },
      { id: 'dub_wash',     label: 'Dub Echo Wash',    set: { delay_mode: 'dub' } },
    ],
    reverb_mix: [
      { id: 'mod_hall',           label: 'Lush Mod Hall',         set: { reverb_mode: 'hall',    reverb_size: 0.76 } },
      { id: 'studio_plate',       label: 'Bright Plate',          set: { reverb_mode: 'plate',   reverb_size: 0.58 } },
      { id: 'shimmer_halo',       label: 'Angelic Shimmer',       set: { reverb_mode: 'shimmer', reverb_size: 0.90 } },
      { id: 'os_dragonfly_hall',  label: 'Dragonfly Hall (LV2)',  companion: 'dragonfly_hall',  set: { reverb_mode: 'hall' } },
      { id: 'os_dragonfly_plate', label: 'Dragonfly Plate (LV2)', companion: 'dragonfly_plate', set: { reverb_mode: 'plate' } },
    ],
    reverb_size: [
      { id: 'tight_room',  label: 'Tight Room',      set: { reverb_mode: 'plate' } },
      { id: 'vocal_plate', label: 'Vocal Plate',     set: { reverb_mode: 'plate' } },
      { id: 'arena_hall',  label: 'Arena Hall',      set: { reverb_mode: 'hall' } },
      { id: 'inf_canyon',  label: 'Infinite Canyon', set: { reverb_mode: 'shimmer' } },
    ],
    delay_mix: [
      { id: 'pp_3_16',   label: 'Ping-Pong 3/16',   set: { delay_mode: 'pingpong', delay_div: '3/16' } },
      { id: 'tape_1_4',  label: 'Warm Tape 1/4',    set: { delay_mode: 'tape',     delay_div: '1/4' } },
      { id: 'dub_3_16',  label: 'Dub Throw 3/16',   set: { delay_mode: 'dub',      delay_div: '3/16' } },
      { id: 'dub_2bar',  label: '2-Bar Dub Throw',  set: { delay_mode: 'dub',      delay_div: '2 bar' } },
      { id: 'shim_1_2',  label: 'Shimmer Echo 1/2', set: { delay_mode: 'shimmer',  delay_div: '1/2' } },
      { id: 'slap_1_8',  label: 'Slapback 1/8',     set: { delay_mode: 'slap',     delay_div: '1/8' } },
      { id: 'trip_1_8t', label: 'Triplet 1/8T',     set: { delay_mode: 'pingpong', delay_div: '1/8T' } },
    ],
    delay_fb: [
      { id: 'tight_slap', label: 'Tight Slap',    set: { delay_mode: 'slap' } },
      { id: 'groove_rep', label: 'Groove Repeat', set: { delay_mode: 'pingpong' } },
      { id: 'dub_regen',  label: 'Dub Regen',     set: { delay_mode: 'dub' } },
      { id: 'runaway',    label: 'Tape Echo',     set: { delay_mode: 'tape' } },
    ],
    phaser_mix: [
      { id: 'classic_4', label: '4-Stage Classic', set: { phaser_stages: 4 } },
      { id: 'jet_8',     label: '8-Stage Jet',     set: { phaser_stages: 8 } },
      { id: 'subtle_2',  label: '2-Stage Subtle',  set: { phaser_stages: 2 } },
    ],
    width_mod: [
      { id: 'natural_15', label: 'Natural Stereo', set: { _forceMonoWidth: false } },
      { id: 'mono_0',     label: 'Mono Check',     set: { _forceMonoWidth: true } },
      { id: 'wide_55',    label: 'Wide Club',      set: { _forceMonoWidth: false } },
      { id: 'hyper_90',   label: 'Hyper Halo',     set: { _forceMonoWidth: false } },
    ],
    pump_depth: [
      { id: 'house_1_4',  label: 'House Duck 1/4',     set: { pump_rate: '1/4' } },
      { id: 'double_1_8', label: 'Double-Time 1/8',    set: { pump_rate: '1/8' } },
      { id: 'half_1_2',   label: 'Half-Time Sway 1/2', set: { pump_rate: '1/2' } },
    ],
    saturation: [
      { id: 'tape_warm',    label: 'Magnetic Tape',       set: { sat_mode: 'tape' } },
      { id: 'triode_tube',  label: 'Triode Tube',         set: { sat_mode: 'tube' } },
      { id: 'console_warm', label: 'Console Iron',        set: { sat_mode: 'warm' } },
      { id: 'os_hx_sat',    label: '4x Analog Sat (LV2)', companion: 'hx_sat', set: { sat_mode: 'tape' } },
    ],
    distortion: [
      { id: 'tube_drive',     label: 'Warm Triode Tube',      set: { dist_mode: 'soft' } },
      { id: 'soft_clip',      label: 'Gentle Overdrive',      set: { dist_mode: 'hard' } },
      { id: 'tape_crunch',    label: 'Tape Crunch',           set: { dist_mode: 'tape_crunch' } },
      { id: 'velvet_fuzz',    label: 'Velvet Fuzz',           set: { dist_mode: 'fuzz' } },
      { id: 'wavefold',       label: 'Warm Wavefold',         set: { dist_mode: 'fold' } },
      { id: 'os_hx_drive',    label: '4x Analog Drive (LV2)', companion: 'hx_drive',    set: { dist_mode: 'soft' } },
      { id: 'os_hx_fuzz',     label: '4x Velvet Fuzz (LV2)',  companion: 'hx_drive',    set: { dist_mode: 'fuzz' } },
      { id: 'os_wolf_shaper', label: 'Wolf Shaper (LV2)',     companion: 'wolf_shaper', set: { dist_mode: 'hard' } },
    ],
    gate_depth: [
      { id: 'trance_1_16',   label: 'Classic 1/16 Trance', set: { gate_rate: '1/16', gate_pattern: 'trance' } },
      { id: 'pulse_1_8',     label: 'Hypnotic 1/8 Pulse',  set: { gate_rate: '1/8',  gate_pattern: 'pulse' } },
      { id: 'triplet_1_8t',  label: 'Triplet 1/8T Gate',   set: { gate_rate: '1/8T', gate_pattern: 'trance' } },
      { id: 'stutter_chop',  label: 'Hard Stutter Chop',   set: { gate_rate: '1/16', gate_pattern: 'chop' } },
      { id: 'quarter_pulse', label: 'Quarter-Note Throb',  set: { gate_rate: '1/4',  gate_pattern: 'pulse' } },
    ],
    custom: [
      { id: 'custom_idle', label: 'Unmapped / Custom' },
      { id: 'pick_map',    label: '+ Pick in Device View…' },
      { id: 'reset_0',     label: 'Reset 0%' },
      { id: 'set_50',      label: 'Set 50%' },
      { id: 'set_100',     label: 'Set 100%' },
    ],
  };

  const MASTER_FADERS = [
    { id: 'warmth', label: 'Warmth',  min: 0, max: 1, step: 0.01, def: 0.0, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'mix',    label: 'Dry/Wet', min: 0, max: 1, step: 0.01, def: 1.0, fmt: v => `${Math.round(v * 100)}%` },
    { id: 'trance', label: 'Trance',  min: 0, max: 1, step: 0.01, def: 0.0, fmt: v => `${Math.round(v * 100)}%` },
  ];

  /* Recommended musical Wet/Dry defaults per effect knob (0..1) + priority ranking (1 = highest mainstay -> 13 = shed first) */
  const RECOMMENDED_KNOB_WET = HX.DJ_RECOMMENDED_WET = {
    filter_pos:   0.85,
    filter_res:   0.75,
    filter_drift: 0.70,
    washout:      0.80,
    reverb_mix:   0.70,
    reverb_size:  0.85,
    delay_mix:    0.65,
    delay_fb:     0.75,
    phaser_mix:   0.60,
    width_mod:    0.75,
    pump_depth:   1.00,
    saturation:   0.65,
    distortion:   0.50,
    gate_depth:   0.75,
  };

  const PRESET_KNOB_WET = HX.DJ_PRESET_WET = {
    clean_flat:      {},
    trance_drift:    { filter_pos: 0.82, reverb_mix: 0.74, delay_mix: 0.68, pump_depth: 0.50, saturation: 0.60 },
    acid_tunnel:     { filter_pos: 0.92, filter_res: 0.88, filter_drift: 0.80, delay_mix: 0.70, pump_depth: 0.55, saturation: 0.75, distortion: 0.58 },
    euphoric_riser:  { filter_pos: 0.85, washout: 0.90, reverb_mix: 0.84, reverb_size: 0.92, delay_mix: 0.72, width_mod: 0.82, pump_depth: 0.55 },
    hypnotic_dub:    { filter_pos: 0.82, reverb_mix: 0.76, delay_mix: 0.80, delay_fb: 0.82, pump_depth: 0.50, saturation: 0.68 },
    deep_house_warm: { filter_pos: 0.78, reverb_mix: 0.65, delay_mix: 0.62, pump_depth: 0.55, saturation: 0.72 },
    berlin_warehouse:{ filter_pos: 0.85, reverb_mix: 0.74, reverb_size: 0.88, delay_mix: 0.68, pump_depth: 0.60, saturation: 0.75, distortion: 0.55 },
    tech_house_pump: { filter_pos: 0.80, reverb_mix: 0.55, delay_mix: 0.60, pump_depth: 0.65, saturation: 0.68 },
    minimal_filter:  { filter_pos: 0.85, filter_res: 0.80, filter_drift: 0.75, delay_mix: 0.66, pump_depth: 0.50 },
    liquid_roller:   { filter_pos: 0.78, reverb_mix: 0.76, delay_mix: 0.68, width_mod: 0.80, pump_depth: 0.45, saturation: 0.65 },
    neuro_grit:      { filter_pos: 0.88, filter_res: 0.85, phaser_mix: 0.72, pump_depth: 0.50, saturation: 0.80, distortion: 0.68 },
    jungle_dub_echo: { filter_pos: 0.80, reverb_mix: 0.72, delay_mix: 0.82, delay_fb: 0.85, pump_depth: 0.45, saturation: 0.74 },
    lofi_tape_haze:  { filter_pos: 0.78, reverb_mix: 0.66, delay_mix: 0.64, pump_depth: 0.50, saturation: 0.78, distortion: 0.48 },
    trap_dark_wash:  { filter_pos: 0.84, washout: 0.82, reverb_mix: 0.78, delay_mix: 0.68, pump_depth: 0.48, saturation: 0.68 },
    boom_bap_crunch: { filter_pos: 0.76, reverb_mix: 0.52, delay_mix: 0.55, pump_depth: 0.48, saturation: 0.80, distortion: 0.55 },
    dubstep_wobble:  { filter_pos: 1.00, filter_res: 0.86, filter_drift: 0.92, pump_depth: 0.55, saturation: 0.76, distortion: 0.62 },
    triplet_wobble:  { filter_pos: 1.00, filter_res: 0.88, filter_drift: 0.94, pump_depth: 0.52, saturation: 0.76, distortion: 0.62 },
    wah_auto_funk:   { filter_pos: 1.00, filter_res: 0.86, filter_drift: 0.88, delay_mix: 0.64, pump_depth: 0.48 },
    vowel_talk_bass: { filter_pos: 1.00, filter_res: 0.88, filter_drift: 0.90, phaser_mix: 0.68, pump_depth: 0.50, distortion: 0.60 },
    sub_cavern:      { filter_pos: 0.82, washout: 0.82, reverb_mix: 0.80, delay_mix: 0.74, pump_depth: 0.52, saturation: 0.72 },
    wobble_phaser:   { filter_pos: 0.88, filter_res: 0.86, filter_drift: 0.88, phaser_mix: 0.82, pump_depth: 0.55 },
    riddim_crush:       { filter_pos: 0.82, filter_res: 0.84, phaser_mix: 0.72, pump_depth: 0.44, saturation: 0.64, distortion: 0.52 },
    coupled_yoi_growl:  { filter_pos: 0.76, filter_res: 0.82, filter_drift: 0.88, phaser_mix: 0.56, pump_depth: 0.50, saturation: 0.60, distortion: 0.50 },
    fm_call_response:   { filter_pos: 0.74, filter_res: 0.80, filter_drift: 0.90, phaser_mix: 0.64, pump_depth: 0.52, saturation: 0.62, distortion: 0.52 },
    neuro_reese_notch:  { filter_pos: 0.80, filter_res: 0.82, filter_drift: 0.78, phaser_mix: 0.76, width_mod: 0.84, pump_depth: 0.44, saturation: 0.64, distortion: 0.44 },
    tearout_fold_stomp:  { filter_pos: 0.82, filter_res: 0.80, filter_drift: 0.90, phaser_mix: 0.62, gate_depth: 0.56, pump_depth: 0.52, saturation: 0.66, distortion: 0.54 },
    sunburst_melodic_fm: { filter_pos: 0.76, filter_res: 0.78, filter_drift: 0.84, phaser_mix: 0.54, width_mod: 0.78, pump_depth: 0.46, saturation: 0.58, distortion: 0.46 },
    sunburst_riddim_yoi: { filter_pos: 0.78, filter_res: 0.86, filter_drift: 0.90, phaser_mix: 0.64, gate_depth: 0.50, pump_depth: 0.42, saturation: 0.60, distortion: 0.50 },
    sunburst_robot_talk: { filter_pos: 0.76, filter_res: 0.84, filter_drift: 0.92, phaser_mix: 0.68, width_mod: 0.78, pump_depth: 0.50, saturation: 0.64, distortion: 0.54 },
    shoegaze_wall:   { filter_pos: 0.78, washout: 0.86, reverb_mix: 0.88, reverb_size: 0.94, delay_mix: 0.76, width_mod: 0.84, saturation: 0.74, distortion: 0.58 },
    ambient_shimmer: { filter_pos: 0.74, washout: 0.90, reverb_mix: 0.90, reverb_size: 0.96, delay_mix: 0.80, width_mod: 0.86 },
    dream_pop_drift: { filter_pos: 0.78, washout: 0.78, reverb_mix: 0.78, delay_mix: 0.70, phaser_mix: 0.68, width_mod: 0.80, pump_depth: 0.45 },
  };

  /* Effect priority ranking: 1..4 are protected mainstays (DJ Filter, Reverb, Delay, Gentle Pumping);
     higher rank numbers (13 -> 5) are shed first when Minimal <-> Maximum CPU load slider is lowered. */
  const EFFECT_PRIORITY_RANK = HX.DJ_EFFECT_PRIORITY = {
    filter_pos:   1,
    reverb_mix:   2,
    delay_mix:    3,
    pump_depth:   4,
    washout:      5,
    saturation:   6,
    filter_res:   7,
    reverb_size:  8,
    delay_fb:     9,
    width_mod:    10,
    filter_drift: 11,
    phaser_mix:   12,
    distortion:   13,
    gate_depth:   14,
  };

  function recommendedWetForKnob(knobId, presetId) {
    const pMap = (presetId && PRESET_KNOB_WET[presetId]) || null;
    if (pMap && typeof pMap[knobId] === 'number') return pMap[knobId];
    if (typeof RECOMMENDED_KNOB_WET[knobId] === 'number') return RECOMMENDED_KNOB_WET[knobId];
    return 1.0;
  }

  function defaultKnobWet(presetId) {
    const out = {};
    KNOBS.forEach((k) => { out[k.id] = recommendedWetForKnob(k.id, presetId); });
    return out;
  }

  /* Slow-Mo: curated tempo-synced poly-phrased knob groups (4-6 focused knobs per preset, never all 13 at once) */
  const SLOW_MO_RATES = HX.DJ_SLOW_MO_RATES = [
    { bars: 1,  label: '1 Bar (Fast)' },
    { bars: 2,  label: '2 Bars' },
    { bars: 4,  label: '4 Bars' },
    { bars: 8,  label: '8 Bars' },
    { bars: 16, label: '16 Bars' },
    { bars: 32, label: '32 Bars (Slow)' },
    { bars: 64, label: '64 Bars (Glacial)' },
  ];

  function slowMoBarsFromSpeed(speedPct) {
    const s = Math.max(0, Math.min(100, Number.isFinite(+speedPct) ? +speedPct : 28));
    /* Exponential curve: 0% (Slow) = 48 bars, 28% (Default) ≈ 16 bars, 50% ≈ 6.9 bars, 100% (Fast) = 1 bar */
    return +(48 * Math.pow(1 / 48, s / 100)).toFixed(2);
  }
  function slowMoSpeedFromBars(bars) {
    const b = Math.max(1, Math.min(48, Number.isFinite(+bars) ? +bars : 16));
    return Math.max(0, Math.min(100, Math.round(100 * (Math.log(48 / b) / Math.log(48)))));
  }

  const SLOW_MO_PRESETS = HX.DJ_SLOW_MO_PRESETS = {
    dream_drift: {
      id: 'dream_drift',
      label: 'Dream Drift',
      modes: { reverb_mode: 'hall', delay_mode: 'pingpong', delay_div: '3/16', pump_rate: '1/4', sat_mode: 'tape', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.85, reverb_mix: 0.70, delay_mix: 0.65, washout: 0.78, saturation: 0.60, pump_depth: 0.50 },
      knobs: {
        filter_pos:  { lo: -0.78, hi: 0.68, mul: 1.35, mul2: 2.85, phase: 0.0 },
        reverb_mix:  { lo: 0.14,  hi: 0.84, mul: 1.50, mul2: 2.95, phase: 1.7 },
        delay_mix:   { lo: 0.10,  hi: 0.80, mul: 1.25, mul2: 2.45, phase: 3.1 },
        washout:     { lo: 0.00,  hi: 0.72, mul: 2.40, mul2: 4.20, phase: 4.6, skew: 1.85 },
        saturation:  { lo: 0.08,  hi: 0.56, mul: 2.10, mul2: 3.60, phase: 1.1 },
        pump_depth:  { lo: 0.14,  hi: 0.52, mul: 3.20, mul2: 5.50, phase: 2.6 },
      },
    },
    velvet_tide: {
      id: 'velvet_tide',
      label: 'Velvet Tide',
      modes: { reverb_mode: 'plate', delay_mode: 'tape', delay_div: '1/4', pump_rate: '1/4', sat_mode: 'tape', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.80, reverb_mix: 0.68, delay_mix: 0.64, saturation: 0.70, width_mod: 0.75, pump_depth: 0.50 },
      knobs: {
        filter_pos:  { lo: -0.82, hi: 0.56, mul: 1.15, mul2: 2.50, phase: 0.3 },
        reverb_mix:  { lo: 0.14,  hi: 0.82, mul: 1.30, mul2: 2.45, phase: 2.1 },
        delay_mix:   { lo: 0.10,  hi: 0.76, mul: 1.60, mul2: 2.75, phase: 3.4 },
        saturation:  { lo: 0.14,  hi: 0.68, mul: 1.85, mul2: 3.20, phase: 1.5 },
        width_mod:   { lo: 0.14,  hi: 0.82, mul: 2.00, mul2: 3.40, phase: 0.7 },
      },
    },
    gentle_pulse: {
      id: 'gentle_pulse',
      label: 'Gentle Pulse',
      modes: { reverb_mode: 'plate', delay_mode: 'pingpong', delay_div: '3/16', pump_rate: '1/4', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.82, pump_depth: 0.50, reverb_mix: 0.66, delay_mix: 0.64, phaser_mix: 0.58 },
      knobs: {
        filter_pos:  { lo: -0.74, hi: 0.64, mul: 1.20, mul2: 2.40, phase: 0.0 },
        pump_depth:  { lo: 0.18,  hi: 0.68, mul: 2.40, mul2: 4.10, phase: 0.5 },
        reverb_mix:  { lo: 0.12,  hi: 0.78, mul: 1.75, mul2: 2.95, phase: 1.8 },
        delay_mix:   { lo: 0.10,  hi: 0.76, mul: 1.30, mul2: 2.35, phase: 3.0 },
        phaser_mix:  { lo: 0.08,  hi: 0.72, mul: 1.85, mul2: 3.10, phase: 2.2 },
      },
    },
    cosmic_shimmer: {
      id: 'cosmic_shimmer',
      label: 'Cosmic Shimmer',
      modes: { reverb_mode: 'shimmer', delay_mode: 'shimmer', delay_div: '1/2', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.78, reverb_mix: 0.82, reverb_size: 0.90, washout: 0.82, width_mod: 0.80, pump_depth: 0.50 },
      knobs: {
        filter_pos:  { lo: -0.76, hi: 0.72, mul: 1.45, mul2: 2.95, phase: 0.5 },
        reverb_mix:  { lo: 0.18,  hi: 0.88, mul: 1.00, mul2: 2.40, phase: 0.0 },
        reverb_size: { lo: 0.66,  hi: 0.91, mul: 1.90, mul2: 3.45, phase: 1.4 },
        washout:     { lo: 0.04,  hi: 0.78, mul: 2.15, mul2: 3.85, phase: 3.8, skew: 1.65 },
        width_mod:   { lo: 0.20,  hi: 0.86, mul: 1.30, mul2: 2.45, phase: 1.9 },
      },
    },
    dub_currents: {
      id: 'dub_currents',
      label: 'Dub Currents',
      modes: { reverb_mode: 'hall', delay_mode: 'dub', delay_div: '3/16', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.84, filter_res: 0.74, delay_mix: 0.76, delay_fb: 0.80, reverb_mix: 0.70, pump_depth: 0.50 },
      knobs: {
        filter_pos:  { lo: -0.84, hi: 0.68, mul: 1.15, mul2: 2.55, phase: 0.2 },
        filter_res:  { lo: 0.14,  hi: 0.68, mul: 1.60, mul2: 2.85, phase: 1.5 },
        delay_mix:   { lo: 0.14,  hi: 0.85, mul: 1.05, mul2: 1.95, phase: 0.0 },
        delay_fb:    { lo: 0.34,  hi: 0.75, mul: 1.65, mul2: 3.00, phase: 2.0 },
        reverb_mix:  { lo: 0.12,  hi: 0.80, mul: 1.80, mul2: 3.15, phase: 1.1 },
      },
    },
    subtle_breathe: {
      id: 'subtle_breathe',
      label: 'Subtle Breathe',
      modes: { reverb_mode: 'hall', delay_mode: 'tape', delay_div: '3/16', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.75, reverb_mix: 0.60, delay_mix: 0.58, pump_depth: 0.50 },
      knobs: {
        filter_pos:  { lo: -0.42, hi: 0.34, mul: 1.40, mul2: 2.80, phase: 0.0 },
        reverb_mix:  { lo: 0.08,  hi: 0.46, mul: 1.65, mul2: 3.10, phase: 1.3 },
        delay_mix:   { lo: 0.06,  hi: 0.42, mul: 1.30, mul2: 2.35, phase: 2.6 },
        pump_depth:  { lo: 0.08,  hi: 0.40, mul: 3.40, mul2: 5.80, phase: 3.2 },
      },
    },
    genre_dubstep_auto: {
      id: 'genre_dubstep_auto',
      label: '⚡ Dubstep Rhythmic Auto',
      modes: { filter_mode: 'vowel', drift_bars: 0.125, reverb_mode: 'plate', delay_mode: 'dub', delay_div: '3/16', pump_rate: '1/2', sat_mode: 'tube', dist_mode: 'fold', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.80, filter_drift: 0.86, distortion: 0.46, delay_mix: 0.56, pump_depth: 0.54 },
      knobs: {
        filter_drift: { lo: 0.24, hi: 0.84, mul: 1.0, mul2: 2.0, phase: 0.0 },
        filter_pos:   { lo: -0.44, hi: 0.14, mul: 1.0, mul2: 2.0, phase: 0.35 },
        distortion:   { lo: 0.14, hi: 0.38, mul: 1.2, mul2: 2.2, phase: 0.20 },
        pump_depth:   { lo: 0.24, hi: 0.52, mul: 1.0, mul2: 2.0, phase: 0.10 },
        phaser_mix:   { lo: 0.14, hi: 0.46, mul: 1.5, mul2: 2.8, phase: 1.20 },
        delay_mix:    { lo: 0.08, hi: 0.32, mul: 2.0, mul2: 3.5, phase: 2.40 },
      },
    },
    genre_house_auto: {
      id: 'genre_house_auto',
      label: 'House Club Sweep',
      modes: { reverb_mode: 'plate', delay_mode: 'pingpong', delay_div: '3/16', pump_rate: '1/4', sat_mode: 'tape', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.82, reverb_mix: 0.65, delay_mix: 0.62, pump_depth: 0.58 },
      knobs: {
        filter_pos: { lo: -0.48, hi: 0.44, mul: 1.25, mul2: 2.5, phase: 0.0 },
        reverb_mix: { lo: 0.14,  hi: 0.52, mul: 1.6,  mul2: 3.1, phase: 1.5 },
        delay_mix:  { lo: 0.12,  hi: 0.46, mul: 1.4,  mul2: 2.6, phase: 2.8 },
        phaser_mix: { lo: 0.06,  hi: 0.38, mul: 1.9,  mul2: 3.4, phase: 0.9 },
        pump_depth: { lo: 0.38,  hi: 0.68, mul: 2.6,  mul2: 4.2, phase: 0.4 },
      },
    },
    genre_trance_auto: {
      id: 'genre_trance_auto',
      label: 'Trance Euphoric Lift',
      modes: { reverb_mode: 'shimmer', delay_mode: 'pingpong', delay_div: '3/16', pump_rate: '1/4', gate_rate: '1/16', gate_pattern: 'trance', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.84, reverb_mix: 0.80, delay_mix: 0.72, gate_depth: 0.76, washout: 0.82 },
      knobs: {
        filter_pos: { lo: -0.52, hi: 0.58, mul: 1.2, mul2: 2.4, phase: 0.0 },
        washout:    { lo: 0.04,  hi: 0.66, mul: 2.2, mul2: 4.0, phase: 3.6, skew: 1.75 },
        reverb_mix: { lo: 0.24,  hi: 0.74, mul: 1.4, mul2: 2.8, phase: 1.2 },
        delay_mix:  { lo: 0.18,  hi: 0.62, mul: 1.3, mul2: 2.5, phase: 2.4 },
        gate_depth: { lo: 0.18,  hi: 0.68, mul: 1.5, mul2: 2.9, phase: 0.7 },
        width_mod:  { lo: 0.30,  hi: 0.80, mul: 1.7, mul2: 3.2, phase: 1.9 },
      },
    },
    genre_dnb_auto: {
      id: 'genre_dnb_auto',
      label: 'DnB Liquid-Neuro Motion',
      modes: { reverb_mode: 'shimmer', delay_mode: 'stereo', delay_div: '1/8', pump_rate: '1/8', phaser_stages: 8, sat_mode: 'tube', dist_mode: 'hard', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.85, phaser_mix: 0.72, distortion: 0.55, reverb_mix: 0.66 },
      knobs: {
        filter_pos: { lo: -0.36, hi: 0.48, mul: 1.0, mul2: 2.1, phase: 0.0 },
        phaser_mix: { lo: 0.14,  hi: 0.66, mul: 1.1, mul2: 2.2, phase: 0.5 },
        filter_res: { lo: 0.24,  hi: 0.68, mul: 1.2, mul2: 2.4, phase: 1.1 },
        delay_mix:  { lo: 0.08,  hi: 0.40, mul: 1.6, mul2: 3.0, phase: 2.2 },
        distortion: { lo: 0.14,  hi: 0.46, mul: 1.8, mul2: 3.2, phase: 1.6 },
      },
    },
    genre_trap_auto: {
      id: 'genre_trap_auto',
      label: 'Trap 808 Dark Chop',
      modes: { reverb_mode: 'hall', delay_mode: 'pingpong', delay_div: '1/8T', pump_rate: '1/2', gate_rate: '1/16', gate_pattern: 'chop', sat_mode: 'tube', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.82, reverb_mix: 0.74, delay_mix: 0.72, gate_depth: 0.68 },
      knobs: {
        filter_pos: { lo: -0.58, hi: 0.24, mul: 1.4, mul2: 2.8, phase: 0.2 },
        reverb_mix: { lo: 0.22,  hi: 0.68, mul: 1.7, mul2: 3.2, phase: 1.4 },
        delay_mix:  { lo: 0.12,  hi: 0.58, mul: 1.2, mul2: 2.3, phase: 0.0 },
        gate_depth: { lo: 0.06,  hi: 0.54, mul: 1.0, mul2: 2.0, phase: 0.8 },
        washout:    { lo: 0.04,  hi: 0.52, mul: 2.5, mul2: 4.4, phase: 3.2, skew: 1.8 },
      },
    },
    genre_synthwave_auto: {
      id: 'genre_synthwave_auto',
      label: 'Synthwave 80s Drift',
      modes: { reverb_mode: 'plate', delay_mode: 'tape', delay_div: '1/4', phaser_stages: 4, pump_rate: '1/4', sat_mode: 'tape', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.78, reverb_mix: 0.72, delay_mix: 0.68, phaser_mix: 0.66, width_mod: 0.80 },
      knobs: {
        filter_pos: { lo: -0.44, hi: 0.36, mul: 1.35, mul2: 2.7, phase: 0.0 },
        phaser_mix: { lo: 0.16,  hi: 0.58, mul: 1.5,  mul2: 2.9, phase: 1.1 },
        reverb_mix: { lo: 0.24,  hi: 0.62, mul: 1.6,  mul2: 3.1, phase: 2.0 },
        delay_mix:  { lo: 0.16,  hi: 0.50, mul: 1.4,  mul2: 2.6, phase: 3.0 },
        width_mod:  { lo: 0.34,  hi: 0.76, mul: 1.8,  mul2: 3.4, phase: 0.6 },
      },
    },
    genre_lofi_auto: {
      id: 'genre_lofi_auto',
      label: 'Lo-Fi Tape Sway',
      modes: { reverb_mode: 'plate', delay_mode: 'tape', delay_div: '1/4', phaser_stages: 2, sat_mode: 'tape', dist_mode: 'tape_crunch', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.76, saturation: 0.75, reverb_mix: 0.62, delay_mix: 0.58 },
      knobs: {
        filter_pos: { lo: -0.52, hi: -0.06, mul: 1.6, mul2: 3.2, phase: 0.3 },
        saturation: { lo: 0.38,  hi: 0.72,  mul: 1.9, mul2: 3.6, phase: 1.2 },
        phaser_mix: { lo: 0.06,  hi: 0.32,  mul: 2.1, mul2: 3.8, phase: 2.3 },
        reverb_mix: { lo: 0.16,  hi: 0.44,  mul: 1.8, mul2: 3.4, phase: 0.8 },
      },
    },
    genre_ambient_auto: {
      id: 'genre_ambient_auto',
      label: 'Ambient Shimmer Halo',
      modes: { reverb_mode: 'shimmer', delay_mode: 'shimmer', delay_div: '1/2', phaser_stages: 4, sat_mode: 'warm', pump_drums_dry: true, pump_auto_beat: true },
      wet: { filter_pos: 0.72, reverb_mix: 0.86, reverb_size: 0.94, delay_mix: 0.76, washout: 0.84, width_mod: 0.86 },
      knobs: {
        reverb_mix:  { lo: 0.42, hi: 0.86, mul: 1.1, mul2: 2.3, phase: 0.0 },
        reverb_size: { lo: 0.78, hi: 0.96, mul: 1.8, mul2: 3.4, phase: 1.3 },
        washout:     { lo: 0.16, hi: 0.72, mul: 2.0, mul2: 3.8, phase: 2.9, skew: 1.5 },
        delay_mix:   { lo: 0.24, hi: 0.66, mul: 1.4, mul2: 2.7, phase: 1.8 },
        width_mod:   { lo: 0.46, hi: 0.88, mul: 1.5, mul2: 3.0, phase: 0.7 },
        filter_pos:  { lo: -0.44, hi: 0.48, mul: 1.6, mul2: 3.1, phase: 2.2 },
      },
    },
  };

  const SLOW_MO_FALLBACK_SPECS = {
    filter_pos:   { lo: -0.78, hi: 0.68, mul: 1.35, mul2: 2.8,  phase: 0.0 },
    filter_res:   { lo: 0.10,  hi: 0.64, mul: 1.6,  mul2: 3.0,  phase: 0.7 },
    filter_drift: { lo: 0.08,  hi: 0.72, mul: 1.9,  mul2: 3.3,  phase: 1.4 },
    washout:      { lo: 0.00,  hi: 0.72, mul: 2.3,  mul2: 4.0,  phase: 2.1, skew: 1.8 },
    reverb_mix:   { lo: 0.12,  hi: 0.82, mul: 1.4,  mul2: 2.7,  phase: 1.6 },
    reverb_size:  { lo: 0.56,  hi: 0.90, mul: 2.0,  mul2: 3.5,  phase: 2.3 },
    delay_mix:    { lo: 0.10,  hi: 0.78, mul: 1.25, mul2: 2.4,  phase: 3.0 },
    delay_fb:     { lo: 0.32,  hi: 0.74, mul: 1.65, mul2: 3.0,  phase: 0.4 },
    phaser_mix:   { lo: 0.08,  hi: 0.74, mul: 1.75, mul2: 2.9,  phase: 3.7 },
    width_mod:    { lo: 0.14,  hi: 0.82, mul: 1.45, mul2: 2.9,  phase: 1.1 },
    pump_depth:   { lo: 0.12,  hi: 0.52, mul: 3.2,  mul2: 5.5,  phase: 2.7 },
    saturation:   { lo: 0.08,  hi: 0.58, mul: 2.0,  mul2: 3.5,  phase: 0.9 },
    distortion:   { lo: 0.04,  hi: 0.52, mul: 2.2,  mul2: 3.4,  phase: 2.9 },
    gate_depth:   { lo: 0.08,  hi: 0.62, mul: 1.5,  mul2: 2.5,  phase: 3.3 },
  };

  function defaultSlowMoKnobs(presetId) {
    const p = SLOW_MO_PRESETS[presetId] || SLOW_MO_PRESETS.dream_drift;
    const out = {};
    KNOBS.forEach((k) => {
      out[k.id] = !!(p && p.knobs && p.knobs[k.id]);
    });
    return out;
  }

  const ISO_FADERS = [
    { id: 'iso_low',      label: 'Low',     min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'low',  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'iso_mid',      label: 'Mid',     min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'mid',  fmt: v => `${Math.round(v * 100)}%` },
    { id: 'iso_high',     label: 'High',    min: 0,  max: 2,   step: 0.01, def: 1.0,   kill: 'high', fmt: v => `${Math.round(v * 100)}%` },
    { id: 'keep_lows_hz', label: 'Sub Hz',  min: 60, max: 300, step: 1,    def: 120,   kill: null,   fmt: v => `${Math.round(v)}Hz` },
  ];

  const ALL_PARAMS = [...KNOBS, ...MASTER_FADERS, ...ISO_FADERS];
  const KNOB_BY_ID = new Map(KNOBS.map((k) => [k.id, k]));

  const PADS = [
    { id: 'roll_4',    label: 'Roll 1/4',    key: '1' },
    { id: 'roll_8',    label: 'Roll 1/8',    key: '2' },
    { id: 'roll_16',   label: 'Roll 1/16',   key: '3' },
    { id: 'roll_32',   label: 'Roll 1/32',   key: '4' },
    { id: 'brake',     label: 'Vinyl Brake', key: '5' },
    { id: 'backspin',  label: 'Backspin',    key: '6' },
    { id: 'echo_out',  label: 'Echo Out',    key: '7' },
    { id: 'riser',     label: 'Riser',       key: '8' },
  ];
  const PAD_BY_KEY = new Map(PADS.map((p) => [p.key, p]));

  function loadMidiMap() {
    try { const raw = localStorage.getItem('hx_dj_midimap'); return raw ? JSON.parse(raw) : {}; } catch (e) { return {}; }
  }
  function saveMidiMap() {
    try { localStorage.setItem('hx_dj_midimap', JSON.stringify(state.midiMap)); } catch (e) {}
  }
  function loadMacroMap() {
    try { const raw = localStorage.getItem('hx_dj_macromap'); return raw ? JSON.parse(raw) : {}; } catch (e) { return {}; }
  }
  function saveMacroMap() {
    try { localStorage.setItem('hx_dj_macromap', JSON.stringify(state.macroMap)); } catch (e) {}
  }
  function loadCustomLabels() {
    try { const raw = localStorage.getItem('hx_dj_knob_labels'); return raw ? JSON.parse(raw) : {}; } catch (e) { return {}; }
  }
  function saveCustomLabels() {
    try { localStorage.setItem('hx_dj_knob_labels', JSON.stringify(state.customLabels)); } catch (e) {}
  }

  const state = HX.djState = {
    bus: 'master',
    preset: 'clean_flat',
    theme: 'studio', // 'studio' | 'club' | 'analog' | 'neon' | 'retro'
    peek: 'arrange', // 'arrange' | 'session' | 'player' | 'off'
    playerTab: 'in_session', // 'in_session' | 'songs' | 'files'
    playerCat: 'all',        // 'all' | 'proj' | 'samples' | 'clips' | 'drums' | 'sounds' | 'user'
    playerQuery: '',
    soloSwitch: false,       // when true, Play on a session track solos exclusively & jumps to its start beat
    trance: 0.0,
    mix: 1.0,
    iso_low: 1.0, iso_mid: 1.0, iso_high: 1.0,
    keep_lows_hz: 120,
    keep_lows: true, // the engine's fixed 120 Hz Keep Lows (Lua index 16); keep_lows_hz is the offline isolator's variable crossover
    kill_low: false, kill_mid: false, kill_high: false,
    filter_pos: 0.0, filter_mix: 0.85, filter_mode: 'lp_hp', filter_res: 0.0, filter_drift: 0.0, drift_bars: 16,
    washout: 0.0, reverb_mix: 0.0, reverb_size: 0.7,
    delay_mix: 0.0, delay_fb: 0.45, delay_mode: 'pingpong', delay_div: '3/16', delayDrumsOnly: false,
    reverb_mode: 'hall', phaser_stages: 4, pump_rate: '1/4', sat_mode: 'tape', dist_mode: 'soft',
    phaser_mix: 0.0, width_mod: 0.0, _forceMonoWidth: false,
    pump_depth: 0.0, pump_mix: 1.0, pump_shift_beat: false, pump_drums_dry: false, pump_auto_beat: false,
    warmth: 0.0,
    saturation: 0.0, distortion: 0.0,
    gate_depth: 0.0, gate_rate: '1/16', gate_pattern: 'trance',
    knobWet: defaultKnobWet('clean_flat'),
    showCustomMacros: false,
    macro_1: 0.0, macro_2: 0.0, macro_3: 0.0, macro_4: 0.0,
    macro_5: 0.0, macro_6: 0.0, macro_7: 0.0, macro_8: 0.0,
    macro_9: 0.0, macro_10: 0.0, macro_11: 0.0, macro_12: 0.0,
    macro_13: 0.0, macro_14: 0.0, macro_15: 0.0, macro_16: 0.0,
    knobPresets: {},
    _userTouchedKnobs: {},
    latch: false,
    activePads: {},
    midiLearn: false,
    learningParam: null,
    midiMap: loadMidiMap(), // "ch:cc" -> paramId (persisted in localStorage)
    mapMode: false,         // Device Parameter Macro Mapping mode
    mappingKnob: null,      // knobId currently armed for clicking a parameter in Device View
    macroMap: loadMacroMap(), // knobId -> [{ trackId, devIdx, devName, paramIdx, paramName, minPct, maxPct }]
    customLabels: loadCustomLabels(), // knobId -> custom display name
    knobEnabled: {},        // knobId -> boolean (default true; false bypasses knob without losing its value)
    slowMo: false,          // Slow-Mo gentle tempo-synced multi-knob evolution mode
    slowMoPreset: 'dream_drift',
    slowMoSpeed: 28,        // Slow <-> Fast slider (0..100; default 28 ≈ 16 bars slow evolution)
    slowMoBars: 16,
    effectLoad: 75,         // Minimal <-> Maximum CPU load slider (0..100 -> 4 mainstays up to all 13 FX)
    slowMoKnobs: defaultSlowMoKnobs('dream_drift'), // knobId -> boolean (Auto toggle in Slow-Mo mode)
    slowMoKnobSpeeds: {},   // knobId -> speed multiplier (0.25x..4.0x, default 1.0)
    knobLimits: {},         // knobId -> { min, max } allowed turn & auto range in param units
    knobAutoStyle: {},      // knobId -> 'smooth' | 'rhythmic' (Hypnotizer downbeat 1/1 -> upbeat surge)
    rhythmicLastUpbeat: 0.90,
    rhythmicRest: 0.22,
    rhythmicReturn: '1&3',  // '1&3' | '1'
    rackMode: 'dj',         // 'dj' | 'dubstep' | 'genre' (integrated mode switcher inside DJ Mode)
    genreId: null,          // active genre id while rackMode is 'genre'
    djEnabled: false,       // Default OFF when importing songs — user clicks DJ: ON to engage Entrancer FX
    _slowMoBias: {},
    dropArmed: false,
    connected: false, // true while a real HypnoMix Entrancer plug-in on the bus takes the knobs (see attach)
  };
  let _activeGestureControl = null;
  let _lastUserInputAt = 0;
  let _lastSlowMoTickAt = 0;
  let _xfadeOverride = null;
  let _xfadeRafId = null;
  let _dialSyncFns = {};

  function getKnobWet(knobId, stObj) {
    const src = stObj || state;
    if (knobId === 'filter_pos') return Math.max(0, Math.min(1, Number.isFinite(+src.filter_mix) ? +src.filter_mix : 0.85));
    if (knobId === 'pump_depth') return Math.max(0, Math.min(1, Number.isFinite(+src.pump_mix) ? +src.pump_mix : 1.0));
    const map = src.knobWet || state.knobWet || {};
    const v = map[knobId];
    return Math.max(0, Math.min(1, Number.isFinite(+v) ? +v : recommendedWetForKnob(knobId, src.preset)));
  }

  function setKnobWet(knobId, wetVal, markTouched) {
    const clamped = +(Math.max(0, Math.min(1, Number.isFinite(+wetVal) ? +wetVal : 1.0))).toFixed(2);
    if (!state.knobWet) state.knobWet = defaultKnobWet(state.preset);
    state.knobWet[knobId] = clamped;
    if (knobId === 'filter_pos') state.filter_mix = clamped;
    if (knobId === 'pump_depth') state.pump_mix = clamped;
    if (markTouched) {
      if (!state._userTouchedKnobs) state._userTouchedKnobs = {};
      state._userTouchedKnobs['wet:' + knobId] = true;
      if (knobId === 'filter_pos') state._userTouchedKnobs.filter_mix = true;
      if (knobId === 'pump_depth') state._userTouchedKnobs.pump_mix = true;
    }
    return clamped;
  }
  HX.djGetKnobWet = getKnobWet;
  HX.djSetKnobWet = (kid, val) => { const w = setKnobWet(kid, val, true); render(); pushState(); return w; };

  function maxActiveEffectsForLoad(loadPct) {
    const p = Math.max(0, Math.min(100, Number.isFinite(+loadPct) ? +loadPct : 75));
    return Math.max(4, Math.min(14, Math.round(4 + (p / 100) * 10)));
  }
  HX.djMaxActiveEffectsForLoad = maxActiveEffectsForLoad;

  function isEffectActivelyEngaged(knobId, src) {
    if (!EFFECT_PRIORITY_RANK[knobId]) return false;
    if (!isKnobEnabled(knobId, src)) return false;
    const autoOn = !!(src.slowMo && src.slowMoKnobs && src.slowMoKnobs[knobId]);
    if (autoOn) return true;
    if (knobId === 'filter_pos') return Math.abs(+src.filter_pos || 0) > 0.005;
    if (knobId === 'reverb_size') return Math.abs((+src.reverb_size || 0.70) - 0.70) > 0.01 && (+src.reverb_mix || 0) > 0.005;
    if (knobId === 'delay_fb') return Math.abs((+src.delay_fb || 0.45) - 0.45) > 0.01 && (+src.delay_mix || 0) > 0.005;
    return (+src[knobId] || 0) > 0.005;
  }

  function activeLoadShedSet(stObj) {
    const src = stObj || state;
    const maxAct = maxActiveEffectsForLoad(src.effectLoad);
    if (maxAct >= 14) return new Set();
    const engaged = Object.keys(EFFECT_PRIORITY_RANK)
      .filter((kid) => isEffectActivelyEngaged(kid, src))
      .sort((a, b) => EFFECT_PRIORITY_RANK[a] - EFFECT_PRIORITY_RANK[b]);
    if (engaged.length <= maxAct) return new Set();
    return new Set(engaged.slice(maxAct));
  }

  function isKnobShedByLoad(knobId, stObj) {
    if (!EFFECT_PRIORITY_RANK[knobId]) return false;
    return activeLoadShedSet(stObj).has(knobId);
  }
  HX.djIsKnobShedByLoad = isKnobShedByLoad;

  function isKnobEnabled(knobId, stObj) {
    const src = stObj || state;
    return !(src.knobEnabled && src.knobEnabled[knobId] === false);
  }
  function bypassValueForKnob(knobId) {
    if (knobId === 'reverb_size') return 0.70;
    if (knobId === 'delay_fb') return 0.0;
    const spec = KNOBS.find((x) => x.id === knobId);
    return spec ? spec.def : 0.0;
  }
  function effectiveParamValue(key, stObj, padOv) {
    const src = stObj || state;
    if (padOv && Object.prototype.hasOwnProperty.call(padOv, key)) return padOv[key];
    if (key === 'washout' && src.dropArmed) return src.washout;
    if (key === 'filter_mix' && (!isKnobEnabled('filter_pos', src) || isKnobShedByLoad('filter_pos', src)) && !(padOv && Object.prototype.hasOwnProperty.call(padOv, 'filter_pos'))) {
      return 0.0;
    }
    if (!isKnobEnabled(key, src) || isKnobShedByLoad(key, src)) return bypassValueForKnob(key);
    const raw = src[key];
    /* Apply per-knob Wet/Dry scaling cleanly (filter_pos uses filter_mix port 28; pump_depth uses pump_mix in pumpToEngine) */
    if (key === 'reverb_size') {
      const w = getKnobWet('reverb_size', src);
      return +(0.10 + ((+raw || 0.70) - 0.10) * w).toFixed(4);
    }
    if (
      key === 'filter_res' || key === 'filter_drift' || key === 'washout'
      || key === 'reverb_mix' || key === 'delay_mix' || key === 'delay_fb'
      || key === 'phaser_mix' || key === 'width_mod'
      || key === 'saturation' || key === 'distortion' || key === 'gate_depth'
      || (typeof key === 'string' && key.startsWith('macro_'))
    ) {
      return +((+raw || 0) * getKnobWet(key, src)).toFixed(4);
    }
    return raw;
  }
  function unscaleWetFromEngine(key, baseVal) {
    if (key === 'reverb_size') {
      const w = getKnobWet('reverb_size');
      return w > 0.01 ? Math.max(0.1, Math.min(1, +(0.10 + (baseVal - 0.10) / w).toFixed(2))) : state.reverb_size;
    }
    if (
      key === 'filter_res' || key === 'filter_drift' || key === 'washout'
      || key === 'reverb_mix' || key === 'delay_mix' || key === 'delay_fb'
      || key === 'phaser_mix' || key === 'width_mod'
      || key === 'saturation' || key === 'distortion' || key === 'gate_depth'
    ) {
      const w = getKnobWet(key);
      return w > 0.01 ? Math.max(0, Math.min(1, +(baseVal / w).toFixed(2))) : state[key];
    }
    return baseVal;
  }
  function syncLoadShedDom(rootEl) {
    const r = rootEl || (typeof document !== 'undefined' && document.getElementById ? document.getElementById('viewDj') : null);
    if (!r || !r.querySelectorAll) return;
    const shed = activeLoadShedSet(state);
    r.querySelectorAll('.dj-knob').forEach((card) => {
      const kid = (card.dataset && card.dataset.learn) || (card.getAttribute && card.getAttribute('data-learn'));
      if (kid && card.classList) card.classList.toggle('knob-shed', shed.has(kid));
    });
  }
  const markUserInput = (paramId, markTouched) => {
    _lastUserInputAt = Date.now();
    if (paramId && markTouched) {
      if (!state._userTouchedKnobs) state._userTouchedKnobs = {};
      state._userTouchedKnobs[paramId] = true;
    }
  };
  const knobLabel = (k) => {
    if (state.customLabels && state.customLabels[k.id]) return state.customLabels[k.id];
    if (k.id === 'pump_depth') return 'Pump ' + (state.pump_rate || '1/4');
    return k.label;
  };

  function ccFor(paramId) {
    for (const [k, v] of Object.entries(state.midiMap)) {
      if (v === paramId) return 'CC' + k.split(':')[1];
    }
    return null;
  }

  /* ── the engine link: DJ Mode drives the real HypnoMix Entrancer Lua plug-in (hypnomix/ardour/lua/hypnomix_entrancer.lua)
     on the chosen bus. The plug-in is found by name + type in plugin_list_available (its uniqueId is the SHA-1 of the
     script, so it changes with every script edit and is never hard-coded), inserted on the bus when missing, and then
     every knob goes to plugin_set_parameter_by_index_value. One owner: while linked, the engine plug-in holds the live
     values (they are read back from it on attach); /api/daw/entrancer only mirrors them for the offline render.
     The 33-param Entrancer drives Filter Wet/Dry, Phaser Stages, Pump Rate, Saturation/Distortion modes, Reverb Mode
     and the 3-Band Isolator & Kills live on the engine (gracefully skipping indices >= paramCount on older instances). */
  const ENTRANCER_NAME = 'HypnoMix Entrancer';
  const TURNAROUND_NAME = 'HypnoMix Turnaround';
  const DELAY_MODES = ['pingpong', 'tape', 'dub', 'stereo', 'slap', 'shimmer'];
  const DELAY_DIVS = ['1/8', '1/8T', '3/16', '1/4', '1/2', '1 bar', '2 bar'];
  const ENGINE_DELAY_MODES = ['pingpong', 'tape', 'dub', 'stereo', 'slap', 'shimmer'];
  const ENGINE_DELAY_DIVS = ['1/8', '3/16', '1/4', '1/8T', '1/2', '1 bar', '2 bar'];
  const ENGINE_REVERB_MODES = ['hall', 'plate', 'shimmer'];
  const ENGINE_PUMP_RATES = ['1/4', '1/8', '1/2'];
  const ENGINE_SAT_MODES = ['tape', 'tube', 'warm'];
  const ENGINE_DIST_MODES = ['soft', 'hard', 'tape_crunch', 'fuzz', 'fold'];
  const ENGINE_GATE_RATES = ['1/4', '1/8', '1/8T', '1/16'];
  const ENGINE_GATE_PATTERNS = ['pulse', 'trance', 'chop'];
  const gateModeToEngine = (srcObj) => {
    const s = (srcObj && typeof srcObj === 'object') ? srcObj : state;
    const ri = ENGINE_GATE_RATES.indexOf(s.gate_rate || '1/16');
    const pi = ENGINE_GATE_PATTERNS.indexOf(s.gate_pattern || 'trance');
    return (pi >= 0 ? pi : 1) * 4 + (ri >= 0 ? ri : 3);
  };
  const gateModeFromEngine = (v) => {
    const iv = Math.max(0, Math.min(11, Math.round(+v || 0)));
    const pi = Math.floor(iv / 4);
    const ri = iv % 4;
    state.gate_pattern = ENGINE_GATE_PATTERNS[pi] || 'trance';
    state.gate_rate = ENGINE_GATE_RATES[ri] || '1/16';
    return iv;
  };
  const distModeToEngine = (v) => {
    if (v === 'soft' || v === 'tube' || v === 'tube_drive') return 0;
    if (v === 'hard' || v === 'overdrive' || v === 'soft_clip') return 1;
    if (v === 'tape_crunch' || v === 'crunch') return 2;
    if (v === 'fuzz' || v === 'velvet_fuzz') return 3;
    if (v === 'fold' || v === 'wavefold') return 4;
    const i = ENGINE_DIST_MODES.indexOf(v);
    return i >= 0 ? i : 0;
  };
  const distModeFromEngine = (v) => ENGINE_DIST_MODES[Math.round(v)] || 'soft';
  const isoToDb = (v) => (v <= 0.001 ? -24.0 : Math.max(-24.0, Math.min(12.0, 20 * Math.log10(v))));
  const dbToIso = (db) => (db <= -23.9 ? 0.0 : Math.max(0, Math.min(2, Math.round(Math.pow(10, db / 20) * 100) / 100)));
  const widthToEngine = (v) => {
    if ((HX.S && HX.S.ui && HX.S.ui.monMono) || state._forceMonoWidth) return 0;
    const clamped = Math.max(0, Math.min(1, +v || 0));
    return +(0.15 + 0.85 * clamped).toFixed(4);
  };
  const widthFromEngine = (v) => {
    const nv = +v || 0;
    if (nv < 0.02) { state._forceMonoWidth = true; return 0; }
    state._forceMonoWidth = false;
    return nv <= 0.1501 ? 0 : Math.max(0, Math.min(1, Math.round(((nv - 0.15) / 0.85) * 100) / 100));
  };
  const pumpToEngine = (v) => {
    const raw = Math.max(0, Math.min(1, +v || 0));
    const pm = Math.max(0, Math.min(1, state.pump_mix ?? 1));
    return +(raw * pm).toFixed(4);
  };
  const pumpFromEngine = (v) => {
    const pm = Math.max(0, Math.min(1, state.pump_mix ?? 1));
    if (pm <= 0.001) return state.pump_depth;
    return Math.max(0, Math.min(1, Math.round(((+v || 0) / pm) * 100) / 100));
  };
  const driftBarsToEngine = (v) => {
    const b = Math.max(0.0625, Math.min(64, +v || 16));
    const off = state.filter_mode === 'wah' ? 100 : (state.filter_mode === 'vowel' ? 200 : 0);
    return +(off + b).toFixed(4);
  };
  const driftBarsFromEngine = (v) => {
    const raw = Math.max(0.0625, +v || 16);
    if (raw >= 199.5) { state.filter_mode = 'vowel'; return +(Math.max(0.0625, raw - 200)).toFixed(4); }
    if (raw >= 99.5)  { state.filter_mode = 'wah';   return +(Math.max(0.0625, raw - 100)).toFixed(4); }
    state.filter_mode = 'lp_hp';
    return +raw.toFixed(4);
  };
  /* djState key → [Lua parameter index, to engine value, from engine value] (0..32; 18 = fallback tempo) */
  const ENGINE_MAP = [
    ['trance', 0], ['filter_pos', 1], ['filter_res', 2], ['filter_drift', 3],
    ['drift_bars', 4, driftBarsToEngine, driftBarsFromEngine],
    ['reverb_mix', 5], ['reverb_size', 6], ['delay_mix', 7],
    ['delay_mode', 8,
      (v) => {
        const i = ENGINE_DELAY_MODES.indexOf(v);
        const base = i >= 0 ? i : 0;
        return state.delayDrumsOnly ? (base + 6) : base;
      },
      (v) => {
        const iv = Math.max(0, Math.round(+v || 0));
        state.delayDrumsOnly = iv >= 6;
        return ENGINE_DELAY_MODES[iv % 6] || 'pingpong';
      }],
    ['delay_div', 9,
      (v) => {
        if (v === '2/1') return 6;
        const i = ENGINE_DELAY_DIVS.indexOf(v);
        return i >= 0 ? i : 1;
      },
      (v) => ENGINE_DELAY_DIVS[Math.round(v)] || '3/16'],
    ['delay_fb', 10], ['phaser_mix', 11],
    ['width_mod', 12, widthToEngine, widthFromEngine],
    ['pump_depth', 13, pumpToEngine, pumpFromEngine],
    ['warmth', 14], ['washout', 15],
    ['keep_lows', 16, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['mix', 17],
    ['saturation', 19],
    ['distortion', 20],
    ['reverb_mode', 21, (v) => { const i = ENGINE_REVERB_MODES.indexOf(v); return i >= 0 ? i : 0; }, (v) => ENGINE_REVERB_MODES[Math.round(v)] || 'hall'],
    ['iso_low', 22, isoToDb, dbToIso],
    ['iso_mid', 23, isoToDb, dbToIso],
    ['iso_high', 24, isoToDb, dbToIso],
    ['kill_low', 25, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['kill_mid', 26, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['kill_high', 27, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['filter_mix', 28],
    ['phaser_stages', 29, (v) => Math.max(2, Math.min(8, Math.round(v))), (v) => Math.max(2, Math.min(8, Math.round(v)))],
    ['pump_rate', 30, (v) => { const i = ENGINE_PUMP_RATES.indexOf(v); return i >= 0 ? i : 0; }, (v) => ENGINE_PUMP_RATES[Math.round(v)] || '1/4'],
    ['sat_mode', 31, (v) => { const i = ENGINE_SAT_MODES.indexOf(v); return i >= 0 ? i : 0; }, (v) => ENGINE_SAT_MODES[Math.round(v)] || 'tape'],
    ['dist_mode', 32, distModeToEngine, distModeFromEngine],
    ['pump_shift_beat', 33, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['pump_drums_dry', 34, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['pump_auto_beat', 35, (v) => (v ? 1 : 0), (v) => v >= 0.5],
    ['gate_depth', 36],
    ['gate_mode', 37, () => gateModeToEngine(state), gateModeFromEngine],
  ];
  const BUS_NAMES = { master: 'Master', drums: 'Drums Group', music: 'Music Group', vocals: 'Vocals Group' };
  const BUS_MATCH = { drums: /drum|perc|beat|kit/i, music: /music|inst|band|keys|synth|guitar/i, vocals: /vox|vocal|voice/i };
  const link = HX.djEngine = {
    trackId: null, pluginIndex: null, pluginId: null, uniqueId: null, paramCount: null,
    sent: {}, companions: {}, availPlugins: null, busy: null, reason: '',
  };

  const mcpOn = () => !!(HX.mcp && HX.mcp.connected);
  /* the app's real globals: HX.S (store.js: session, ui) and HX.T (transport.js: playing) */
  const sess = () => (HX.S && HX.S.session) || null;
  const tempo = () => (sess() && (HX.grid && HX.grid.playedTempo ? HX.grid.playedTempo() : sess().tempo)) || 124;
  /* HX.pos() counts quarter notes: one bar is num × 4/den of them (6/8 → 3) */
  const barBeats = () => { const g = sess() && sess().sig; return g && g[0] && g[1] ? g[0] * (4 / g[1]) : 4; };
  const mcpHas = (n) => mcpOn() && HX.mcp.has(n);

  /* Open-source LV2 companion plugins mounted BEFORE Master Limiter when explicitly selected on Reverb Mix, Distortion, or Saturation */
  const COMPANION_SPECS = {
    dragonfly_hall: {
      label: 'Dragonfly Hall Reverb',
      matchAvail: (p) => p && (p.uniqueId === 'https://github.com/michaelwillis/dragonfly-reverb' || /^dragonfly\s+hall/i.test(p.name || '')),
      matchChain: (p) => p && (p.uniqueId === 'https://github.com/michaelwillis/dragonfly-reverb' || /^dragonfly\s+hall/i.test(p.displayName || p.name || '')),
    },
    dragonfly_plate: {
      label: 'Dragonfly Plate Reverb',
      matchAvail: (p) => p && (p.uniqueId === 'urn:dragonfly:plate' || /^dragonfly\s+plate/i.test(p.name || '')),
      matchChain: (p) => p && (p.uniqueId === 'urn:dragonfly:plate' || /^dragonfly\s+plate/i.test(p.displayName || p.name || '')),
    },
    hx_drive: {
      label: '4x Analog Drive',
      matchAvail: (p) => p && (p.uniqueId === 'urn:hypnomix:drive' || p.pluginId === 'lv2:urn:hypnomix:drive' || /^hypnomix\s+drive$/i.test(p.name || '')),
      matchChain: (p) => p && (p.uniqueId === 'urn:hypnomix:drive' || p.pluginId === 'lv2:urn:hypnomix:drive' || /^hypnomix\s+drive$/i.test(p.displayName || p.name || '')),
    },
    wolf_shaper: {
      label: 'Wolf Shaper',
      matchAvail: (p) => p && (p.uniqueId === 'https://github.com/pdesaulniers/wolf-shaper' || /^wolf\s*shaper$/i.test(p.name || '')),
      matchChain: (p) => p && (p.uniqueId === 'https://github.com/pdesaulniers/wolf-shaper' || /^wolf\s*shaper$/i.test(p.displayName || p.name || '')),
    },
    hx_sat: {
      label: '4x Analog Sat',
      matchAvail: (p) => p && (p.uniqueId === 'urn:hypnomix:saturator' || p.pluginId === 'lv2:urn:hypnomix:saturator' || /^hypnomix\s+saturator$/i.test(p.name || '')),
      matchChain: (p) => p && (p.uniqueId === 'urn:hypnomix:saturator' || p.pluginId === 'lv2:urn:hypnomix:saturator' || /^hypnomix\s+saturator$/i.test(p.displayName || p.name || '')),
    },
  };

  function findAvailCompanion(compKey) {
    const spec = COMPANION_SPECS[compKey];
    if (!spec) return null;
    const list = link.availPlugins || (HX.liveEngine && HX.liveEngine.plugins) || [];
    return list.find((p) => spec.matchAvail(p) && String(p.type || '').toLowerCase() === 'lv2')
      || list.find((p) => spec.matchAvail(p))
      || null;
  }

  /* Zero-latency internal Lua DSP defaults so opening DJ Mode never auto-mounts external LV2 companions onto Master */
  function defaultKnobPresets() {
    return {
      filter_pos: state.filter_mode === 'wah' ? 'wah_bp' : (state.filter_mode === 'vowel' ? 'vowel_talk' : 'deep_kill'),
      filter_res: 'warm_vocal',
      filter_drift: 'hypnosis_16',
      washout: 'clean_riser',
      reverb_mix: state.reverb_mode === 'shimmer' ? 'shimmer_halo' : (state.reverb_mode === 'plate' ? 'studio_plate' : 'mod_hall'),
      reverb_size: 'arena_hall',
      delay_mix: 'pp_3_16',
      delay_fb: 'groove_rep',
      phaser_mix: 'classic_4',
      width_mod: 'natural_15',
      pump_depth: 'house_1_4',
      saturation: 'tape_warm',
      distortion: 'tube_drive',
      gate_depth: 'trance_1_16',
    };
  }
  state.knobPresets = defaultKnobPresets();

  function activeCompanionForKnob(knobId) {
    const kp = state.knobPresets && state.knobPresets[knobId];
    if (knobId === 'reverb_mix') {
      if (state.reverb_mode === 'shimmer' && kp !== 'os_dragonfly_hall' && kp !== 'os_dragonfly_plate') return null;
      if (kp === 'os_dragonfly_hall') return 'dragonfly_hall';
      if (kp === 'os_dragonfly_plate') return 'dragonfly_plate';
      return null;
    }
    if (knobId === 'distortion') {
      if (kp === 'os_hx_drive' || kp === 'os_hx_fuzz') return 'hx_drive';
      if (kp === 'os_wolf_shaper') return 'wolf_shaper';
      return null;
    }
    if (knobId === 'saturation') {
      if (kp === 'os_hx_sat') return 'hx_sat';
      return null;
    }
    return null;
  }

  function isCompanionMountedActive(knobId) {
    if (!state.connected || link.trackId == null) return false;
    const ck = activeCompanionForKnob(knobId);
    return !!(ck && link.companions && link.companions[ck] && link.companions[ck].pluginIndex != null);
  }

  /* Master limiter / mastering chain guard — ensures DJ & performance rack FX NEVER sit after a limiter/mastering processor */
  function isMasterEndLimiter(plugInfo) {
    const nm = String((plugInfo && (plugInfo.displayName || plugInfo.name)) || '').trim();
    const uid = String((plugInfo && (plugInfo.uniqueId || plugInfo.pluginId)) || '').trim();
    if (/urn:hypnomix:limiter\b/i.test(uid)) return true;
    return /\b(limiter|maximizer|maximiser|finalizer|master_me|matmlimo|brickwall)\b/i.test(nm)
      || (/^oz/i.test(nm) && /\b\d+\b/.test(nm));
  }
  HX.djIsMasterEndLimiter = isMasterEndLimiter;

  function isDjRackPlugin(plugInfo) {
    if (!plugInfo) return false;
    const nm = String(plugInfo.displayName || plugInfo.name || '').trim();
    const uid = String(plugInfo.uniqueId || plugInfo.pluginId || '').trim();
    if (nm === ENTRANCER_NAME || nm === TURNAROUND_NAME) return true;
    if (/^dragonfly\b/i.test(nm) || /dragonfly/i.test(uid)) return true;
    if (/^hypnomix\s+(drive|saturator)\b/i.test(nm) || /urn:hypnomix:(drive|saturator)\b/i.test(uid)) return true;
    if (/^wolf\s*shaper\b/i.test(nm) || /wolf-shaper/i.test(uid)) return true;
    return false;
  }

  function refreshCachedIndicesFromChain(trackId, plugins) {
    if (!Array.isArray(plugins) || trackId !== link.trackId) return;
    const ent = plugins.filter((x) => (x.displayName || x.name) === ENTRANCER_NAME || x.name === ENTRANCER_NAME).pop();
    if (ent && typeof ent.index === 'number') link.pluginIndex = ent.index;
    Object.keys(link.companions || {}).forEach((ck) => {
      const c = link.companions[ck];
      const spec = COMPANION_SPECS[ck];
      if (!c || !spec) return;
      const hit = plugins.filter((x) => spec.matchChain(x)).pop();
      if (hit && typeof hit.index === 'number') c.pluginIndex = hit.index;
    });
  }

  async function ensureBeforeMasterLimiter(trackId, initialInfo, opts) {
    if (!mcpHas('track_get_info') || trackId == null) return [];
    let info = initialInfo || await HX.mcp.call('track_get_info', { id: trackId });
    let plugins = (info && Array.isArray(info.plugins)) ? info.plugins : [];
    let lim = plugins.find(isMasterEndLimiter);
    if (!lim) {
      refreshCachedIndicesFromChain(trackId, plugins);
      return plugins;
    }
    if (opts && opts.deferWhilePlaying && HX.T && HX.T.playing) {
      const needsReorder = plugins.some((x) => isDjRackPlugin(x) && typeof x.index === 'number' && x.index > lim.index);
      if (needsReorder) link._pendingMountOnStop = true;
      refreshCachedIndicesFromChain(trackId, plugins);
      return plugins;
    }
    let movedAny = false;
    for (let guard = 0; guard < 12; guard++) {
      lim = plugins.find(isMasterEndLimiter);
      if (!lim) break;
      const fx = plugins.find((x) => isDjRackPlugin(x) && typeof x.index === 'number' && x.index > lim.index);
      if (!fx) break;
      if (!mcpHas('plugin_reorder') || (HX.editBlocked && HX.editBlocked())) break;
      try {
        await HX.mcp.call('plugin_reorder', { id: trackId, fromIndex: fx.index, toIndex: lim.index });
        if (HX.liveEngine && HX.liveEngine.plugMoved && HX.track) {
          const trObj = HX.track(trackId);
          if (trObj) HX.liveEngine.plugMoved(trObj, fx.index, lim.index);
        }
        movedAny = true;
      } catch (e) {
        break;
      }
      info = await HX.mcp.call('track_get_info', { id: trackId });
      plugins = (info && Array.isArray(info.plugins)) ? info.plugins : [];
    }
    refreshCachedIndicesFromChain(trackId, plugins);
    if (movedAny && HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(trackId, 0);
    return plugins;
  }
  HX.djEnsureBeforeMasterLimiter = ensureBeforeMasterLimiter;

  /* Live Release FX pad DSP macros — strictly momentary: modulates the real HypnoMix Entrancer Lua plug-in
     while held without ever overwriting the user's knob positions, snapping 100% back on release. */
  const PAD_ENGAGE_AT = {};
  let _padAnimTimer = null;
  let _lastPadActiveAt = 0;
  const anyPadActive = () => Object.keys(state.activePads || {}).some((k) => !!state.activePads[k]);
  const PAD_OVERRIDES = {
    roll_4:   () => ({ delay_mix: 0.78, delay_div: '1/4', delay_fb: 0.78, delay_mode: 'pingpong', pump_depth: 0.55 }),
    roll_8:   () => ({ delay_mix: 0.84, delay_div: '1/8', delay_fb: 0.82, delay_mode: 'pingpong', pump_depth: 0.65 }),
    roll_16:  () => ({ delay_mix: 0.90, delay_div: '1/8', delay_fb: 0.85, delay_mode: 'tape', filter_pos: 0.28, pump_depth: 0.78 }),
    roll_32:  () => ({ delay_mix: 0.94, delay_div: '1/8', delay_fb: 0.85, delay_mode: 'tape', filter_pos: 0.48, filter_res: 0.55, phaser_mix: 0.45, pump_depth: 0.90 }),
    brake:    (t) => ({ filter_pos: -0.20 - 0.78 * t, filter_res: 0.42, warmth: 0.72, trance: Math.max(0.05, 0.55 * (1 - t)) }),
    backspin: (t) => ({ filter_pos: 0.35 + 0.42 * t, filter_res: 0.72, phaser_mix: 0.88, delay_mix: 0.76, delay_fb: 0.78, delay_mode: 'dub', width_mod: 0.90 }),
    echo_out: () => ({ delay_mix: 0.92, delay_fb: 0.84, delay_mode: 'dub', delay_div: '3/16', reverb_mix: 0.72, reverb_size: 0.95, washout: 0.76, filter_pos: 0.52 }),
    riser:    (t) => ({ washout: 0.25 + 0.70 * t, filter_pos: 0.15 + 0.68 * t, filter_res: 0.35 + 0.30 * t, reverb_mix: 0.45 + 0.40 * t, reverb_size: 0.96, width_mod: 0.40 + 0.55 * t, trance: 0.70 + 0.30 * t }),
  };
  function activePadOverrides() {
    const out = {};
    const now = Date.now();
    let animated = false;
    Object.keys(state.activePads || {}).forEach((id) => {
      if (!state.activePads[id]) { delete PAD_ENGAGE_AT[id]; return; }
      const fn = PAD_OVERRIDES[id];
      if (!fn) return;
      if (!PAD_ENGAGE_AT[id]) PAD_ENGAGE_AT[id] = now;
      _lastPadActiveAt = now;
      const elapsed = (now - PAD_ENGAGE_AT[id]) / 1000;
      const dur = id === 'brake' ? 1.2 : id === 'backspin' ? 0.65 : 2.5;
      const prog = Math.min(1, Math.max(0, elapsed / dur));
      if ((id === 'brake' || id === 'backspin' || id === 'riser') && prog < 1) animated = true;
      Object.assign(out, fn(prog));
    });
    if (animated && !_padAnimTimer) {
      _padAnimTimer = setInterval(() => {
        const still = ['brake', 'backspin', 'riser'].some((id) => state.activePads && state.activePads[id]);
        if (!still) { clearInterval(_padAnimTimer); _padAnimTimer = null; return; }
        _lastPadActiveAt = Date.now();
        syncEngine();
      }, 65);
    } else if (!animated && _padAnimTimer) {
      clearInterval(_padAnimTimer);
      _padAnimTimer = null;
    }
    return out;
  }

  function updatePadDomHeld() {
    const root = document.getElementById('viewDj');
    if (!root || !root.querySelectorAll) return;
    root.querySelectorAll('[data-pad]').forEach((btn) => {
      const pid = btn.dataset && btn.dataset.pad;
      if (btn.classList) btn.classList.toggle('held', !!(pid && state.activePads[pid]));
    });
  }

  function engagePad(id) {
    if (!id || state.midiLearn) return;
    state.latch = false;
    state.activePads[id] = true;
    _lastPadActiveAt = Date.now();
    updatePadDomHeld();
    pushState();
  }

  function clearPadSentKeys(keys) {
    if (!link.sent) return;
    const set = keys ? new Set(keys) : null;
    ENGINE_MAP.forEach(([key, pi]) => {
      if (!set || set.has(key)) delete link.sent[pi];
    });
    Object.values(link.companions || {}).forEach((c) => { if (c) c.sent = {}; });
  }

  function releasePad(id) {
    if (!id || !state.activePads[id]) return;
    const touched = PAD_OVERRIDES[id] ? Object.keys(PAD_OVERRIDES[id](0)) : null;
    delete state.activePads[id];
    delete PAD_ENGAGE_AT[id];
    _lastPadActiveAt = Date.now();
    updatePadDomHeld();
    if (!anyPadActive()) {
      if (_padAnimTimer) { clearInterval(_padAnimTimer); _padAnimTimer = null; }
    }
    clearPadSentKeys(touched);
    pushState(true);
  }

  function releaseAllPads() {
    if (!anyPadActive()) return;
    const touched = new Set();
    Object.keys(state.activePads || {}).forEach((id) => {
      if (PAD_OVERRIDES[id]) Object.keys(PAD_OVERRIDES[id](0)).forEach((k) => touched.add(k));
    });
    state.activePads = {};
    Object.keys(PAD_ENGAGE_AT).forEach((k) => delete PAD_ENGAGE_AT[k]);
    if (_padAnimTimer) { clearInterval(_padAnimTimer); _padAnimTimer = null; }
    _lastPadActiveAt = Date.now();
    updatePadDomHeld();
    clearPadSentKeys(touched.size ? touched : null);
    pushState(true);
  }
  HX.djEngagePad = engagePad;
  HX.djReleasePad = releasePad;
  HX.djReleaseAllPads = releaseAllPads;

  const toEngineForState = (key, stSnap) => {
    if (key === 'reverb_mix' && isCompanionMountedActive('reverb_mix')) return 0;
    if (key === 'distortion' && isCompanionMountedActive('distortion')) return 0;
    if (key === 'saturation' && isCompanionMountedActive('saturation')) return 0;
    const ov = stSnap ? {} : activePadOverrides();
    const src = stSnap || state;
    const raw = effectiveParamValue(key, src, ov);
    if (key === 'width_mod') {
      if ((HX.S && HX.S.ui && HX.S.ui.monMono) || src._forceMonoWidth) return 0;
      const clamped = Math.max(0, Math.min(1, +raw || 0));
      return +(0.15 + 0.85 * clamped).toFixed(4);
    }
    if (key === 'pump_depth') {
      const pRaw = Math.max(0, Math.min(1, +raw || 0));
      const pm = Math.max(0, Math.min(1, src.pump_mix ?? 1));
      return +(pRaw * pm).toFixed(4);
    }
    if (key === 'drift_bars') {
      const b = Math.max(0.0625, Math.min(64, +raw || 16));
      const fMode = src.filter_mode || 'lp_hp';
      const off = fMode === 'wah' ? 100 : (fMode === 'vowel' ? 200 : 0);
      return +(off + b).toFixed(4);
    }
    if (key === 'delay_mode') {
      const i = ENGINE_DELAY_MODES.indexOf(raw);
      const base = i >= 0 ? i : 0;
      return src.delayDrumsOnly ? (base + 6) : base;
    }
    if (key === 'gate_mode') {
      return gateModeToEngine(src);
    }
    const m = ENGINE_MAP.find((x) => x[0] === key);
    return m && m[2] ? m[2](raw) : +raw;
  };

  const toEngine = (key) => {
    if (_xfadeOverride && Object.prototype.hasOwnProperty.call(_xfadeOverride, key) && !anyPadActive()) {
      return _xfadeOverride[key];
    }
    return toEngineForState(key, null);
  };

  /* the track a bus name means: the session's master, or a group track (its bus) whose name says drums / music / vocals */
  function busTrack(bus) {
    const s = sess();
    if (!s) return null;
    if (bus === 'master' || !BUS_MATCH[bus]) return s.master && s.master.real ? s.master : null;   // never the stand-in master before a load
    const all = (HX.allTracks ? HX.allTracks() : []).filter((t) => t && t.real && !t.isMaster && BUS_MATCH[bus].test(t.name || ''));
    /* a group's bus first; a plain bus of that name (made with + Bus, or before groups.js has read the groups) next */
    return all.find((t) => t.isGroup) || all.find((t) => t.kind === 'bus') || null;
  }
  HX.djBusTrack = busTrack;

  function unlink(reason) {
    link.trackId = null; link.pluginIndex = null; link.paramCount = null; link.sent = {};
    link.companions = {};
    link.reason = reason || '';
    link.noBus = false;
    state.connected = false;
  }

  function findCompParam(params, rx) {
    if (!Array.isArray(params)) return null;
    return params.find((q) => q && q.isInput !== false && q.isOutput !== true && rx.test(String(q.label || q.name || q.symbol || '').trim())) || null;
  }

  async function setCompParam(comp, rx, rawVal) {
    if (!comp || comp.pluginIndex == null || !Array.isArray(comp.params)) return;
    const q = findCompParam(comp.params, rx);
    if (!q || typeof q.index !== 'number') return;
    let v = +rawVal;
    if (Number.isFinite(q.lower)) v = Math.max(q.lower, v);
    if (Number.isFinite(q.upper)) v = Math.min(q.upper, v);
    if (comp.sent[q.index] !== undefined && Math.abs(comp.sent[q.index] - v) < 1e-5) return;
    await HX.mcp.call('plugin_set_parameter_by_index_value', {
      id: link.trackId, pluginIndex: comp.pluginIndex, parameterIndex: q.index, value: v,
    });
    comp.sent[q.index] = v;
  }

  async function ensureCompanionMounted(compKey) {
    if (!state.connected || link.trackId == null) return null;
    const existing = link.companions[compKey];
    if (existing && existing.pluginIndex != null) return existing;
    const spec = COMPANION_SPECS[compKey];
    if (!spec) return null;
    const info = await HX.mcp.call('track_get_info', { id: link.trackId });
    let plugins = (info && Array.isArray(info.plugins)) ? info.plugins : [];
    let here = plugins.filter((x) => spec.matchChain(x)).pop() || null;
    let ix = here ? here.index : null;
    if (ix == null) {
      const avail = findAvailCompanion(compKey);
      if (!avail || (HX.editBlocked && HX.editBlocked())) return null;
      /* Never call plugin_add* or plugin_reorder while transport is playing — Entrancer's zero-latency
         internal DSP handles the take click-free and transport stop mounts the companion LV2 cleanly */
      if (HX.T && HX.T.playing) {
        link._pendingMountOnStop = true;
        return null;
      }
      const pid = avail.pluginId || (avail.uniqueId ? ('lv2:' + avail.uniqueId) : null);
      let added;
      try {
        added = pid
          ? await HX.mcp.call('plugin_add_by_plugin_id', { id: link.trackId, pluginId: pid })
          : await HX.mcp.call('plugin_add_by_unique_id', { id: link.trackId, uniqueId: avail.uniqueId, type: avail.type || 'lv2' });
      } catch (e) {
        try { added = await HX.mcp.call('plugin_add_by_unique_id', { id: link.trackId, uniqueId: avail.uniqueId, type: avail.type || 'lv2' }); }
        catch (_) { return null; }
      }
      ix = added && typeof added.pluginIndex === 'number' ? added.pluginIndex : null;
      plugins = await ensureBeforeMasterLimiter(link.trackId, null, { deferWhilePlaying: true });
      here = plugins.filter((x) => spec.matchChain(x)).pop() || null;
      if (here && typeof here.index === 'number') ix = here.index;
      if (ix == null) return null;
      if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(link.trackId, 0);
      if (HX.emit) { HX.emit('devices', link.trackId); HX.emit('session-light'); }
    } else {
      plugins = await ensureBeforeMasterLimiter(link.trackId, info, { deferWhilePlaying: true });
      here = plugins.filter((x) => spec.matchChain(x)).pop() || here;
      if (here && typeof here.index === 'number') ix = here.index;
    }
    let params = [];
    if (mcpHas('plugin_get_description')) {
      try {
        const desc = await HX.mcp.call('plugin_get_description', { id: link.trackId, pluginIndex: ix });
        params = (desc && Array.isArray(desc.parameters)) ? desc.parameters : [];
      } catch (e) {}
    }
    const comp = { key: compKey, pluginIndex: ix, params, sent: {} };
    link.companions[compKey] = comp;
    return comp;
  }

  async function syncCompanions() {
    if (!state.connected || link.trackId == null) return;
    const ov = activePadOverrides();
    const effRevMix = Math.max(0, Math.min(1, effectiveParamValue('reverb_mix', state, ov)));
    const effRevSize = Math.max(0.1, Math.min(1, effectiveParamValue('reverb_size', state, ov)));
    const effDist = Math.max(0, Math.min(1, effectiveParamValue('distortion', state, ov)));
    const effSat = Math.max(0, Math.min(1, effectiveParamValue('saturation', state, ov)));

    const revKey = activeCompanionForKnob('reverb_mix');
    const distKey = activeCompanionForKnob('distortion');
    const satKey = activeCompanionForKnob('saturation');

    if (revKey === 'dragonfly_hall') {
      const c = await ensureCompanionMounted('dragonfly_hall');
      if (c) {
        await setCompParam(c, /^dry\s*level$|^dry_level$/i, +(100 - effRevMix * 20).toFixed(2));
        await setCompParam(c, /^early\s*level$|^early_level$/i, +(effRevMix * 35).toFixed(2));
        await setCompParam(c, /^late\s*level$|^late_level$/i, +(effRevMix * 85).toFixed(2));
        await setCompParam(c, /^decay$/i, +(0.6 + effRevSize * 5.4).toFixed(2));
        await setCompParam(c, /^size$/i, +(16 + effRevSize * 40).toFixed(2));
      }
    } else if (revKey === 'dragonfly_plate') {
      const c = await ensureCompanionMounted('dragonfly_plate');
      if (c) {
        await setCompParam(c, /^dry\s*level$|^dry_level$/i, +(100 - effRevMix * 20).toFixed(2));
        await setCompParam(c, /^wet\s*level$|^wet$|^early_level$/i, +(effRevMix * 80).toFixed(2));
        await setCompParam(c, /^decay$/i, +(0.4 + effRevSize * 4.5).toFixed(2));
      }
    }

    if (distKey === 'hx_drive') {
      const c = await ensureCompanionMounted('hx_drive');
      if (c) {
        const isFuzz = state.knobPresets && state.knobPresets.distortion === 'os_hx_fuzz';
        await setCompParam(c, /^band\s*low$|^band_low$/i, isFuzz ? 140 : 135);
        await setCompParam(c, /^band\s*high$|^band_high$/i, isFuzz ? 3800 : 4500);
        await setCompParam(c, /^tone$/i, -2.5);
        await setCompParam(c, /^type$/i, isFuzz ? 2 : 0);
        await setCompParam(c, /^dynamics$/i, 38);
        await setCompParam(c, /^drive$/i, +(effDist * 16).toFixed(2));
        await setCompParam(c, /^dry\/wet$|^mix$/i, +(effDist * 78).toFixed(1));
      }
    } else if (distKey === 'wolf_shaper') {
      const c = await ensureCompanionMounted('wolf_shaper');
      if (c) {
        await setCompParam(c, /^oversample$/i, 2);
        await setCompParam(c, /^remove\s*dc/i, 1);
        await setCompParam(c, /^pre\s*gain$|^pregain$/i, +(1 + effDist * 0.55).toFixed(3));
        await setCompParam(c, /^wet$/i, +(effDist * 0.72).toFixed(3));
        await setCompParam(c, /^h\s*warp\s*type$|^warptype$/i, effDist > 0.01 ? 1 : 0);
        await setCompParam(c, /^h\s*warp\s*amount$|^warpamount$/i, +(effDist * 0.38).toFixed(3));
      }
    }

    if (satKey === 'hx_sat') {
      const c = await ensureCompanionMounted('hx_sat');
      if (c) {
        await setCompParam(c, /^curve$/i, 1);
        await setCompParam(c, /^drive$/i, +(effSat * 18).toFixed(2));
        await setCompParam(c, /^mix$|^dry\/wet$/i, +(effSat * 82).toFixed(1));
      }
    }

    /* Zero Wet/Mix on any previously mounted companion that is no longer the active choice */
    const activeSet = new Set([revKey, distKey, satKey].filter(Boolean));
    for (const [ck, c] of Object.entries(link.companions || {})) {
      if (!c || c.pluginIndex == null || activeSet.has(ck)) continue;
      try {
        if (ck === 'dragonfly_hall') {
          await setCompParam(c, /^dry\s*level$|^dry_level$/i, 100);
          await setCompParam(c, /^early\s*level$|^early_level$/i, 0);
          await setCompParam(c, /^late\s*level$|^late_level$/i, 0);
        } else if (ck === 'dragonfly_plate') {
          await setCompParam(c, /^dry\s*level$|^dry_level$/i, 100);
          await setCompParam(c, /^wet\s*level$|^wet$|^early_level$/i, 0);
        } else if (ck === 'hx_drive') {
          await setCompParam(c, /^drive$/i, 0);
          await setCompParam(c, /^dry\/wet$|^mix$/i, 0);
        } else if (ck === 'wolf_shaper') {
          await setCompParam(c, /^pre\s*gain$|^pregain$/i, 1);
          await setCompParam(c, /^wet$/i, 0);
        } else if (ck === 'hx_sat') {
          await setCompParam(c, /^drive$/i, 0);
          await setCompParam(c, /^mix$|^dry\/wet$/i, 0);
        }
      } catch (e) {}
    }
  }

  /* find the plug-in, put it on the bus when missing (or hot-upgrade stale Lua script), keep before Master Limiter, read values back */
  async function attach(opts) {
    const quiet = !!(opts && opts.quiet);
    if (!mcpHas('plugin_list_available') || !mcpHas('plugin_set_parameter_by_index_value')) { unlink('Start the Studio engine to hear DJ Mode'); return false; }
    const t = busTrack(state.bus);
    if (!t) { unlink('No ' + (BUS_NAMES[state.bus] || state.bus) + ' in this session: make a group named ' + state.bus); link.noBus = true; return false; }
    const r = await HX.mcp.call('plugin_list_available', {});
    const availList = (r && r.plugins) || [];
    link.availPlugins = availList;
    const p = availList.find((x) => x.name === ENTRANCER_NAME && String(x.type).toLowerCase() === 'lua');
    if (!p) { unlink('The engine has no ' + ENTRANCER_NAME + ' plug-in: restart Studio so it copies the HypnoMix scripts'); return false; }
    link.pluginId = p.pluginId || ('lua:' + p.uniqueId); link.uniqueId = p.uniqueId;

    if (!state.knobPresets || !Object.keys(state.knobPresets).length) {
      state.knobPresets = defaultKnobPresets();
    }

    let info = await HX.mcp.call('track_get_info', { id: t.id });
    let here = ((info && info.plugins) || []).find((x) => (x.displayName || x.name) === ENTRANCER_NAME || x.name === ENTRANCER_NAME);
    let ix = here ? here.index : null;
    let fresh = false;
    let existingDesc = null;
    /* the plug-in goes on the bus (or is replaced) only once DJ Mode is used: DJ: ON, or an explicit add.
       Opening a session or the DJ view only links to one that is already there, so nothing is edited on load */
    const mayAdd = !!state.djEnabled || !!(opts && opts.add);

    /* Check if an already-mounted HypnoMix Entrancer has a stale Lua uniqueId and hot-upgrade it */
    if (ix != null && mcpHas('plugin_get_description')) {
      try {
        existingDesc = await HX.mcp.call('plugin_get_description', { id: t.id, pluginIndex: ix });
      } catch (e) {
        if (HX.log) HX.log('err', 'DJ Mode read-back · ' + e.message);
        unlink('Could not read ' + ENTRANCER_NAME + ' on ' + t.name + ': ' + (e.message || e));
        return false;
      }
      const existingUid = (here && here.uniqueId) || (existingDesc && existingDesc.plugin && existingDesc.plugin.uniqueId) || null;
      if (mayAdd && existingUid && p.uniqueId && existingUid !== p.uniqueId && !(HX.editBlocked && HX.editBlocked()) && mcpHas('plugin_remove')) {
        const savedParams = ((existingDesc && existingDesc.parameters) || []).filter((q) => q && q.isInput !== false && q.isOutput !== true);
        const byIx = new Map(savedParams.map((q) => [q.index, q.currentValue]));
        ENGINE_MAP.forEach(([key, pi, , from]) => {
          if (!byIx.has(pi) || byIx.get(pi) == null) return;
          const v = +byIx.get(pi);
          state[key] = from ? from(v) : v;
        });
        await HX.mcp.call('plugin_remove', { id: t.id, pluginIndex: ix });
        let a;
        try { a = await HX.mcp.call('plugin_add_by_plugin_id', { id: t.id, pluginId: link.pluginId }); }
        catch (e) { a = await HX.mcp.call('plugin_add_by_unique_id', { id: t.id, uniqueId: p.uniqueId, type: 'lua' }); }
        ix = a && typeof a.pluginIndex === 'number' ? a.pluginIndex : null;
        const afterUpgrade = await ensureBeforeMasterLimiter(t.id);
        const upgraded = afterUpgrade.filter((x) => (x.displayName || x.name) === ENTRANCER_NAME || x.name === ENTRANCER_NAME).pop();
        if (upgraded && typeof upgraded.index === 'number') ix = upgraded.index;
        if (ix == null) { unlink('Could not upgrade ' + ENTRANCER_NAME + ' on ' + t.name); return false; }
        for (const [pi, val] of byIx.entries()) {
          if (pi >= 0 && pi < 36 && val != null) {
            try { await HX.mcp.call('plugin_set_parameter_by_index_value', { id: t.id, pluginIndex: ix, parameterIndex: pi, value: +val }); } catch (_) {}
          }
        }
        fresh = true;
        existingDesc = null;
        if (!quiet && HX.toast) HX.toast('DJ Mode: upgraded ' + ENTRANCER_NAME + ' DSP on ' + t.name, 2600);
        if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(t.id, 0);
        if (HX.emit) { HX.emit('devices', t.id); HX.emit('session-light'); }
      }
    }

    if (ix == null && !mayAdd) {
      unlink('DJ Mode adds ' + ENTRANCER_NAME + ' to ' + t.name + ' when you turn it on (DJ: ON)');
      return false;
    }
    if (ix == null) {
      if (HX.editBlocked && HX.editBlocked()) { unlink(HX.editBlocked()); return false; }
      let a;
      try { a = await HX.mcp.call('plugin_add_by_plugin_id', { id: t.id, pluginId: link.pluginId }); }
      catch (e) { a = await HX.mcp.call('plugin_add_by_unique_id', { id: t.id, uniqueId: p.uniqueId, type: 'lua' }); }
      ix = a && typeof a.pluginIndex === 'number' ? a.pluginIndex : null;
      const afterAdd = await ensureBeforeMasterLimiter(t.id);
      here = afterAdd.filter((x) => (x.displayName || x.name) === ENTRANCER_NAME || x.name === ENTRANCER_NAME).pop();
      if (here && typeof here.index === 'number') ix = here.index;
      if (ix == null) { unlink('The engine did not add ' + ENTRANCER_NAME + ' to ' + t.name); return false; }
      fresh = true;
      if (!quiet && HX.toast) HX.toast('DJ Mode: added ' + ENTRANCER_NAME + ' to ' + t.name, 2600);
      if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(t.id, 0);
      if (HX.emit) { HX.emit('devices', t.id); HX.emit('session-light'); }
    } else if (!fresh) {
      const afterCheck = await ensureBeforeMasterLimiter(t.id, info);
      const moved = afterCheck.filter((x) => (x.displayName || x.name) === ENTRANCER_NAME || x.name === ENTRANCER_NAME).pop();
      if (moved && typeof moved.index === 'number') ix = moved.index;
    }

    link.trackId = t.id; link.pluginIndex = ix; link.paramCount = fresh ? 36 : null; link.sent = {}; link.reason = '';
    state.connected = true;
    /* a song saved with DJ Mode on opens with it playing: show ON and leave it on, never switch a song's sound off by looking at it */
    if (!fresh && here && here.active === true) state.djEnabled = true;
    /* already off (a saved session): switching it off again would count as an edit and mark a just-opened session unsaved */
    const alreadyOff = !fresh && here && (here.active === false || here.enabled === false);
    if (!state.djEnabled && !alreadyOff && mcpHas('plugin_set_enabled')) {
      try { await HX.mcp.call('plugin_set_enabled', { id: t.id, pluginIndex: ix, enabled: false }); } catch (_) {}
    }
    if (!fresh && existingDesc) {
      /* already on the bus (a saved session, or DJ Mode was open before): its values win, the knobs follow them */
      const paramsList = (existingDesc && existingDesc.parameters) || [];
      if (paramsList.length >= 21) link.paramCount = paramsList.length;
      const byIx = new Map(paramsList.map((q) => [q.index, q.currentValue]));
      const chainPlugs = (info && info.plugins) || [];
      const dfHallHere = chainPlugs.find((x) => COMPANION_SPECS.dragonfly_hall.matchChain(x));
      const hxDriveHere = chainPlugs.find((x) => COMPANION_SPECS.hx_drive.matchChain(x));
      ENGINE_MAP.forEach(([key, pi, , from]) => {
        if (!byIx.has(pi) || byIx.get(pi) == null) return;
        const v = +byIx.get(pi);
        if (key === 'reverb_mix' && v < 0.001 && (dfHallHere || activeCompanionForKnob('reverb_mix'))) return;
        if (key === 'distortion' && v < 0.001 && (hxDriveHere || activeCompanionForKnob('distortion'))) return;
        if (key === 'saturation' && v < 0.001 && activeCompanionForKnob('saturation')) return;
        state[key] = from ? from(v) : v;
      });
      if (state.knobWet) {
        state.knobWet.filter_pos = state.filter_mix;
        state.knobWet.pump_depth = state.pump_mix;
      }
      if (dfHallHere && mcpHas('plugin_get_description') && (!byIx.has(5) || +byIx.get(5) < 0.001)) {
        try {
          const dfDesc = await HX.mcp.call('plugin_get_description', { id: t.id, pluginIndex: dfHallHere.index });
          const lateQ = findCompParam((dfDesc && dfDesc.parameters) || [], /^late\s*level$|^late_level$/i);
          if (lateQ && lateQ.currentValue != null && +lateQ.currentValue > 0.5) {
            state.reverb_mix = Math.max(0, Math.min(1, Math.round((+lateQ.currentValue / 85) * 100) / 100));
            state.knobPresets.reverb_mix = 'os_dragonfly_hall';
          }
        } catch (_) {}
      }
      if (hxDriveHere && mcpHas('plugin_get_description') && (!byIx.has(20) || +byIx.get(20) < 0.001)) {
        try {
          const drDesc = await HX.mcp.call('plugin_get_description', { id: t.id, pluginIndex: hxDriveHere.index });
          const drQ = findCompParam((drDesc && drDesc.parameters) || [], /^drive$/i);
          if (drQ && drQ.currentValue != null && +drQ.currentValue > 0.1) {
            state.distortion = Math.max(0, Math.min(1, Math.round((+drQ.currentValue / 16) * 100) / 100));
            state.knobPresets.distortion = 'os_hx_drive';
          }
        } catch (_) {}
      }
      ENGINE_MAP.forEach(([key, pi]) => {
        if (!byIx.has(pi) || byIx.get(pi) == null) return;
        if (key === 'reverb_mix' && activeCompanionForKnob('reverb_mix')) return;
        if (key === 'distortion' && activeCompanionForKnob('distortion')) return;
        if (key === 'saturation' && activeCompanionForKnob('saturation')) return;
        link.sent[pi] = toEngine(key);
      });
    }
    return true;
  }

  async function disableAllEntrancerPlugins() {
    if (!mcpHas('plugin_set_enabled') || !mcpHas('track_get_info')) return;
    const s = sess();
    const all = [];
    if (s && s.master) all.push(s.master);
    if (s && Array.isArray(s.tracks)) s.tracks.forEach((tr) => { if (tr) all.push(tr); });
    for (const tr of all) {
      const hasCached = Array.isArray(tr.devices) && tr.devices.some((d) => d && /hypnomix\s+entrancer/i.test(String(d.name || '')));
      if (!hasCached && !tr.isMaster && tr.id !== link.trackId) continue;
      try {
        const info = await HX.mcp.call('track_get_info', { id: tr.id });
        for (const p of ((info && info.plugins) || [])) {
          if (p && p.active && /hypnomix\s+entrancer/i.test(String(p.displayName || p.name || ''))) {
            await HX.mcp.call('plugin_set_enabled', { id: tr.id, pluginIndex: p.index, enabled: false }).catch(() => {});
          }
        }
      } catch (_) {}
    }
  }

  async function setDjEnabled(on) {
    const next = on == null ? !state.djEnabled : !!on;
    state.djEnabled = next;
    if (!next) {
      await disableAllEntrancerPlugins();
    } else if (state.connected && link.trackId != null && link.pluginIndex != null && mcpHas('plugin_set_enabled')) {
      try { await HX.mcp.call('plugin_set_enabled', { id: link.trackId, pluginIndex: link.pluginIndex, enabled: true }); } catch (_) {}
      await sendEngine();
    } else if (typeof attach === 'function') {
      try {
        const ok = await attach(false);
        if (ok && link.trackId != null && link.pluginIndex != null && mcpHas('plugin_set_enabled')) {
          await HX.mcp.call('plugin_set_enabled', { id: link.trackId, pluginIndex: link.pluginIndex, enabled: true });
          await sendEngine();
        }
      } catch (_) {}
    }
    if (!next && state.slowMo && typeof setSlowMo === 'function') setSlowMo(false);
    if (HX.toast) HX.toast(next ? 'DJ Mode ON (Entrancer active)' : 'DJ Mode OFF (all Entrancer instances bypassed)', 1600);
    render();
    return state.djEnabled;
  }
  HX.setDjEnabled = setDjEnabled;

  /* send companion LV2 parameters and every Entrancer engine value that differs from what the engine last got (batched in 1 HTTP call!) */
  async function sendEngine() {
    if (!state.connected || link.trackId == null) return;
    await syncCompanions();
    const maxIdx = (link.paramCount != null && link.paramCount < 36) ? link.paramCount : Infinity;
    const pending = [];
    const slowEps = (state.slowMo && !link._initialMount && !anyPadActive()) ? 0.0035 : 1e-6;
    for (const [key, pi] of ENGINE_MAP) {
      if (pi >= maxIdx) continue;
      const v = toEngine(key);
      const eps = CONTINUOUS_ENGINE_INDICES.has(pi) ? slowEps : 1e-6;
      if (link.sent[pi] !== undefined && Math.abs(link.sent[pi] - v) < eps) continue;
      pending.push({ pi, v, args: { id: link.trackId, pluginIndex: link.pluginIndex, parameterIndex: pi, value: v } });
    }
    if (!pending.length) return;
    const callOpts = state.slowMo ? { quiet: true } : undefined;
    try {
      if (pending.length > 1 && HX.mcp && typeof HX.mcp.callBatch === 'function') {
        await HX.mcp.callBatch(pending.map((item) => ({ name: 'plugin_set_parameter_by_index_value', args: item.args })), callOpts);
        pending.forEach((item) => { link.sent[item.pi] = item.v; });
      } else {
        for (const item of pending) {
          await HX.mcp.call('plugin_set_parameter_by_index_value', item.args, callOpts);
          link.sent[item.pi] = item.v;
        }
      }
    } catch (e) {
      if (HX.log) HX.log('err', 'DJ Mode → ' + ENTRANCER_NAME + ' · ' + e.message);
      unlink('Lost ' + ENTRANCER_NAME + ' on the bus');
      render();
    }
  }

  /* one queue: attach, then the sends, never two at once (a fast knob turn coalesces into the latest values) */
  let _engineQueued = false, lastTry = 0;   // a failed attach is tried again at most every 4 s, not on every knob move
  function syncEngine(reattach, opts) {
    const quiet = !!(opts && opts.quiet);
    if (reattach) { unlink(''); lastTry = 0; }
    if (link.busy) { _engineQueued = true; return link.busy; }
    link.busy = (async () => {
      try {
        do {
          _engineQueued = false;
          let justAttached = false;
          if (!state.connected && Date.now() - lastTry > 4000) {
            lastTry = Date.now();
            const before = link.reason;
            justAttached = await attach({ quiet });
            if (!quiet && (state.connected || link.reason !== before)) render();
          }
          link._initialMount = !!justAttached;
          try { await sendEngine(); } finally { link._initialMount = false; }
        } while (_engineQueued);
      } catch (e) {
        unlink(e.message || String(e));
        if (HX.log) HX.log('err', 'DJ Mode engine · ' + (e.message || e));
        if (!quiet) render();
      } finally { link.busy = null; }
    })();
    return link.busy;
  }
  HX.djSyncEngine = syncEngine;

  let _pushTimer = null;
  function pushState(immediate) {
    /* Stream live parameter changes to the engine IMMEDIATELY (zero trailing debounce);
       only coalesce the background HTTP state mirror at 60 ms. */
    syncEngine();
    const postMirror = () => {
      _pushTimer = null;
      const bpm = tempo();
      const payload = {
        /* one owner: 'engine' while the Lua plug-in takes the knobs, so the app's copy is a mirror for the offline render */
        owner: state.connected ? 'engine' : 'app',
        engine_track: state.connected ? link.trackId : null,
        engine_plugin_index: state.connected ? link.pluginIndex : null,
        keep_lows: state.keep_lows,
        bus: state.bus,
        bpm,
        preset: state.preset,
        trance: effectiveParamValue('trance', state, null),
        mix: state.mix,
        iso_low: state.iso_low,
        iso_mid: state.iso_mid,
        iso_high: state.iso_high,
        keep_lows_hz: state.keep_lows_hz,
        kill_low: state.kill_low,
        kill_mid: state.kill_mid,
        kill_high: state.kill_high,
        filter_pos: effectiveParamValue('filter_pos', state, null),
        filter_mix: effectiveParamValue('filter_mix', state, null),
        filter_res: effectiveParamValue('filter_res', state, null),
        filter_drift: effectiveParamValue('filter_drift', state, null),
        drift_bars: state.drift_bars,
        washout: effectiveParamValue('washout', state, null),
        reverb_mix: effectiveParamValue('reverb_mix', state, null),
        reverb_size: effectiveParamValue('reverb_size', state, null),
        reverb_mode: state.reverb_mode,
        delay_mix: effectiveParamValue('delay_mix', state, null),
        delay_fb: effectiveParamValue('delay_fb', state, null),
        delay_mode: state.delay_mode,
        delay_div: state.delay_div,
        delay_drums_only: !!state.delayDrumsOnly,
        phaser_mix: effectiveParamValue('phaser_mix', state, null),
        phaser_stages: state.phaser_stages,
        width_mod: effectiveParamValue('width_mod', state, null),
        pump_depth: effectiveParamValue('pump_depth', state, null),
        pump_mix: state.pump_mix,
        pump_rate: state.pump_rate,
        pump_shift_beat: !!state.pump_shift_beat,
        pump_drums_dry: !!state.pump_drums_dry,
        pump_auto_beat: !!state.pump_auto_beat,
        warmth: state.warmth,
        saturation: effectiveParamValue('saturation', state, null),
        sat_mode: state.sat_mode,
        distortion: effectiveParamValue('distortion', state, null),
        dist_mode: state.dist_mode,
        gate_depth: effectiveParamValue('gate_depth', state, null),
        gate_rate: state.gate_rate,
        gate_pattern: state.gate_pattern,
        drop_armed: state.dropArmed,
      };
      if (!HX.api || !HX.api.post) return;
      /* the app never decides whether the engine is connected (that would fight the link): it only mirrors */
      HX.api.post('/api/daw/entrancer', payload).catch(() => {});
    };
    if (immediate) {
      if (_pushTimer) clearTimeout(_pushTimer);
      postMirror();
    } else {
      if (_pushTimer) clearTimeout(_pushTimer);
      _pushTimer = setTimeout(postMirror, 60);
    }
  }

  /* Drop: Washout (engine index 15) jumps to full now and falls back to 0 on the next downbeat (stopped: back to 0 at once) */
  let _dropTimer = null;
  function cancelDrop() {
    if (_dropTimer) { clearTimeout(_dropTimer); _dropTimer = null; }
    state.dropArmed = false;
  }
  function armDrop() {
    if (_dropTimer) { clearTimeout(_dropTimer); _dropTimer = null; }
    const playing = !!(HX.T && HX.T.playing);
    if (!playing) {
      state.washout = 0;
      state.dropArmed = false;
      render();
      pushState(true);
      return;
    }
    state.washout = 1;
    state.dropArmed = true;
    render();
    pushState(true);
    const bpm = tempo();
    const beatsPerBar = barBeats();
    const pos = typeof HX.pos === 'function' ? HX.pos() : 0;
    let remBeats = beatsPerBar - (pos % beatsPerBar);
    if (remBeats < 0.05) remBeats += beatsPerBar;   // pressed right on a downbeat: the wash gets the next one, not 0 ms
    const ms = Math.max(20, Math.round((remBeats * 60 / bpm) * 1000));
    _dropTimer = setTimeout(() => {
      _dropTimer = null;
      state.washout = 0;
      state.dropArmed = false;
      render();
      pushState(true);
    }, ms);
  }
  HX.djArmDrop = armDrop;

  /* Auto-adding Turnaround Fill on Master or Drums (inserts HypnoMix Turnaround before Master Limiter with Club Build preset if missing) */
  async function triggerTurnaroundOnScope(scope) {
    if (!mcpOn()) {
      if (HX.toast) HX.toast('Turnaround Fill needs the Studio engine running', 3000);
      return false;
    }
    const s = sess();
    if (!s) return false;
    let targets = [];
    if (scope === 'master') {
      if (s.master && s.master.real) targets = [s.master];
    } else {
      const grp = busTrack('drums');
      if (grp) {
        targets = [grp];
      } else {
        const all = (HX.allTracks ? HX.allTracks() : (s.tracks || [])).filter((t) => t && t.real && !t.isMaster);
        const isDrum = (t) => /\b(drum|drums|kit|perc|break|beat|808|909)\b/i.test(t.name || '')
          || !!t.drumRack
          || ((t.devices || []).some((d) => /\bpads\b|drum|kit/i.test(d.name || '')));
        const drumMatches = all.filter(isDrum);
        const notBackup = (t) => !/\((?:simple|dry\s*stem)\)/i.test(t.name || '');
        targets = drumMatches.filter((t) => !t.mute && notBackup(t));
        if (!targets.length) targets = drumMatches.filter((t) => !t.mute);
        if (!targets.length) targets = drumMatches.filter(notBackup);
      }
    }
    if (!targets.length) {
      if (HX.toast) HX.toast(scope === 'drums' ? 'Turnaround Fill: no Drum group or Drum tracks found' : 'Turnaround Fill: Master bus is not ready', 3200);
      return false;
    }

    const findTa = async (tr) => {
      if (HX.turnaround && HX.turnaround.find) return HX.turnaround.find(tr);
      const ti = await HX.mcp.call('track_get_info', { id: tr.id });
      const hit = ((ti && ti.plugins) || []).filter((x) => (x.displayName || x.name) === TURNAROUND_NAME).pop();
      return hit ? hit.index : null;
    };
    const setTaPreset = (tr, pix, presetNum) => {
      if (HX.turnaround && HX.turnaround.setPreset) return HX.turnaround.setPreset(tr, pix, presetNum);
      return HX.mcp.call('plugin_set_parameter_by_index_value', { id: tr.id, pluginIndex: pix, parameterIndex: 22, value: presetNum });
    };
    const fireTaFill = async (tr, pix) => {
      if (HX.turnaround && HX.turnaround.fillNow) return HX.turnaround.fillNow(tr, pix);
      let cur = 0;
      if (mcpHas('plugin_get_description')) {
        try {
          const desc = await HX.mcp.call('plugin_get_description', { id: tr.id, pluginIndex: pix });
          const q = ((desc && desc.parameters) || []).find((x) => x.index === 10);
          if (q && q.currentValue != null) cur = q.currentValue;
        } catch (_) {}
      }
      const n = Math.round(+cur || 0);
      const next = (n >= 1000 || n < 0) ? 0 : (n + 1);
      await HX.mcp.call('plugin_set_parameter_by_index_value', { id: tr.id, pluginIndex: pix, parameterIndex: 10, value: next });
      return true;
    };

    let availTa = (HX.liveEngine && HX.liveEngine.pluginByName && HX.liveEngine.pluginByName(TURNAROUND_NAME))
      || (link.availPlugins || []).find((x) => x.name === TURNAROUND_NAME && String(x.type).toLowerCase() === 'lua')
      || null;

    let armedCount = 0;
    for (const tr of targets) {
      try {
        let ix = await findTa(tr);
        if (ix == null) {
          if (HX.editBlocked && HX.editBlocked()) {
            if (HX.toast) HX.toast(HX.editBlocked(), 3200);
            return false;
          }
          if (!availTa && mcpHas('plugin_list_available')) {
            const availRes = await HX.mcp.call('plugin_list_available', {});
            link.availPlugins = (availRes && availRes.plugins) || link.availPlugins;
            availTa = ((availRes && availRes.plugins) || []).find((x) => x.name === TURNAROUND_NAME && String(x.type).toLowerCase() === 'lua') || null;
          }
          if (!availTa) {
            if (HX.toast) HX.toast('The engine has no ' + TURNAROUND_NAME + ' plug-in: restart Studio so it copies the HypnoMix scripts', 3600);
            return false;
          }
          const pid = availTa.pluginId || ('lua:' + availTa.uniqueId);
          let added;
          try { added = await HX.mcp.call('plugin_add_by_plugin_id', { id: tr.id, pluginId: pid }); }
          catch (e) { added = await HX.mcp.call('plugin_add_by_unique_id', { id: tr.id, uniqueId: availTa.uniqueId, type: 'lua' }); }
          ix = added && typeof added.pluginIndex === 'number' ? added.pluginIndex : null;
          const afterPlugs = await ensureBeforeMasterLimiter(tr.id);
          const hit = afterPlugs.filter((x) => (x.displayName || x.name) === TURNAROUND_NAME).pop();
          if (hit && typeof hit.index === 'number') ix = hit.index;
          if (ix == null) ix = await findTa(tr);
          if (ix == null) continue;
          await setTaPreset(tr, ix, 2);   // Preset 2 = Club Build
          if (HX.liveEngine && HX.liveEngine.readBack) HX.liveEngine.readBack(tr.id, 0);
          if (HX.emit) { HX.emit('devices', tr.id); HX.emit('session-light'); }
        } else {
          const afterPlugs = await ensureBeforeMasterLimiter(tr.id);
          const hit = afterPlugs.filter((x) => (x.displayName || x.name) === TURNAROUND_NAME).pop();
          if (hit && typeof hit.index === 'number') ix = hit.index;
        }
        if (await fireTaFill(tr, ix)) armedCount++;
      } catch (err) {
        if (HX.toast) HX.toast('Fill not sent: ' + formatDjError(err), 3200);
      }
    }
    if (armedCount > 0 && HX.toast) {
      HX.toast(scope === 'master'
        ? 'Turnaround Fill armed on Master'
        : ('Turnaround Fill armed on Drums (' + targets.map((x) => x.name).join(', ') + ')'), 2400);
    }
    return armedCount > 0;
  }
  HX.djTriggerTurnaround = triggerTurnaroundOnScope;

  function initMidi() {
    if (!navigator.requestMIDIAccess) return;
    navigator.requestMIDIAccess().then(access => {
      const bind = () => {
        for (const input of access.inputs.values()) {
          input.onmidimessage = ev => {
            const [status, cc, val] = ev.data;
            if ((status & 0xf0) !== 0xb0) return;
            const key = `${status & 0x0f}:${cc}`;
            if (state.midiLearn && state.learningParam) {
              state.midiMap[key] = state.learningParam;
              state.learningParam = null;
              saveMidiMap();
              render();
              return;
            }
            const param = state.midiMap[key];
            if (!param) return;
            const norm = val / 127;
            if (param.startsWith('pad:')) {
              const pid = param.slice(4);
              if (val >= 64) engagePad(pid);
              else releasePad(pid);
              return;
            }
            const spec = ALL_PARAMS.find(x => x.id === param);
            if (spec) state[param] = +(spec.min + norm * (spec.max - spec.min)).toFixed(spec.step >= 1 ? 0 : 2);
            render();
            pushState();
          };
        }
      };
      bind();
      access.onstatechange = bind;
    }).catch(() => {});
  }

  function arrangePeekMinH() {
    const arr = document.getElementById('viewArrange');
    const topH = arr && arr.querySelector && arr.querySelector('.arr-top') ? arr.querySelector('.arr-top').offsetHeight : 53;
    const mEl = arr && arr.querySelector ? arr.querySelector('.th.master') : null;
    const mH = mEl && mEl.offsetHeight ? mEl.offsetHeight : Math.round(56 * (HX.getUiScaleValue ? HX.getUiScaleValue() : 1));
    return Math.max(108, (topH || 53) + mH);
  }

  /* DJ Mode is live in its own view and when docked under the Session view (its DJ Mode tab); the 1-8 pad keys and
     hiding the Session cue strip belong to the DJ view alone (in Session, 1-8 launch scenes and the strip stays) */
  const inDjView = () => !!(HX.S && HX.S.ui && HX.S.ui.view === 'dj');
  const inDj = () => inDjView() || !!(HX.S && HX.S.ui && HX.S.ui.view === 'session' && HX.S.ui.sesBottomTab === 'dj');

  /* ── DJ Track Player & File Browser strip (`data-dj-peek="player"`) ── */
  const _recentCache = { loading: false, at: 0, recent: [], ableton: [] };
  function refreshDjRecent(force) {
    if (!HX.api || !HX.api.inApp || !HX.api.get) return;
    if (_recentCache.loading) return;
    if (!force && _recentCache.at && Date.now() - _recentCache.at < 12000) return;
    _recentCache.loading = true;
    HX.api.get('/api/daw/recent').then((data) => {
      _recentCache.at = Date.now();
      _recentCache.recent = (data && Array.isArray(data.recent)) ? data.recent : [];
      _recentCache.ableton = (data && Array.isArray(data.ableton_projects)) ? data.ableton_projects : [];
      if (inDj() && state.peek === 'player' && state.playerTab === 'songs') renderPlayerBody();
    }).catch(() => {}).finally(() => { _recentCache.loading = false; });
  }

  function fmtClock(sec) {
    if (!Number.isFinite(sec) || sec < 0) sec = 0;
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return m + ':' + (s < 10 ? '0' : '') + s;
  }
  function fmtBbt(beat) {
    const b = Math.max(0, Number(beat) || 0);
    if (HX.grid && HX.grid.where) { const at = HX.grid.where(b); return `${at.bar}.${at.beat}`; }
    const bpb = barBeats() || 4;
    const bar = Math.floor(b / bpb) + 1;
    const bt = Math.floor(b % bpb) + 1;
    return `${bar}.${bt}`;
  }
  function collectSessionCues() {
    const s = sess();
    if (!s) return [];
    const cues = [];
    const locs = (HX.locators && HX.locators.list) ? HX.locators.list() : (s.locators || []);
    locs.forEach((l) => {
      if (l && Number.isFinite(l.beat)) {
        cues.push({ id: l.id || ('loc:' + l.beat), kind: 'marker', name: l.name || 'Cue', beat: Math.max(0, l.beat), len: 0 });
      }
    });
    const secs = Array.isArray(s.chordSections) ? s.chordSections : (Array.isArray(s.sections) ? s.sections : []);
    secs.forEach((sec, idx) => {
      const start = Number.isFinite(sec.start) ? sec.start : (Number.isFinite(sec.beat) ? sec.beat : null);
      if (start == null) return;
      const len = Number.isFinite(sec.len) ? sec.len : (Number.isFinite(sec.end) ? Math.max(0, sec.end - start) : 0);
      if (!cues.some((c) => Math.abs(c.beat - start) < 0.25)) {
        cues.push({ id: 'sec:' + idx, kind: 'section', name: sec.name || sec.label || `Section ${idx + 1}`, beat: Math.max(0, start), len });
      }
    });
    cues.sort((a, b) => a.beat - b.beat);
    for (let i = 0; i < cues.length; i++) {
      if (!cues[i].len) {
        const nextBeat = (i + 1 < cues.length) ? cues[i + 1].beat : (s.lengthBeats || (cues[i].beat + barBeats() * 8));
        cues[i].len = Math.max(barBeats(), nextBeat - cues[i].beat);
      }
    }
    return cues;
  }
  function jumpAndPlay(beat, loopLen) {
    const b = Math.max(0, Number(beat) || 0);
    if (typeof HX.locate === 'function') HX.locate(b);
    if (loopLen && loopLen > 0 && HX.setLoopRange && sess() && sess().loop) {
      sess().loop.start = b;
      sess().loop.end = b + loopLen;
      sess().loop.on = true;
      HX.setLoopRange(b, b + loopLen, true);
      if (HX.emit) HX.emit('transport');
    }
    if (HX.T && !HX.T.playing && typeof HX.play === 'function') HX.play();
    else if (HX.T && !HX.T.playing && typeof HX.toggle === 'function') HX.toggle();
    updatePlayerFrame();
  }
  function playSessionTrack(tr) {
    if (!tr) return;
    const s = sess();
    if (state.soloSwitch && s && Array.isArray(s.tracks)) {
      s.tracks.forEach((t) => {
        if (!t || t.isMaster) return;
        const wantSolo = (t.id === tr.id);
        if (!!t.solo !== wantSolo && HX.edit) {
          HX.edit({ trackId: t.id, param: 'solo' }, wantSolo, (wantSolo ? 'Solo ' : 'Unsolo ') + t.name);
        }
        if (wantSolo && t.mute && HX.edit) {
          HX.edit({ trackId: t.id, param: 'mute' }, false, 'Unmute ' + t.name);
        }
      });
    }
    if (HX.select) HX.select(tr.id);
    const clips = Array.isArray(tr.clips) ? tr.clips.slice().sort((a, b) => (a.start || 0) - (b.start || 0)) : [];
    const startBeat = clips.length ? Math.max(0, clips[0].start || 0) : (typeof HX.pos === 'function' ? HX.pos() : 0);
    jumpAndPlay(startBeat, 0);
    renderPlayerBody();
  }

  let _playerBodyEl = null, _playerScrubFill = null, _playerPosEl = null, _playerPlayBtn = null, _playerCuePill = null, _playerTickWrap = null;
  function ensurePlayerStrip() {
    const main = document.getElementById('main');
    const root = document.getElementById('viewDj');
    if (!main || !root || !HX.h) return null;
    let strip = document.getElementById('djPlayerStrip');
    if (!strip) {
      const h = HX.h;
      _playerPlayBtn = h('button.dj-tp-play', {
        type: 'button',
        title: 'Play / Pause session (Space)',
        'aria-label': 'Play or pause',
        onclick: () => { if (HX.toggle) HX.toggle(); updatePlayerFrame(); },
      }, '▶');
      const prevBtn = h('button.dj-tp-nav', {
        type: 'button', title: 'Previous cue / song section', 'aria-label': 'Previous cue',
        onclick: () => {
          const cues = collectSessionCues();
          const cur = typeof HX.pos === 'function' ? HX.pos() : 0;
          const prev = [...cues].reverse().find((c) => c.beat < cur - 0.5);
          if (prev) jumpAndPlay(prev.beat, 0);
          else jumpAndPlay(0, 0);
        },
      }, '⏮');
      const nextBtn = h('button.dj-tp-nav', {
        type: 'button', title: 'Next cue / song section', 'aria-label': 'Next cue',
        onclick: () => {
          const cues = collectSessionCues();
          const cur = typeof HX.pos === 'function' ? HX.pos() : 0;
          const nxt = cues.find((c) => c.beat > cur + 0.5);
          if (nxt) jumpAndPlay(nxt.beat, 0);
          else jumpAndPlay(cur + barBeats() * 8, 0);
        },
      }, '⏭');
      _playerCuePill = h('span.dj-tp-now-cue', null, 'Song Start');
      _playerPosEl = h('span.dj-tp-pos.mono', null, '1.1 · 0:00');
      _playerScrubFill = h('div.dj-tp-scrub-fill');
      _playerTickWrap = h('div.dj-tp-scrub-ticks');
      const scrub = h('div.dj-tp-scrub', {
        role: 'slider', 'aria-label': 'Song timeline scrubber', title: 'Click or drag anywhere to jump / scrub through the song',
      }, _playerTickWrap, _playerScrubFill);
      const scrubAt = (clientX) => {
        const s = sess();
        if (!s) return;
        const r = scrub.getBoundingClientRect();
        const norm = Math.max(0, Math.min(1, (clientX - r.left) / Math.max(1, r.width)));
        const maxBeat = Math.max(barBeats() * 4, s.lengthBeats || 128);
        if (HX.locate) HX.locate(norm * maxBeat);
        updatePlayerFrame();
      };
      scrub.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        scrubAt(e.clientX);
        const mv = (ev) => scrubAt(ev.clientX);
        /* a cancelled touch or pen (or the window losing focus mid-drag) ends the scrub too: otherwise the move
           listener stays on the window and every later pointer move keeps relocating the playhead */
        const up = () => {
          window.removeEventListener('pointermove', mv);
          window.removeEventListener('pointerup', up);
          window.removeEventListener('pointercancel', up);
          window.removeEventListener('blur', up);
        };
        window.addEventListener('pointermove', mv);
        window.addEventListener('pointerup', up);
        window.addEventListener('pointercancel', up);
        window.addEventListener('blur', up);
      });

      const tabBar = h('div.dj-tp-tabs', { role: 'tablist', 'aria-label': 'DJ Track Player and Browser tabs' });
      const searchIn = h('input.dj-tp-search', {
        type: 'search', placeholder: 'Filter tracks, cues, songs or files…', value: state.playerQuery,
        'aria-label': 'Filter DJ tracks and files',
        oninput: (e) => { state.playerQuery = e.target.value || ''; renderPlayerBody(); },
      });
      const actionsWrap = h('div.dj-tp-actions');
      _playerBodyEl = h('div.dj-tp-body');

      strip = h('section#djPlayerStrip.view.dj-player-strip', { 'aria-label': 'DJ Track Player and File Browser' },
        h('div.dj-tp-head', null,
          h('div.dj-tp-deck', null, prevBtn, _playerPlayBtn, nextBtn, _playerCuePill, scrub, _playerPosEl),
          tabBar,
          searchIn,
          actionsWrap),
        _playerBodyEl);

      strip._tabBar = tabBar;
      strip._searchIn = searchIn;
      strip._actionsWrap = actionsWrap;
      strip.addEventListener('dragover', (ev) => {
        if (!ev.dataTransfer) return;
        ev.preventDefault();
        ev.dataTransfer.dropEffect = 'copy';
        strip.classList.add('drop-over');
      });
      strip.addEventListener('dragleave', () => strip.classList.remove('drop-over'));
      strip.addEventListener('drop', () => strip.classList.remove('drop-over'));

      const bar = document.getElementById('djPeekResize');
      if (bar && bar.parentNode === main) main.insertBefore(strip, bar);
      else if (main.insertBefore) main.insertBefore(strip, root);
    }
    return strip;
  }

  function renderPlayerHead() {
    const strip = ensurePlayerStrip();
    if (!strip || !HX.h) return;
    const h = HX.h;
    const tabs = [
      ['in_session', 'Session Tracks & Cues'],
      ['songs', 'Songs & Sets'],
      ['files', 'File Browser'],
    ];
    strip._tabBar.replaceChildren(...tabs.map(([id, label]) => h('button', {
      type: 'button', role: 'tab', 'aria-selected': String(state.playerTab === id),
      class: state.playerTab === id ? 'active' : null,
      'data-player-tab': id,
      onclick: () => {
        state.playerTab = id;
        if (id === 'songs') refreshDjRecent(true);
        if (id === 'files' && HX.sounds && HX.sounds.load) HX.sounds.load();
        renderPlayerHead();
        renderPlayerBody();
      },
    }, label)));

    const acts = [];
    if (state.playerTab === 'in_session') {
      acts.push(h('button.dj-tp-btn' + (state.soloSwitch ? '.active' : ''), {
        type: 'button',
        title: 'Solo Switch: when active, clicking Play on any track exclusively solos it & jumps to its start (ideal for switching full songs/stems within one session)',
        onclick: () => { state.soloSwitch = !state.soloSwitch; renderPlayerHead(); renderPlayerBody(); },
      }, state.soloSwitch ? 'Solo Switch: ON' : 'Solo Switch'));
      acts.push(h('button.dj-tp-btn', {
        type: 'button',
        title: 'Drop a DJ Hot-Cue marker at the current playhead position',
        onclick: async () => {
          const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
          if (HX.locators && HX.locators.add) await HX.locators.add(beat, 'Cue ' + fmtBbt(beat));
          renderPlayerBody();
          updatePlayerFrame();
        },
      }, '+ Hot Cue'));
    } else if (state.playerTab === 'songs') {
      acts.push(h('button.dj-tp-btn', {
        type: 'button', title: 'Open a session from Finder',
        onclick: () => { if (HX.openOpenSetDialog) HX.openOpenSetDialog(); },
      }, 'Open Set…'));
      acts.push(h('button.dj-tp-btn', {
        type: 'button', title: 'Load the 128 BPM AI EDM Banger Demo session',
        onclick: () => { if (HX.openEdmDemoSession) HX.openEdmDemoSession(); },
      }, 'EDM Demo'));
    } else {
      acts.push(h('button.dj-tp-btn', {
        type: 'button', title: 'Pick any audio file (.wav, .mp3, .flac, .aiff, .m4a) from Finder and load it onto a track',
        onclick: async () => {
          if (!HX.pickPath || !HX.importAudio) return;
          const p = await HX.pickPath('audio');
          if (!p) return;
          const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
          const res = await HX.importAudio([p], { beat });
          if (res && res.imported && res.imported.length) {
            if (HX.sounds && HX.sounds.load) HX.sounds.load(true);
            state.playerTab = 'in_session';
            renderPlayerHead();
            renderPlayerBody();
          }
        },
      }, '+ Load Audio…'));
      acts.push(h('button.dj-tp-btn', {
        type: 'button', title: 'Toggle the full left Library sidebar (⌘⌥B)',
        onclick: () => { if (HX.toggleBrowser) HX.toggleBrowser(); },
      }, 'Library Sidebar'));
    }
    strip._actionsWrap.replaceChildren(...acts);
  }

  function renderPlayerBody() {
    const strip = ensurePlayerStrip();
    if (!strip || !_playerBodyEl || !HX.h) return;
    const h = HX.h;
    const s = sess();
    const q = (state.playerQuery || '').trim().toLowerCase();
    const matchQ = (txt) => !q || String(txt || '').toLowerCase().includes(q);

    if (state.playerTab === 'in_session') {
      const cues = collectSessionCues().filter((c) => matchQ(c.name));
      const scenes = ((s && Array.isArray(s.scenes)) ? s.scenes : []).map((sc, idx) => ({
        idx, name: (typeof sc === 'string' ? sc : (sc && sc.name)) || `Scene ${idx + 1}`,
      })).filter((sc) => matchQ(sc.name));
      const tracks = ((s && Array.isArray(s.tracks)) ? s.tracks : []).filter((t) => t && !t.isMaster && matchQ(t.name));

      const cueRows = [];
      cues.forEach((c) => {
        cueRows.push(h('div.dj-tp-row', {
          'data-cue-beat': String(c.beat),
          onclick: () => jumpAndPlay(c.beat, 0),
        },
          h('button.dj-tp-row-play', { type: 'button', title: 'Jump to cue and play', onclick: (e) => { e.stopPropagation(); jumpAndPlay(c.beat, 0); } }, '▶'),
          h('span.dj-tp-row-name', null, c.name),
          h('span.dj-tp-row-meta.mono', null, 'Bar ' + (Math.floor(c.beat / (barBeats() || 4)) + 1)),
          h('button.dj-tp-mini', {
            type: 'button', title: 'Loop this section',
            onclick: (e) => { e.stopPropagation(); jumpAndPlay(c.beat, c.len || barBeats() * 8); },
          }, '↻ Loop')));
      });
      scenes.forEach((sc) => {
        cueRows.push(h('div.dj-tp-row', {
          onclick: () => { if (HX.launchScene) HX.launchScene(sc.idx); },
        },
          h('button.dj-tp-row-play', { type: 'button', title: 'Launch Scene', onclick: (e) => { e.stopPropagation(); if (HX.launchScene) HX.launchScene(sc.idx); } }, '▶'),
          h('span.dj-tp-row-name', null, sc.name),
          h('span.dj-tp-row-meta.mono', null, 'Scene')));
      });
      if (!cueRows.length) {
        cueRows.push(h('div.dj-tp-empty', null, 'No markers or scenes yet — click "+ Hot Cue" to mark song sections or drop points.'));
      }

      const trackRows = tracks.map((t) => {
        const clips = Array.isArray(t.clips) ? t.clips : [];
        const firstBeat = clips.length ? Math.min(...clips.map((c) => c.start || 0)) : 0;
        const clipSummary = clips.length === 1 ? clips[0].name : (clips.length > 1 ? `${clips.length} clips · Bar ${Math.floor(firstBeat / (barBeats() || 4)) + 1}` : (t.isGroup ? 'Group Bus' : 'Empty'));
        return h('div.dj-tp-row' + ((HX.S && HX.S.ui && HX.S.ui.trackId === t.id) ? '.sel' : ''), {
          onclick: () => { if (HX.select) HX.select(t.id); renderPlayerBody(); },
          ondblclick: () => playSessionTrack(t),
        },
          h('button.dj-tp-row-play', {
            type: 'button',
            title: state.soloSwitch ? `Solo-switch & play ${t.name}` : `Jump to ${t.name} & play`,
            onclick: (e) => { e.stopPropagation(); playSessionTrack(t); },
          }, '▶'),
          h('i.dj-tp-dot', { style: { background: t.color || 'var(--acc)' } }),
          h('span.dj-tp-row-name', null, t.name),
          h('span.dj-tp-row-meta', null, clipSummary),
          h('button.dj-tp-sm' + (t.solo ? '.solo-on' : ''), {
            type: 'button', title: 'Solo / Cue track',
            onclick: (e) => { e.stopPropagation(); if (HX.edit) HX.edit({ trackId: t.id, param: 'solo' }, !t.solo, (!t.solo ? 'Solo ' : 'Unsolo ') + t.name); renderPlayerBody(); },
          }, 'S'),
          h('button.dj-tp-sm' + (t.mute ? '.mute-on' : ''), {
            type: 'button', title: 'Mute track',
            onclick: (e) => { e.stopPropagation(); if (HX.edit) HX.edit({ trackId: t.id, param: 'mute' }, !t.mute, (!t.mute ? 'Mute ' : 'Unmute ') + t.name); renderPlayerBody(); },
          }, 'M'));
      });
      if (!trackRows.length) {
        trackRows.push(h('div.dj-tp-empty', null, 'No matching tracks in this session.'));
      }

      _playerBodyEl.replaceChildren(
        h('div.dj-tp-split', null,
          h('div.dj-tp-col', null,
            h('div.dj-tp-col-h', null, `Cues, Sections & Scenes (${cues.length + scenes.length})`),
            h('div.dj-tp-list', null, ...cueRows)),
          h('div.dj-tp-col', null,
            h('div.dj-tp-col-h', null, `Session Tracks & Stems (${tracks.length})`),
            h('div.dj-tp-list', null, ...trackRows))));
      updatePlayerFrame();
      return;
    }

    if (state.playerTab === 'songs') {
      refreshDjRecent(false);
      const snaps = ((s && Array.isArray(s.snapshots)) ? s.snapshots : []).filter((sn) => matchQ(sn.name || sn));
      const recents = (_recentCache.recent || []).filter((r) => matchQ((r.name || '') + ' ' + (r.path || '')));
      const abletons = (_recentCache.ableton || []).filter((a) => matchQ((a.name || '') + ' ' + (a.path || '')));

      const snapRows = snaps.map((sn) => {
        const name = typeof sn === 'string' ? sn : (sn.name || 'Snapshot');
        const raw = (sn && sn.raw) || name;
        const isCur = !!(sn && sn.current) || (s && name === s.name);
        return h('div.dj-tp-row' + (isCur ? '.sel' : ''), {
          onclick: () => { if (!isCur && HX.switchSnapshot) HX.switchSnapshot(raw); },
        },
          h('span.dj-tp-row-name', null, name),
          h('span.dj-tp-row-meta', null, (sn && sn.when) || 'Snapshot'),
          isCur
            ? h('span.dj-tp-pill', null, 'Active')
            : h('button.dj-tp-mini', { type: 'button', onclick: (e) => { e.stopPropagation(); if (HX.switchSnapshot) HX.switchSnapshot(raw); } }, 'Switch'));
      });
      if (!snapRows.length) {
        snapRows.push(h('div.dj-tp-empty', null, 'No snapshots saved in this project folder yet.'));
      }

      const projRows = [];
      recents.forEach((item) => {
        projRows.push(h('div.dj-tp-row' + (item.current ? '.sel' : ''), {
          title: item.path,
          onclick: () => { if (!item.current && HX.menuSession) HX.menuSession({ op: 'open', path: item.path }); },
        },
          h('span.dj-tp-row-name', null, item.name || item.path),
          h('span.dj-tp-row-meta.mono', null, '.ardour'),
          item.current
            ? h('span.dj-tp-pill', null, 'Loaded')
            : h('button.dj-tp-mini', { type: 'button', onclick: (e) => { e.stopPropagation(); if (HX.menuSession) HX.menuSession({ op: 'open', path: item.path }); } }, 'Open')));
      });
      abletons.slice(0, 8).forEach((item) => {
        projRows.push(h('div.dj-tp-row', {
          title: item.path,
          onclick: () => { if (HX.importProject) HX.importProject(item.path, false); },
        },
          h('span.dj-tp-row-name', null, item.name),
          h('span.dj-tp-row-meta.mono', null, 'Ableton .als'),
          h('button.dj-tp-mini', { type: 'button', onclick: (e) => { e.stopPropagation(); if (HX.importProject) HX.importProject(item.path, false); } }, 'Import')));
      });
      if (!projRows.length) {
        projRows.push(h('div.dj-tp-empty', null, _recentCache.loading ? 'Scanning ~/Music/HypnoMix…' : 'Drop any .ardour or .als set here, or click "Open Set…".'));
      }

      _playerBodyEl.replaceChildren(
        h('div.dj-tp-split', null,
          h('div.dj-tp-col', null,
            h('div.dj-tp-col-h', null, `Snapshots in Session (${snaps.length})`),
            h('div.dj-tp-list', null, ...snapRows)),
          h('div.dj-tp-col', null,
            h('div.dj-tp-col-h', null, `Saved Songs & Ableton Sets (${projRows.length})`),
            h('div.dj-tp-list', null, ...projRows))));
      return;
    }

    if (HX.sounds && HX.sounds.load && !HX.sounds.data) HX.sounds.load();
    const B = HX.BROWSER || { items: {}, places: [] };
    const cats = [
      ['all', 'All Audio'],
      ['proj', 'This Project'],
      ['samples', 'Samples'],
      ['clips', 'Clips'],
      ['drums', 'Drums'],
      ['sounds', 'Sounds'],
      ['user', 'User Library'],
    ];
    if (HX.sounds && HX.sounds.data && Array.isArray(HX.sounds.data.places)) {
      HX.sounds.data.places.forEach((p) => {
        if (p && p.id && !cats.some((c) => c[0] === p.id)) cats.push([p.id, p.name || p.id]);
      });
    }
    const catKeys = state.playerCat === 'all' ? cats.slice(1).map((c) => c[0]) : [state.playerCat];
    const seen = new Set();
    const files = [];
    catKeys.forEach((ck) => {
      const list = (B.items && B.items[ck]) || [];
      list.forEach((raw) => {
        const it = typeof raw === 'string' ? { name: raw } : raw;
        if (!it || it.off || !it.id) return;
        if (seen.has(it.id)) return;
        if (!matchQ((it.name || '') + ' ' + (it.sub || '') + ' ' + (it.group || ''))) return;
        seen.add(it.id);
        files.push(it);
      });
    });

    const curPrevId = (HX.browserPreviewId && HX.browserPreviewId()) || null;
    const fileRows = files.slice(0, 180).map((it) => {
      const isPrev = curPrevId === it.id;
      const dur = Number.isFinite(it.seconds) ? fmtClock(it.seconds) : '';
      const meta = [it.sub, dur].filter(Boolean).join(' · ');
      return h('div.dj-tp-row' + (isPrev ? '.sel' : ''), {
        ondblclick: async () => {
          if (HX.browserPlace) {
            const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
            await HX.browserPlace(it, { beat });
            renderPlayerBody();
          }
        },
      },
        h('button.dj-tp-row-play' + (isPrev ? '.on' : ''), {
          type: 'button',
          title: isPrev ? 'Stop headphone preview' : 'Preview audio file',
          onclick: (e) => {
            e.stopPropagation();
            if (HX.playBrowserPreview) HX.playBrowserPreview(it);
            setTimeout(renderPlayerBody, 60);
          },
        }, isPrev ? '■' : '▶'),
        h('span.dj-tp-row-name', null, it.name),
        h('span.dj-tp-row-meta.mono', null, meta),
        h('button.dj-tp-mini', {
          type: 'button',
          title: 'Add to session on a new track & start playing',
          onclick: async (e) => {
            e.stopPropagation();
            if (!HX.browserPlace) return;
            const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
            const r = await HX.browserPlace(it, { beat });
            if (r && r.imported && r.imported.length) {
              const sNow = sess();
              const newest = sNow && Array.isArray(sNow.tracks) ? sNow.tracks[sNow.tracks.length - 1] : null;
              if (newest) playSessionTrack(newest);
            }
          },
        }, '+ Load & Play'));
    });
    if (!fileRows.length) {
      fileRows.push(h('div.dj-tp-empty', null, 'No audio files matched — click "+ Load Audio…" above or drag & drop .wav / .mp3 / .flac / .aiff files from Finder.'));
    }

    _playerBodyEl.replaceChildren(
      h('div.dj-tp-files-wrap', null,
        h('div.dj-tp-cats', null, ...cats.map(([cid, clbl]) => h('button', {
          type: 'button',
          class: state.playerCat === cid ? 'active' : null,
          onclick: () => { state.playerCat = cid; renderPlayerBody(); },
        }, clbl))),
        h('div.dj-tp-list', null, ...fileRows)));
  }

  function updatePlayerFrame() {
    if ((typeof document !== 'undefined' && document.hidden) || !inDj() || state.peek !== 'player') return;
    const s = sess();
    if (!s) return;
    const beat = typeof HX.pos === 'function' ? HX.pos() : 0;
    const maxBeat = Math.max(barBeats() * 4, s.lengthBeats || 128);
    const pct = Math.max(0, Math.min(100, (beat / maxBeat) * 100));
    const pctStr = pct.toFixed(2) + '%';
    if (_playerScrubFill && _playerScrubFill.style.width !== pctStr) _playerScrubFill.style.width = pctStr;
    const playing = !!(HX.T && HX.T.playing);
    if (_playerPlayBtn) {
      const want = playing ? '■' : '▶';
      if (_playerPlayBtn.textContent !== want) _playerPlayBtn.textContent = want;
      _playerPlayBtn.classList.toggle('playing', playing);
    }
    const sec = HX.beatsToSec ? HX.beatsToSec(beat) : (beat * 60 / tempo());
    const totSec = HX.beatsToSec ? HX.beatsToSec(maxBeat) : (maxBeat * 60 / tempo());
    if (_playerPosEl) {
      const posTxt = `${fmtBbt(beat)} · ${fmtClock(sec)} / ${fmtClock(totSec)}`;
      if (_playerPosEl.textContent !== posTxt) _playerPosEl.textContent = posTxt;
    }
    const cues = collectSessionCues();
    let activeCue = null;
    for (let i = cues.length - 1; i >= 0; i--) {
      if (beat + 0.05 >= cues[i].beat) { activeCue = cues[i]; break; }
    }
    if (_playerCuePill) {
      const label = activeCue ? `${s.name || 'Session'} · ${activeCue.name}` : (s.name || 'Session');
      if (_playerCuePill.textContent !== label) _playerCuePill.textContent = label;
    }
    if (_playerTickWrap && _playerTickWrap._cueCount !== cues.length) {
      _playerTickWrap._cueCount = cues.length;
      if (HX.h) {
        _playerTickWrap.replaceChildren(...cues.map((c) => HX.h('i.dj-tp-tick', {
          title: c.name,
          style: { left: Math.max(0, Math.min(99.5, (c.beat / maxBeat) * 100)).toFixed(2) + '%' },
        })));
      }
    }
  }
  HX.openDjPlayer = function (subTab) {
    if (subTab) state.playerTab = subTab;
    setPeek('player');
  };

  const DJ_SES_DEFAULT_H = 260;
  const DJ_SES_MIN_H = 176;

  function djPeekBounds(peek) {
    const mode = peek || state.peek;
    const main = document.getElementById('main');
    const mainH = main && main.getBoundingClientRect ? main.getBoundingClientRect().height : 0;
    const resBar = document.getElementById('djPeekResize');
    const resH = (resBar && resBar.offsetHeight) || 6;
    const baseMin = mode === 'arrange' ? arrangePeekMinH() : (mode === 'player' ? 148 : DJ_SES_MIN_H);
    const defaultH = mode === 'arrange' ? Math.max(baseMin, 180) : (mode === 'player' ? 220 : DJ_SES_DEFAULT_H);
    if (!mainH || mainH <= 0) {
      return { minH: baseMin, maxH: Math.max(baseMin, 420), defaultH };
    }
    const minDjH = Math.min(240, Math.round(mainH * 0.42));
    const availMax = Math.max(108, Math.round(mainH - minDjH - resH));
    const maxH = Math.max(108, Math.min(availMax, Math.round(mainH * 0.65)));
    const minH = Math.min(baseMin, maxH);
    return { minH, maxH, defaultH: Math.max(minH, Math.min(maxH, defaultH)) };
  }

  function applyClampedPeekHeight(peek) {
    const mode = peek || state.peek;
    if (mode === 'off') return;
    const main = document.getElementById('main');
    if (!main || !main.style || !main.style.setProperty) return;
    const spec = mode === 'arrange'
      ? { cssVar: '--dj-peek-arr-h', prefKey: 'djPeekArrH' }
      : (mode === 'player'
        ? { cssVar: '--dj-peek-plr-h', prefKey: 'djPeekPlrH' }
        : { cssVar: '--dj-peek-ses-h', prefKey: 'djPeekSesH' });
    const bounds = djPeekBounds(mode);
    const saved = HX.prefs && HX.prefs.get(spec.prefKey, null);
    if (saved != null && Number.isFinite(Number(saved)) && Number(saved) > 0) {
      const clamped = Math.round(Math.max(bounds.minH, Math.min(bounds.maxH, Number(saved))));
      main.style.setProperty(spec.cssVar, clamped + 'px');
    } else if (main.style.getPropertyValue) {
      const cur = parseFloat(main.style.getPropertyValue(spec.cssVar));
      if (Number.isFinite(cur) && cur > 0) {
        const clamped = Math.round(Math.max(bounds.minH, Math.min(bounds.maxH, cur)));
        main.style.setProperty(spec.cssVar, clamped + 'px');
      }
    }
  }

  function ensureDjInlineStyle() {
    if (typeof document === 'undefined' || !document.head || typeof document.head.appendChild !== 'function') return;
    if (document.getElementById && document.getElementById('hxDjInlineStyle')) return;
    if (typeof document.createElement !== 'function') return;
    const stEl = document.createElement('style');
    stEl.id = 'hxDjInlineStyle';
    stEl.textContent = [
      '.app[data-view="dj"] .view-session .cue-strip, .app[data-view="dj"] .view-session .cue-props { display: none !important; }',
      '.app[data-view="dj"][data-dj-peek="session"] #viewSession { height: var(--dj-peek-ses-h, clamp(176px, 28vh, 260px)); min-height: min(220px, 42%); max-height: calc(100% - 200px); flex: 0 0 var(--dj-peek-ses-h, clamp(176px, 28vh, 260px)); }',
      '.dj-delay-src { display: flex; gap: 4px; width: 100%; justify-content: center; margin-top: 2px; }',
      '.dj-delay-src button { flex: 1 1 0; font-size: 11px; padding: 3px 6px; min-height: 24px; border-radius: 5px; cursor: pointer; }',
      '@media (max-width: 859px) { .dj-bar .dj-wide-btn { display: none !important; } }',
    ].join('\n');
    document.head.appendChild(stEl);
  }

  function syncSessionCueStripVisibility() {
    if (typeof document === 'undefined' || !document.getElementById) return;
    const sesEl = document.getElementById('viewSession');
    if (!sesEl || !sesEl.querySelectorAll) return;
    const hideCue = inDjView();
    sesEl.querySelectorAll('.cue-strip, .cue-props').forEach((el) => {
      el.hidden = hideCue;
    });
  }

  function ensurePeekResizer() {
    ensureDjInlineStyle();
    const main = document.getElementById('main');
    const root = document.getElementById('viewDj');
    if (!main || !root) return null;
    let bar = document.getElementById('djPeekResize');
    if (!bar) {
      bar = HX.h('div#djPeekResize.dj-peek-resize', {
        role: 'separator',
        'aria-orientation': 'horizontal',
        'aria-label': 'Resize top arrangement, session, or track player strip',
        title: 'Drag to show more tracks, files, or song sections · Double-click to snap to default',
        'data-info': 'Drag up or down to resize the top Arrange / Session / Tracks & Files strip · double-click to snap back',
      });
      if (main.insertBefore) main.insertBefore(bar, root);
      ['arrange', 'session', 'player'].forEach((m) => applyClampedPeekHeight(m));
      const peekSpec = () => {
        if (state.peek === 'arrange') return { id: 'viewArrange', mode: 'arrange', cssVar: '--dj-peek-arr-h', prefKey: 'djPeekArrH', isArr: true };
        if (state.peek === 'player') return { id: 'djPlayerStrip', mode: 'player', cssVar: '--dj-peek-plr-h', prefKey: 'djPeekPlrH', isArr: false };
        return { id: 'viewSession', mode: 'session', cssVar: '--dj-peek-ses-h', prefKey: 'djPeekSesH', isArr: false };
      };
      bar.addEventListener('pointerdown', (e) => {
        if (e.button !== 0 || state.peek === 'off') return;
        e.preventDefault();
        const spec = peekSpec();
        const target = document.getElementById(spec.id);
        if (!target) return;
        const startY = e.clientY;
        const startH = target.getBoundingClientRect().height;
        const { minH, maxH } = djPeekBounds(spec.mode);
        bar.classList.add('dragging');
        const mv = (ev) => {
          const next = Math.round(Math.max(minH, Math.min(maxH, startH + (ev.clientY - startY))));
          if (main.style && main.style.setProperty) main.style.setProperty(spec.cssVar, next + 'px');
          if (spec.isArr) {
            if (HX.scrollArrangeToMaster) HX.scrollArrangeToMaster();
            if (HX.arrange) HX.arrange.dirty = true;
          }
        };
        const up = () => {
          bar.classList.remove('dragging');
          window.removeEventListener('pointermove', mv);
          window.removeEventListener('pointerup', up);
          window.removeEventListener('pointercancel', up);
          const finalH = Math.round(target.getBoundingClientRect().height);
          if (HX.prefs) HX.prefs.set(spec.prefKey, finalH);
          if (spec.isArr) {
            if (HX.scrollArrangeToMaster) HX.scrollArrangeToMaster();
            if (HX.arrange) HX.arrange.dirty = true;
          }
        };
        window.addEventListener('pointermove', mv);
        window.addEventListener('pointerup', up);
        window.addEventListener('pointercancel', up);
      });
      bar.addEventListener('dblclick', () => {
        if (state.peek === 'off') return;
        const spec = peekSpec();
        if (main.style && main.style.removeProperty) {
          main.style.removeProperty(spec.cssVar);
        }
        if (HX.prefs) HX.prefs.set(spec.prefKey, null);
        if (spec.isArr) focusMasterInArrangePeek();
      });
    }
    ensurePlayerStrip();
    syncSessionCueStripVisibility();
    return bar;
  }

  function focusMasterInArrangePeek() {
    if (state.peek !== 'arrange') return;
    const rafFn = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    rafFn(() => {
      const main = document.getElementById('main');
      const bounds = djPeekBounds('arrange');
      if (main && main.style && main.style.setProperty) {
        main.style.setProperty('--dj-peek-arr-min', bounds.minH + 'px');
        const saved = HX.prefs && HX.prefs.get('djPeekArrH', null);
        const targetH = (saved != null && Number.isFinite(Number(saved)) && Number(saved) > 0)
          ? Math.round(Math.max(bounds.minH, Math.min(bounds.maxH, Number(saved))))
          : bounds.minH;
        main.style.setProperty('--dj-peek-arr-h', targetH + 'px');
      }
      if (HX.arrange) HX.arrange.dirty = true;
      if (HX.scrollArrangeToMaster) HX.scrollArrangeToMaster();
    });
  }

  function setPeek(mode) {
    state.peek = mode;
    const app = document.getElementById('app');
    if (app) app.dataset.djPeek = mode;
    if (HX.arrange) HX.arrange.dirty = true;
    syncSessionCueStripVisibility();
    render();
    if (mode === 'arrange') focusMasterInArrangePeek();
    if (mode === 'session') {
      applyClampedPeekHeight('session');
      syncSessionCueStripVisibility();
    }
    if (HX.emit) HX.emit('dj-peek', mode);
    if (mode === 'player') {
      applyClampedPeekHeight('player');
      renderPlayerHead();
      renderPlayerBody();
      updatePlayerFrame();
    }
  }

  /* ── Ableton Live–style Macro Mapping: map any DJ knob to one or more Device View parameters ── */
  function setMapMode(on, armedKnobId) {
    state.mapMode = !!on;
    state.mappingKnob = state.mapMode ? (armedKnobId || state.mappingKnob || 'macro_1') : null;
    const app = document.getElementById('app');
    if (app) {
      app.classList.toggle('dj-map-mode', state.mapMode);
      if (state.mapMode && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
    }
    if (state.mapMode && HX.S && HX.S.ui) {
      HX.S.ui.bottom = 'devices';
      if (HX.emit) HX.emit('bottom');
    }
    render();
    if (HX.renderDevices) HX.renderDevices();
  }

  let _syncingDjToDevice = false;

  /* Map built-in DJ controls directly to matching device parameters in the bottom Device Chain
     so moving any DJ knob/fader visibly turns its linked device knob(s) live (both on Entrancer and stock devices). */
  const BUILTIN_DEV_PARAM_RULES = {
    reverb_mix:   [{ dev: /entrancer/i, param: /reverb.*mix|rev.*mix/i }, { dev: /reverb/i, param: /mix|wet|level/i }],
    reverb_size:  [{ dev: /entrancer/i, param: /reverb.*size|rev.*size/i }, { dev: /reverb/i, param: /decay|size|room|time/i }],
    washout:      [{ dev: /entrancer/i, param: /washout/i }, { dev: /reverb/i, param: /mix|wet/i }, { dev: /reverb/i, param: /decay|size/i }],
    delay_mix:    [{ dev: /entrancer/i, param: /delay.*mix/i }, { dev: /delay/i, param: /mix|wet|level/i }],
    delay_fb:     [{ dev: /entrancer/i, param: /delay.*fb|feedback/i }, { dev: /delay/i, param: /fb|feedback|regen/i }],
    filter_pos:   [{ dev: /entrancer/i, param: /filter.*pos|filter/i }, { dev: /eq|filter/i, param: /high|hi|freq|cutoff|low|lo/i }],
    filter_mix:   [{ dev: /entrancer/i, param: /filter.*wet|filter.*mix/i }],
    filter_res:   [{ dev: /entrancer/i, param: /res/i }, { dev: /eq|filter/i, param: /\bq\b|res|peak/i }],
    filter_drift: [{ dev: /entrancer/i, param: /drift/i }, { dev: /eq|filter/i, param: /mid|freq|mod/i }],
    phaser_mix:   [{ dev: /entrancer/i, param: /phaser/i }, { dev: /phaser|chorus|flang|mod/i, param: /mix|depth|wet/i }],
    width_mod:    [{ dev: /entrancer/i, param: /width/i }, { dev: /utility|stereo|chorus|entrancer/i, param: /width|spread|stereo/i }],
    pump_depth:   [{ dev: /entrancer/i, param: /pump/i }, { dev: /sidechain|comp|dyn/i, param: /depth|ratio|thresh|duck|mix/i }],
    saturation:   [{ dev: /entrancer/i, param: /warmth|sat/i }, { dev: /sat|drive|tape|dist|warm|comp/i, param: /drive|sat|warm|gain|makeup/i }],
    distortion:   [{ dev: /entrancer/i, param: /warmth|dist/i }, { dev: /dist|sat|drive|tape/i, param: /drive|dist|amount|gain/i }],
    gate_depth:   [{ dev: /entrancer/i, param: /trance\s*gate|gate/i }, { dev: /gate|tremolo|chop/i, param: /depth|mix|amount/i }],
    warmth:       [{ dev: /entrancer/i, param: /warmth/i }, { dev: /sat|tape|warm|comp|limiter/i, param: /drive|warm|makeup|ceiling|gain/i }],
    mix:          [{ dev: /entrancer/i, param: /^mix$|dry.*wet/i }, { dev: /limiter|comp|eq/i, param: /mix|wet|ceiling|out/i }],
    trance:       [{ dev: /entrancer/i, param: /trance/i }, { dev: /limiter|comp|reverb|eq/i, param: /ceiling|thresh|mix|gain/i }],
    iso_low:      [{ dev: /eq/i, param: /low|lo|bass|sub/i }],
    iso_mid:      [{ dev: /eq/i, param: /mid/i }],
    iso_high:     [{ dev: /eq/i, param: /high|hi|air|treble/i }],
    keep_lows_hz: [{ dev: /eq|filter/i, param: /low.*cut|hpf|hp|sub|freq/i }],
  };

  function resolveDefaultTarget(paramId) {
    const s = sess();
    if (!s) return { targetTrack: null, matchRe: null };
    const all = HX.allTracks ? HX.allTracks() : [];
    let targetTrack = null, matchRe = null;
    if (state.connected && link.trackId != null) {
      targetTrack = HX.track ? HX.track(link.trackId) : all.find(t => t && t.id === link.trackId);
      matchRe = /entrancer/i;
    }
    if (!targetTrack) {
      if (/^(reverb_mix|reverb_size|washout)$/.test(paramId)) {
        targetTrack = (s.returns || []).find(t => /reverb/i.test(t.name)) || s.master;
        matchRe = /reverb|entrancer/i;
      } else if (/^(delay_mix|delay_fb)$/.test(paramId)) {
        targetTrack = (s.returns || []).find(t => /delay/i.test(t.name)) || all.find(t => (t.devices || []).some(d => /delay/i.test(d.name))) || s.master;
        matchRe = /delay|entrancer/i;
      } else if (/^(warmth|saturation|distortion)$/.test(paramId)) {
        targetTrack = all.find(t => (t.devices || []).some(d => /dist|sat|warm|drive|tape/i.test(d.name))) || s.master;
        matchRe = /dist|sat|warm|drive|tape|comp|entrancer/i;
      } else if (paramId === 'pump_depth') {
        targetTrack = all.find(t => (t.devices || []).some(d => /sidechain/i.test(d.name))) || s.master;
        matchRe = /sidechain|comp|entrancer/i;
      } else if (/^(filter_pos|filter_res|filter_drift|iso_low|iso_mid|iso_high|keep_lows_hz)$/.test(paramId)) {
        targetTrack = busTrack(state.bus) || (state.bus === 'master' ? s.master : all.find(t => BUS_MATCH[state.bus] && BUS_MATCH[state.bus].test(t.name || ''))) || s.master;
        matchRe = /entrancer|eq|filter|limiter/i;
      } else {
        targetTrack = busTrack(state.bus) || s.master;
        matchRe = /entrancer|phaser|chorus|limiter|comp|eq/i;
      }
    }
    return { targetTrack, matchRe };
  }

  function setDeviceParamNorm(tr, dev, devIdx, p, paramIdx, pNorm, skipEngineIfEntrancer) {
    if (!tr || !dev || !p) return;
    const clampedN = Math.max(0, Math.min(1, pNorm));
    let targetVal;
    if (p.log && p.min > 0 && p.max > p.min) {
      targetVal = p.min * Math.pow(p.max / p.min, clampedN);
    } else {
      targetVal = p.min + clampedN * (p.max - p.min);
    }
    targetVal = p.labels || p.step ? Math.round(targetVal) : Math.round(targetVal * 1000) / 1000;
    const op = Object.assign(
      { trackId: tr.id, param: 'devParam', key: [devIdx, paramIdx], realIndex: p.realIndex },
      dev.real ? { pluginIndex: dev.index } : null
    );
    _syncingDjToDevice = true;
    try {
      if (skipEngineIfEntrancer && dev.real && /entrancer/i.test(dev.name || '')) {
        /* Entrancer already receives its live MCP call via syncEngine(); mirror immediately to UI device knobs */
        p.v = targetVal;
        if (HX.emit) HX.emit('param', op);
      } else if (HX.live) {
        HX.live(op, targetVal);
      } else {
        p.v = targetVal;
        if (HX.emit) HX.emit('param', op);
      }
    } finally {
      _syncingDjToDevice = false;
    }
  }

  function applyMacroMappings(knobSpec, val) {
    if (!knobSpec) return;
    const span = knobSpec.max - knobSpec.min || 1;
    const norm = Math.max(0, Math.min(1, (val - knobSpec.min) / span));
    const list = state.macroMap && state.macroMap[knobSpec.id];
    let updatedAny = false;
    if (list && list.length) {
      list.forEach((m) => {
        const tr = HX.track ? HX.track(m.trackId) : null;
        const dev = tr && tr.devices && tr.devices[m.devIdx];
        const p = dev && dev.params && dev.params[m.paramIdx];
        if (!p) return;
        const lo = (Number.isFinite(m.minPct) ? m.minPct : 0) / 100;
        const hi = (Number.isFinite(m.maxPct) ? m.maxPct : 100) / 100;
        setDeviceParamNorm(tr, dev, m.devIdx, p, m.paramIdx, lo + norm * (hi - lo), false);
        updatedAny = true;
      });
    }
    /* Also mirror built-in DJ controls directly to their linked device parameters (Entrancer or matched stock device) */
    const { targetTrack, matchRe } = resolveDefaultTarget(knobSpec.id);
    const rules = BUILTIN_DEV_PARAM_RULES[knobSpec.id];
    if (targetTrack && targetTrack.devices && targetTrack.devices.length) {
      /* 1. Exact Entrancer engine param mirror if Entrancer is on the track */
      const entIdx = targetTrack.devices.findIndex((d) => /entrancer/i.test(d.name || ''));
      const engEntry = ENGINE_MAP.find((x) => x[0] === knobSpec.id);
      let entUpdated = false;
      if (entIdx >= 0 && engEntry) {
        const entDev = targetTrack.devices[entIdx];
        const pi = (entDev.params || []).findIndex((pp, idx) => (pp.realIndex != null ? pp.realIndex : idx) === engEntry[1]);
        if (pi >= 0) {
          const p = entDev.params[pi];
          const rawV = engEntry[2] ? engEntry[2](val) : val;
          const pSpan = (p.max - p.min) || 1;
          setDeviceParamNorm(targetTrack, entDev, entIdx, p, pi, (rawV - p.min) / pSpan, true);
          updatedAny = true;
          entUpdated = true;
        }
      }
      /* 2. Stock / demo device parameter link (offline mock devices only; never clobber real companion LV2s/limiters when Entrancer is linked) */
      if (rules && entIdx < 0 && !state.connected) {
        for (const rule of rules) {
          targetTrack.devices.forEach((dev, di) => {
            if (dev && dev.real) return;
            if (!rule.dev.test(dev.name || '') && !(matchRe && matchRe.test(dev.name || ''))) return;
            (dev.params || []).forEach((pp, pi) => {
              if (!rule.param.test(pp.n || pp.l || pp.k || '')) return;
              setDeviceParamNorm(targetTrack, dev, di, pp, pi, norm, true);
              updatedAny = true;
            });
          });
        }
      }
      /* 3. Fallback: offline mock devices only */
      if (!updatedAny && entIdx < 0 && !state.connected && matchRe) {
        const di = targetTrack.devices.findIndex((d) => d && !d.real && matchRe.test(d.name || ''));
        if (di >= 0 && targetTrack.devices[di].params && targetTrack.devices[di].params[0]) {
          setDeviceParamNorm(targetTrack, targetTrack.devices[di], di, targetTrack.devices[di].params[0], 0, norm, true);
        }
      }
    }
  }

  HX.djMacroMap = {
    isArmed() { return !!(state.mapMode && state.mappingKnob); },
    mappedLabel(trackId, devIdx, paramIdx) {
      for (const k of KNOBS) {
        const list = state.macroMap[k.id] || [];
        if (list.some((m) => m.trackId === trackId && m.devIdx === devIdx && m.paramIdx === paramIdx)) {
          return knobLabel(k);
        }
      }
      return null;
    },
    bind(t, d, di, p, pi) {
      const kid = state.mappingKnob;
      if (!kid || !t || !d || !p) return;
      const k = KNOBS.find((x) => x.id === kid);
      const list = state.macroMap[kid] = state.macroMap[kid] || [];
      const exists = list.find((m) => m.trackId === t.id && m.devIdx === di && m.paramIdx === pi);
      if (!exists) {
        list.push({
          trackId: t.id, trackName: t.name, devIdx: di, devName: d.name,
          paramIdx: pi, paramName: p.n, minPct: 0, maxPct: 100,
        });
        saveMacroMap();
      }
      if (k) applyMacroMappings(k, state[kid]);
      if (HX.toast) HX.toast(`Mapped "${k ? knobLabel(k) : kid}" → ${t.name} · ${d.name} · ${p.n}`, 2600);
      render();
      if (HX.renderDevices) HX.renderDevices();
    },
  };

  let editPop = null;
  let editPopPrevFocus = null;
  let _closeEditPop = null;
  function closeKnobEditor(restoreFocus) {
    if (_closeEditPop) { _closeEditPop(); _closeEditPop = null; }
    if (editPop) { editPop.remove(); editPop = null; }
    const back = editPopPrevFocus;
    editPopPrevFocus = null;
    if (restoreFocus && back && typeof back.focus === 'function') {
      try { back.focus(); } catch (_) {}
    }
  }
  function openKnobEditor(k, anchor) {
    const prev = anchor || (typeof document !== 'undefined' ? document.activeElement : null);
    closeKnobEditor(false);
    editPopPrevFocus = prev;
    const h = HX.h;
    const maps = state.macroMap[k.id] = state.macroMap[k.id] || [];
    const nameInp = h('input.dj-edit-inp', {
      type: 'text', value: knobLabel(k), placeholder: k.label, 'aria-label': 'Knob name',
      oninput: (e) => {
        const v = e.target.value.trim();
        if (v && v !== k.label) state.customLabels[k.id] = v;
        else delete state.customLabels[k.id];
        saveCustomLabels();
        const lblEl = document.querySelector(`[data-learn="${k.id}"] .dj-knob-name`);
        if (lblEl) lblEl.textContent = knobLabel(k);
      },
    });
    const listEl = h('div.dj-edit-list');
    const renderMaps = () => {
      listEl.replaceChildren();
      if (!maps.length) {
        listEl.append(h('div.dj-edit-empty', null, 'Not mapped to a custom device parameter yet. Click "Pick in Device View" or choose one below.'));
        return;
      }
      maps.forEach((m, mi) => {
        const minIn = h('input.dj-edit-pct', {
          type: 'number', min: '0', max: '100', value: String(m.minPct ?? 0), 'aria-label': 'Min %',
          onchange: (e) => { m.minPct = Math.max(0, Math.min(100, parseInt(e.target.value, 10) || 0)); saveMacroMap(); applyMacroMappings(k, state[k.id]); },
        });
        const maxIn = h('input.dj-edit-pct', {
          type: 'number', min: '0', max: '100', value: String(m.maxPct ?? 100), 'aria-label': 'Max %',
          onchange: (e) => { m.maxPct = Math.max(0, Math.min(100, parseInt(e.target.value, 10) || 100)); saveMacroMap(); applyMacroMappings(k, state[k.id]); },
        });
        listEl.append(h('div.dj-edit-map-row', null,
          h('span.dj-edit-map-name', { title: `${m.trackName || m.trackId} · ${m.devName} · ${m.paramName}` }, `${m.devName} · ${m.paramName}`),
          h('span.dj-edit-range', null, minIn, '–', maxIn, '%'),
          h('button.dj-edit-rm', {
            type: 'button', title: 'Remove mapping', 'aria-label': 'Remove mapping',
            onclick: () => { maps.splice(mi, 1); saveMacroMap(); renderMaps(); render(); if (HX.renderDevices) HX.renderDevices(); },
          }, '×')));
      });
    };
    renderMaps();

    /* Quick dropdown of all devices/parameters across session tracks */
    const sel = h('select.dj-edit-sel', { 'aria-label': 'Quick map to device parameter' }, h('option', { value: '' }, '+ Map to device parameter…'));
    const allTrks = HX.allTracks ? HX.allTracks() : [];
    allTrks.forEach((tr) => {
      (tr.devices || []).forEach((dev, di) => {
        (dev.params || []).forEach((p, pi) => {
          sel.append(h('option', { value: JSON.stringify([tr.id, di, pi]) }, `${tr.name} · ${dev.name} · ${p.n}`));
        });
      });
    });
    sel.onchange = () => {
      if (!sel.value) return;
      try {
        const [tid, di, pi] = JSON.parse(sel.value);
        const tr = HX.track ? HX.track(tid) : null;
        const dev = tr && tr.devices && tr.devices[di];
        const p = dev && dev.params && dev.params[pi];
        if (tr && dev && p) {
          state.mappingKnob = k.id;
          HX.djMacroMap.bind(tr, dev, di, p, pi);
          renderMaps();
        }
      } catch (e) {}
      sel.value = '';
    };

    const pickBtn = h('button.dj-edit-btn.primary', {
      type: 'button',
      onclick: () => { closeKnobEditor(); setMapMode(true, k.id); if (HX.toast) HX.toast(`Click any parameter in Device View below to map "${knobLabel(k)}"`, 3000); },
    }, 'Pick in Device View');
    const addFxBtn = h('button.dj-edit-btn', {
      type: 'button',
      onclick: (e) => {
        e.stopPropagation();
        const tr = busTrack(state.bus) || (sess() && sess().master) || (HX.track && HX.track(HX.S && HX.S.ui && HX.S.ui.trackId));
        const app = document.getElementById('app');
        if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
        if (tr && HX.select) HX.select(tr.id);
        if (HX.openDevicePicker) HX.openDevicePicker(tr, addFxBtn);
      },
    }, '+ Add Device');

    /* ── Hypnotizer-style Per-Knob Advanced Settings & Presets ── */
    const kPresets = k.isCustom ? [] : (KNOB_PRESETS[k.id] || []);
    const lim = getKnobLimits(k);
    const curAutoStyle = (state.knobAutoStyle && state.knobAutoStyle[k.id]) || 'smooth';
    const curSpd = getKnobAutoSpeed(k.id);
    const curWet = (state.knobWet && state.knobWet[k.id] != null) ? +state.knobWet[k.id] : (RECOMMENDED_KNOB_WET[k.id] ?? 1.0);

    const advSec = h('div.dj-edit-adv', null,
      kPresets.length ? h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Knob Presets'),
        h('div.dub-adv-pills', null, kPresets.map((pr) =>
          h('button', {
            type: 'button',
            class: 'dub-pill' + ((state.knobPresets && state.knobPresets[k.id] === pr.id) ? ' on' : ''),
            onclick: () => { applyKnobPreset(k.id, pr.id); openKnobEditor(k, anchor); },
          }, pr.label)))) : null,
      !k.isCustom ? h('div.dub-adv-sec', null,
        h('div.dub-adv-row', null,
          h('span.dub-adv-lbl', null, 'Wet / Dry'),
          h('span.mono', { id: 'djAdvWetVal' }, `${Math.round(curWet * 100)}%`)),
        h('input.dub-adv-rng', {
          type: 'range', min: '0', max: '1', step: '0.01', value: String(curWet),
          oninput: (e) => {
            const v = +e.target.value;
            if (!state.knobWet) state.knobWet = {};
            state.knobWet[k.id] = v;
            const el = document.getElementById('djAdvWetVal');
            if (el) el.textContent = `${Math.round(v * 100)}%`;
            pushState();
          },
        })) : null,
      h('div.dub-adv-sec', null,
        h('div.dub-adv-lbl', null, 'Auto Mode Curve'),
        h('div.dub-adv-pills', null,
          h('button', {
            type: 'button',
            class: 'dub-pill' + (curAutoStyle === 'smooth' ? ' on' : ''),
            onclick: () => {
              if (!state.knobAutoStyle) state.knobAutoStyle = {};
              state.knobAutoStyle[k.id] = 'smooth';
              openKnobEditor(k, anchor);
            },
          }, 'Smooth Slow-Mo'),
          h('button', {
            type: 'button',
            class: 'dub-pill' + (curAutoStyle === 'rhythmic' ? ' on' : ''),
            title: 'Hypnotizer Rhythmic Pump: locks to min (1/1) on downbeats and surges on upbeats (peaking on last upbeat)',
            onclick: () => {
              if (!state.knobAutoStyle) state.knobAutoStyle = {};
              state.knobAutoStyle[k.id] = 'rhythmic';
              if (!state.slowMoKnobs) state.slowMoKnobs = {};
              state.slowMoKnobs[k.id] = true;
              if (!state.slowMo) setSlowMo(true);
              openKnobEditor(k, anchor);
            },
          }, '⚡ Rhythmic 1/1 → Upbeat')),
        curAutoStyle === 'rhythmic' ? h('div', { style: { marginTop: '6px' } },
          h('div.dub-adv-row', null,
            h('span', null, 'Last Upbeat Push'),
            h('span.mono', { id: 'djAdvRPush' }, `${Math.round((state.rhythmicLastUpbeat ?? 0.9) * 100)}%`)),
          h('input.dub-adv-rng', {
            type: 'range', min: '0', max: '1', step: '0.01', value: String(state.rhythmicLastUpbeat ?? 0.9),
            oninput: (e) => {
              state.rhythmicLastUpbeat = +e.target.value;
              const el = document.getElementById('djAdvRPush');
              if (el) el.textContent = `${Math.round(state.rhythmicLastUpbeat * 100)}%`;
            },
          }),
          h('div.dub-adv-row', null,
            h('span', null, '1/1 Rest'),
            h('span.mono', { id: 'djAdvRRest' }, `${Math.round((state.rhythmicRest ?? 0.22) * 100)}%`)),
          h('input.dub-adv-rng', {
            type: 'range', min: '0', max: '0.85', step: '0.01', value: String(state.rhythmicRest ?? 0.22),
            oninput: (e) => {
              state.rhythmicRest = +e.target.value;
              const el = document.getElementById('djAdvRRest');
              if (el) el.textContent = `${Math.round(state.rhythmicRest * 100)}%`;
            },
          }),
          h('div.dub-adv-pills', { style: { marginTop: '4px' } },
            h('button', {
              type: 'button',
              class: 'dub-pill' + ((state.rhythmicReturn || '1&3') === '1&3' ? ' on' : ''),
              onclick: () => { state.rhythmicReturn = '1&3'; openKnobEditor(k, anchor); },
            }, 'Return 1/1: Beats 1 & 3'),
            h('button', {
              type: 'button',
              class: 'dub-pill' + (state.rhythmicReturn === '1' ? ' on' : ''),
              onclick: () => { state.rhythmicReturn = '1'; openKnobEditor(k, anchor); },
            }, 'Return 1/1: Beat 1'))) : null),
      h('div.dub-adv-sec', null,
        h('div.dub-adv-row', null,
          h('span.dub-adv-lbl', null, 'Arc Limits & Auto Speed'),
          h('button.dub-pill', { type: 'button', onclick: () => { setKnobLimits(k.id, k.min, k.max); setKnobAutoSpeed(k.id, 1.0); openKnobEditor(k, anchor); } }, 'Reset')),
        h('div.dub-adv-row', { style: { gap: '6px' } },
          h('input.dub-adv-num', {
            type: 'number', step: '0.05', min: String(k.min), max: String(k.max), value: String(lim.min),
            onchange: (e) => setKnobLimits(k.id, +e.target.value, lim.max),
          }),
          h('span', null, 'to'),
          h('input.dub-adv-num', {
            type: 'number', step: '0.05', min: String(k.min), max: String(k.max), value: String(lim.max),
            onchange: (e) => setKnobLimits(k.id, lim.min, +e.target.value),
          })),
        h('div.dub-adv-row', { style: { marginTop: '5px' } },
          h('span', null, 'Speed'),
          h('span.mono', { id: 'djAdvSpdVal' }, `${curSpd.toFixed(2).replace(/\.00$/, '')}×`)),
        h('input.dub-adv-rng', {
          type: 'range', min: '0.25', max: '4', step: '0.05', value: String(curSpd),
          oninput: (e) => {
            const m = setKnobAutoSpeed(k.id, +e.target.value, true);
            const el = document.getElementById('djAdvSpdVal');
            if (el) el.textContent = `${m.toFixed(2).replace(/\.00$/, '')}×`;
          },
        })));

    /* ── DJ Filter: Per-Instrument Include / Exclude Routing (Master DJ Filter vs Direct Out) ── */
    let filterRoutingSec = null;
    if (k.id === 'filter_pos') {
      const s = sess();
      const tracks = (s && Array.isArray(s.tracks) ? s.tracks : []).filter((tr) => tr && !tr.isMaster && !tr.isReturn);
      const masterName = (s && s.master && s.master.name) || 'Master';
      state._filterBypassedTracks = state._filterBypassedTracks || {};
      const routeTrackFilter = async (tr, include) => {
        if (!tr) return;
        const connected = !!(HX.mcp && HX.mcp.connected);
        if (include) {
          delete state._filterBypassedTracks[tr.id];
          if (tr.io) tr.io.audioTo = 'master';
          if (connected) {
            if (HX.mcp.has && HX.mcp.has('route_connect_output')) {
              for (let ch = 0; ch < 2; ch++) {
                await HX.mcp.call('route_connect_output', {
                  route_id: tr.id,
                  channel: ch,
                  port: `ardour:${masterName}/audio_in ${ch + 1}`,
                  exclusive: true,
                }).catch(() => {});
              }
            } else if (HX.mcp.has && HX.mcp.has('route_set_output_auto')) {
              await HX.mcp.call('route_set_output_auto', { route_id: tr.id }).catch(() => {});
            }
          }
          if (HX.toast) HX.toast(`${tr.name} → routed into DJ Filter (${masterName})`, 1800);
        } else {
          state._filterBypassedTracks[tr.id] = true;
          if (connected && HX.mcp.has && HX.mcp.has('route_connect_output')) {
            let hwPorts = ['system:playback_1', 'system:playback_2'];
            try {
              if (HX.mcp.has('io_list_hardware')) {
                const hw = await HX.mcp.call('io_list_hardware', { direction: 'output' }, { quiet: true });
                const list = (hw && (hw.ports || hw.outputs)) || (Array.isArray(hw) ? hw : []);
                const names = list.map((x) => (typeof x === 'string' ? x : (x && (x.name || x.port)))).filter(Boolean);
                if (names.length >= 2) hwPorts = [names[0], names[1]];
              }
            } catch (_) {}
            for (let ch = 0; ch < 2; ch++) {
              await HX.mcp.call('route_connect_output', {
                route_id: tr.id,
                channel: ch,
                port: hwPorts[ch],
                exclusive: true,
              }).catch(() => {});
            }
          }
          if (HX.toast) HX.toast(`${tr.name} → bypassed from DJ Filter (direct out)`, 1800);
        }
        openKnobEditor(k, anchor);
      };
      if (tracks.length) {
        filterRoutingSec = h('div.dub-adv-sec', null,
          h('div.dub-adv-row', null,
            h('span.dub-adv-lbl', null, 'Instruments in DJ Filter'),
            h('button.dub-pill', {
              type: 'button',
              title: 'Route all tracks (including AI tracks) into Master DJ Filter',
              onclick: async () => {
                for (const tr of tracks) await routeTrackFilter(tr, true);
              },
            }, 'All → Filter')),
          h('div.dub-adv-pills', { style: { maxHeight: '110px', overflowY: 'auto' } },
            tracks.map((tr) => {
              const inc = !state._filterBypassedTracks[tr.id];
              return h('button', {
                type: 'button',
                class: 'dub-pill' + (inc ? ' on' : ''),
                title: inc ? `${tr.name} passes through DJ Filter · click to bypass` : `${tr.name} bypasses DJ Filter · click to include`,
                onclick: () => routeTrackFilter(tr, !inc),
              }, (inc ? '✓ ' : '+ ') + tr.name);
            })));
      }
    }

    const closeBtn = h('button.dj-edit-close', { type: 'button', 'aria-label': 'Close', onclick: () => closeKnobEditor(true) }, '×');
    const pop = h('div.dj-edit-pop', { role: 'dialog', 'aria-label': `Edit ${knobLabel(k)} settings & macro`, tabindex: '-1' },
      h('div.dj-edit-head', null,
        h('b', null, `${knobLabel(k)} · Advanced & Presets`),
        closeBtn),
      advSec,
      filterRoutingSec,
      h('label.dj-edit-field', null, h('span', null, 'Label'), nameInp),
      h('div.dj-edit-actions', null, pickBtn, addFxBtn),
      h('div.dj-edit-sub', null, 'Mapped Device Parameters'),
      listEl,
      sel);
    pop.addEventListener('pointerdown', (e) => e.stopPropagation());
    document.body.appendChild(pop);
    editPop = pop;
    if (anchor && anchor.getBoundingClientRect) {
      const r = anchor.getBoundingClientRect();
      const pw = Math.min(290, Math.max(220, (window.innerWidth || 320) - 16)), ph = pop.offsetHeight || 240;
      const left = Math.max(8, Math.min((window.innerWidth || 320) - pw - 8, r.left));
      const top = (r.bottom + ph + 10 <= window.innerHeight) ? r.bottom + 6 : Math.max(10, r.top - ph - 6);
      pop.style.left = left + 'px';
      pop.style.top = top + 'px';
    }
    try { if (nameInp && typeof nameInp.focus === 'function') nameInp.focus(); else if (closeBtn && typeof closeBtn.focus === 'function') closeBtn.focus(); } catch (_) {}
    const onOutside = (ev) => {
      if (editPop && !editPop.contains(ev.target) && !ev.target.closest('.hx-pick')) {
        closeKnobEditor(false);
      }
    };
    const onEsc = (ev) => {
      if (ev.key === 'Escape' && editPop) {
        ev.preventDefault();
        ev.stopPropagation();
        closeKnobEditor(true);
      }
    };
    _closeEditPop = () => {
      document.removeEventListener('pointerdown', onOutside);
      document.removeEventListener('keydown', onEsc, true);
    };
    document.addEventListener('keydown', onEsc, true);
    setTimeout(() => { if (editPop) document.addEventListener('pointerdown', onOutside); }, 0);
  }

  /* Open the bottom Device view for the track & device that a DJ / Mini-FX control drives */
  let lastOpenedControl = null;
  function openDeviceForControl(paramId, opts) {
    const s = sess();
    if (!s) return;
    const app = document.getElementById('app');
    const isBottomOpen = !!(app && !app.classList.contains('bottom-min'));
    if (opts && opts.allowToggle === true && isBottomOpen && lastOpenedControl === paramId && HX.S && HX.S.ui && HX.S.ui.bottom === 'devices') {
      lastOpenedControl = null;
      if (HX.toggleBottom) HX.toggleBottom();
      const djChainBtn = document.getElementById('djChain');
      if (djChainBtn) djChainBtn.classList.remove('active');
      return;
    }
    const all = HX.allTracks ? HX.allTracks() : [];
    let targetTrack = null;
    let targetDevIdx = null;
    let matchRe = null;
    const customMaps = state.macroMap && state.macroMap[paramId];
    if (customMaps && customMaps.length) {
      const first = customMaps[0];
      targetTrack = HX.track ? HX.track(first.trackId) : all.find(t => t && t.id === first.trackId);
      targetDevIdx = first.devIdx;
    }
    if (!targetTrack && state.connected && link.trackId != null) {
      targetTrack = HX.track ? HX.track(link.trackId) : all.find(t => t && t.id === link.trackId);
      const revComp = (paramId === 'reverb_mix' || paramId === 'reverb_size') && isCompanionMountedActive('reverb_mix')
        ? link.companions[activeCompanionForKnob('reverb_mix')] : null;
      const distComp = paramId === 'distortion' && isCompanionMountedActive('distortion')
        ? link.companions[activeCompanionForKnob('distortion')] : null;
      const satComp = paramId === 'saturation' && isCompanionMountedActive('saturation')
        ? link.companions[activeCompanionForKnob('saturation')] : null;
      const chosenComp = revComp || distComp || satComp;
      if (chosenComp && chosenComp.pluginIndex != null) {
        targetDevIdx = chosenComp.pluginIndex;
        matchRe = /dragonfly|wolf\s*shaper|hypnomix\s+(drive|saturator)|entrancer/i;
      } else {
        matchRe = /entrancer/i;
      }
    }
    if (!targetTrack) {
      if (/^(reverb_mix|reverb_size|washout)$/.test(paramId)) {
        targetTrack = (s.returns || []).find(t => /reverb/i.test(t.name)) || s.master;
        matchRe = /reverb|entrancer/i;
      } else if (/^(delay_mix|delay_fb)$/.test(paramId)) {
        targetTrack = (s.returns || []).find(t => /delay/i.test(t.name)) || all.find(t => (t.devices || []).some(d => /delay/i.test(d.name))) || s.master;
        matchRe = /delay|entrancer/i;
      } else if (/^(warmth|saturation|distortion)$/.test(paramId)) {
        targetTrack = all.find(t => (t.devices || []).some(d => /dist|sat|warm|drive|tape/i.test(d.name))) || s.master;
        matchRe = /dist|sat|warm|drive|tape|comp|entrancer/i;
      } else if (paramId === 'pump_depth') {
        targetTrack = all.find(t => (t.devices || []).some(d => /sidechain/i.test(d.name))) || s.master;
        matchRe = /sidechain|comp|entrancer/i;
      } else if (/^(filter_pos|filter_mix|filter_res|filter_drift|iso_low|iso_mid|iso_high|keep_lows_hz)$/.test(paramId)) {
        targetTrack = busTrack(state.bus) || (state.bus === 'master' ? s.master : all.find(t => BUS_MATCH[state.bus] && BUS_MATCH[state.bus].test(t.name || ''))) || s.master;
        matchRe = /entrancer|eq|filter|limiter/i;
      } else {
        targetTrack = busTrack(state.bus) || s.master;
        matchRe = /entrancer|phaser|chorus|limiter|comp|eq/i;
      }
    }
    if (!targetTrack) return;
    lastOpenedControl = paramId;
    if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
    if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
    if (HX.select) HX.select(targetTrack.id);
    if (HX.emit) HX.emit('bottom');
    if (HX.renderDevices) HX.renderDevices();
    const djChainBtn = document.getElementById('djChain');
    if (djChainBtn) djChainBtn.classList.add('active');
    const rafFn = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    rafFn(() => {
      const chain = document.querySelector('.dev-chain');
      if (!chain) return;
      const devs = Array.from(chain.querySelectorAll('.dev'));
      let hit = (targetDevIdx != null && devs[targetDevIdx]) || (state.connected && link.pluginIndex != null && devs[link.pluginIndex]) || null;
      if (!hit && matchRe) hit = devs.find(d => matchRe.test(d.querySelector('.dev-t b')?.textContent || ''));
      if (!hit) hit = devs[0];
      if (hit) {
        devs.forEach(d => d.classList.remove('dj-focus'));
        hit.classList.add('dj-focus');
        if (hit.scrollIntoView) hit.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
        const devName = hit.querySelector('.dev-t b')?.textContent || 'Device';
        if (HX.toast) HX.toast(`Opened ${targetTrack.name} · ${devName}`, 1800);
        setTimeout(() => hit.classList.remove('dj-focus'), 1800);
      }
    });
  }
  HX.openDeviceForDjControl = openDeviceForControl;

  const CONTINUOUS_ENGINE_INDICES = new Set([0, 1, 2, 3, 5, 6, 7, 10, 11, 12, 13, 14, 15, 17, 19, 20, 22, 23, 24, 28, 36]);
  const PROTECTED_KNOB_KEYS = [
    'filter_pos', 'filter_res', 'filter_drift', 'washout',
    'reverb_mix', 'reverb_size', 'delay_mix', 'delay_fb',
    'phaser_mix', 'width_mod', 'pump_depth', 'saturation', 'distortion', 'gate_depth',
    'warmth', 'mix', 'trance', 'iso_low', 'iso_mid', 'iso_high',
  ];
  const UNIPOLAR_PRESET_KEYS = [
    'filter_res', 'filter_drift', 'washout', 'reverb_mix', 'delay_mix',
    'phaser_mix', 'width_mod', 'pump_depth', 'saturation', 'distortion', 'gate_depth',
    'warmth', 'trance',
  ];

  function cancelPresetCrossfade() {
    if (_xfadeRafId != null && typeof window !== 'undefined' && typeof window.cancelAnimationFrame === 'function') {
      window.cancelAnimationFrame(_xfadeRafId);
    }
    _xfadeRafId = null;
    _xfadeOverride = null;
  }

  function startEngineCrossfade(prevSnap, nextSnap, durationMs) {
    cancelPresetCrossfade();
    if (typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function' || !state.connected) {
      pushState(true);
      return;
    }
    const prevEng = {};
    const nextEng = {};
    ENGINE_MAP.forEach(([key]) => {
      prevEng[key] = toEngineForState(key, prevSnap);
      nextEng[key] = toEngineForState(key, nextSnap);
    });
    const totalMs = Math.max(60, durationMs || 140);
    const totalSteps = 6;
    let step = 0;
    const t0 = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
    const tick = () => {
      step++;
      const now = (typeof performance !== 'undefined' && performance.now) ? performance.now() : Date.now();
      const timeU = Math.min(1, (now - t0) / totalMs);
      const stepU = Math.min(1, step / totalSteps);
      const u = Math.max(timeU, stepU * 0.85);
      if (u >= 0.999 || step >= totalSteps) {
        _xfadeOverride = null;
        _xfadeRafId = null;
        link.sent = {};
        pushState(true);
        return;
      }
      const s = u * u * (3 - 2 * u);
      const ov = {};
      ENGINE_MAP.forEach(([key, pi]) => {
        if (CONTINUOUS_ENGINE_INDICES.has(pi)) {
          ov[key] = +(prevEng[key] + s * (nextEng[key] - prevEng[key])).toFixed(5);
        } else {
          ov[key] = s >= 0.5 ? nextEng[key] : prevEng[key];
        }
      });
      _xfadeOverride = ov;
      syncEngine();
      _xfadeRafId = window.requestAnimationFrame(tick);
    };
    _xfadeRafId = window.requestAnimationFrame(tick);
  }

  function syncKnobPresetsToState() {
    if (!state.knobPresets) state.knobPresets = defaultKnobPresets();
    if (state.filter_mode === 'wah') state.knobPresets.filter_pos = 'wah_bp';
    else if (state.filter_mode === 'vowel') state.knobPresets.filter_pos = 'vowel_talk';
    else if (state.knobPresets.filter_pos === 'wah_bp' || state.knobPresets.filter_pos === 'vowel_talk') {
      state.knobPresets.filter_pos = 'deep_kill';
    }
    if (Math.abs((+state.drift_bars || 16) - 0.25) < 0.01) state.knobPresets.filter_drift = 'wob_1_4';
    else if (Math.abs((+state.drift_bars || 16) - 0.125) < 0.01) state.knobPresets.filter_drift = 'wob_1_8';
    else if (Math.abs((+state.drift_bars || 16) - 0.0833) < 0.01) state.knobPresets.filter_drift = 'wob_1_8t';
    else if (Math.abs((+state.drift_bars || 16) - 0.0625) < 0.01) state.knobPresets.filter_drift = 'wob_1_16';
    else if (Math.round(+state.drift_bars || 16) === 4) state.knobPresets.filter_drift = 'wobble_4';
    else if (Math.round(+state.drift_bars || 16) === 32) state.knobPresets.filter_drift = 'glacial_32';
    else state.knobPresets.filter_drift = 'hypnosis_16';

    if (!activeCompanionForKnob('reverb_mix')) {
      if (state.reverb_mode === 'shimmer') state.knobPresets.reverb_mix = 'shimmer_halo';
      else if (state.reverb_mode === 'plate') state.knobPresets.reverb_mix = 'studio_plate';
      else state.knobPresets.reverb_mix = 'mod_hall';
    }
    state.knobPresets.phaser_mix = state.phaser_stages === 8 ? 'jet_8' : state.phaser_stages === 2 ? 'subtle_2' : 'classic_4';
    state.knobPresets.pump_depth = state.pump_rate === '1/8' ? 'double_1_8' : state.pump_rate === '1/2' ? 'half_1_2' : 'house_1_4';
    if (!activeCompanionForKnob('saturation')) {
      state.knobPresets.saturation = state.sat_mode === 'tube' ? 'triode_tube' : state.sat_mode === 'warm' ? 'console_warm' : 'tape_warm';
    }
    if (!activeCompanionForKnob('distortion')) {
      if (state.dist_mode === 'fuzz') state.knobPresets.distortion = 'velvet_fuzz';
      else if (state.dist_mode === 'tape_crunch') state.knobPresets.distortion = 'tape_crunch';
      else if (state.dist_mode === 'fold') state.knobPresets.distortion = 'wavefold';
      else if (state.dist_mode === 'hard') state.knobPresets.distortion = 'soft_clip';
      else state.knobPresets.distortion = 'tube_drive';
    }
    if (state.gate_pattern === 'chop') state.knobPresets.gate_depth = 'stutter_chop';
    else if (state.gate_pattern === 'pulse') state.knobPresets.gate_depth = state.gate_rate === '1/4' ? 'quarter_pulse' : 'pulse_1_8';
    else state.knobPresets.gate_depth = state.gate_rate === '1/8T' ? 'triplet_1_8t' : 'trance_1_16';
  }

  function applyKnobPreset(knobId, presetId) {
    markUserInput(null, false);
    if (!state.knobPresets) state.knobPresets = defaultKnobPresets();
    const spec = KNOBS.find((x) => x.id === knobId);
    if (spec && spec.isCustom) {
      if (presetId === 'pick_map') {
        state.knobPresets[knobId] = 'custom_idle';
        setMapMode(true, knobId);
        if (HX.toast) HX.toast(`Click any parameter in Device View below to map "${knobLabel(spec)}"`, 2800);
        return;
      }
      if (presetId === 'reset_0' || presetId === 'set_50' || presetId === 'set_100') {
        const v = presetId === 'set_100' ? 1.0 : presetId === 'set_50' ? 0.5 : 0.0;
        state[knobId] = v;
        state.knobPresets[knobId] = 'custom_idle';
        applyMacroMappings(spec, v);
        render();
        pushState();
        return;
      }
      state.knobPresets[knobId] = 'custom_idle';
      render();
      return;
    }

    const list = KNOB_PRESETS[knobId] || [];
    const entry = list.find((p) => p.id === presetId);
    if (!entry) return;
    const prevSnap = Object.assign({}, state);
    const savedKnobs = {};
    PROTECTED_KNOB_KEYS.forEach((k) => { savedKnobs[k] = state[k]; });
    state.knobPresets[knobId] = presetId;
    if (knobId === 'reverb_mix') state._userPickedReverbPreset = true;
    if (knobId === 'distortion') state._userPickedDistPreset = true;
    if (entry.set) {
      Object.entries(entry.set).forEach(([sk, sv]) => {
        /* Never turn down or alter any knob position when switching a per-knob character preset */
        if (sk === knobId || PROTECTED_KNOB_KEYS.includes(sk)) return;
        state[sk] = sv;
      });
      if (knobId === 'washout' && presetId === 'shimmer_lift' && !activeCompanionForKnob('reverb_mix')) {
        state.knobPresets.reverb_mix = 'shimmer_halo';
      }
    }
    PROTECTED_KNOB_KEYS.forEach((k) => { state[k] = savedKnobs[k]; });
    if (entry.companion && state.connected && !findAvailCompanion(entry.companion)) {
      const compLbl = (COMPANION_SPECS[entry.companion] && COMPANION_SPECS[entry.companion].label) || entry.label;
      if (HX.toast) HX.toast(`${compLbl} LV2 is not installed — using Entrancer internal DSP`, 2600);
    }
    link.sent = {};
    Object.values(link.companions || {}).forEach((c) => { if (c) c.sent = {}; });
    ALL_PARAMS.forEach((sObj) => applyMacroMappings(sObj, state[sObj.id]));
    render();
    startEngineCrossfade(prevSnap, Object.assign({}, state), 140);
  }
  HX.applyDjKnobPreset = applyKnobPreset;
  HX.setDjKnobPreset = applyKnobPreset;

  function applyDjPreset(presetId) {
    markUserInput(null, false);
    cancelDrop();
    if (!PRESETS[presetId]) return;
    const prevSnap = Object.assign({}, state);
    const cfg = PRESETS[presetId] || {};
    const touched = state._userTouchedKnobs || {};
    state.preset = presetId;

    /* Character / mode parameters always update smoothly to match the chosen preset */
    const modeKeys = [
      'filter_mode', 'drift_bars', 'reverb_size', 'reverb_mode',
      'delay_fb', 'delay_mode', 'delay_div', 'phaser_stages',
      'pump_rate', 'sat_mode', 'dist_mode', 'pump_drums_dry', 'pump_auto_beat',
    ];
    modeKeys.forEach((mk) => {
      if (cfg[mk] !== undefined && !touched[mk]) state[mk] = cfg[mk];
    });
    if (!state.knobWet) state.knobWet = defaultKnobWet(presetId);
    KNOBS.forEach((k) => {
      if (touched['wet:' + k.id]) return;
      if (k.id === 'filter_pos' && touched.filter_mix) return;
      if (k.id === 'pump_depth' && touched.pump_mix) return;
      const rec = (k.id === 'filter_pos' && cfg.filter_mix !== undefined)
        ? cfg.filter_mix
        : ((k.id === 'pump_depth' && cfg.pump_mix !== undefined) ? cfg.pump_mix : recommendedWetForKnob(k.id, presetId));
      setKnobWet(k.id, rec, false);
    });

    /* Keep user-moved knob positions & NEVER turn down any raised knob (only Reset zeroes knobs!) */
    if (presetId !== 'clean_flat') {
      UNIPOLAR_PRESET_KEYS.forEach((k) => {
        if (cfg[k] === undefined) return;
        if (touched[k]) return;
        const cur = +state[k] || 0;
        if (cfg[k] > cur) state[k] = cfg[k];
      });
      if (cfg.filter_pos !== undefined && !touched.filter_pos && Math.abs(+state.filter_pos || 0) < 0.005) {
        state.filter_pos = cfg.filter_pos;
      }
    }

    /* If this preset carries an AI Genre Automation bundle, apply its knob automations & rhythmic styles too! */
    const autoCfg = PRESET_AUTO[presetId];
    if (autoCfg) {
      state.knobAutoStyle = Object.assign({}, autoCfg.styles || {});
      state.slowMoKnobSpeeds = Object.assign({}, autoCfg.speeds || {});
      if (autoCfg.rhythmicLastUpbeat != null) state.rhythmicLastUpbeat = autoCfg.rhythmicLastUpbeat;
      if (autoCfg.rhythmicRest != null) state.rhythmicRest = autoCfg.rhythmicRest;
      if (autoCfg.rhythmicReturn) state.rhythmicReturn = autoCfg.rhythmicReturn;
      if (autoCfg.bars) {
        state.slowMoBars = autoCfg.bars;
        state.slowMoSpeed = slowMoSpeedFromBars(autoCfg.bars);
      }
      if (autoCfg.preset && SLOW_MO_PRESETS[autoCfg.preset]) {
        state.slowMoPreset = autoCfg.preset;
        state.slowMoKnobs = defaultSlowMoKnobs(autoCfg.preset);
      }
      if (!state.slowMo) setSlowMo(true);
    } else if (presetId === 'clean_flat' && state.slowMo) {
      setSlowMo(false);
    }

    syncKnobPresetsToState();
    link.sent = {};
    Object.values(link.companions || {}).forEach((c) => { if (c) c.sent = {}; });
    ALL_PARAMS.forEach((spec) => applyMacroMappings(spec, state[spec.id]));
    render();
    startEngineCrossfade(prevSnap, Object.assign({}, state), 140);
  }
  HX.applyDjPreset = applyDjPreset;

  /* ── Slow-Mo Evolution Engine & Per-Knob On/Off + Auto Controls ── */
  let _slowMoTimer = null;
  let _slowMoStartedAt = 0;
  let _slowMoSaved = null;
  let _slowMoWallBeats = 0;
  let _slowMoLastWallMs = 0;
  let _slowMoLastEngineMs = 0;

  function slowMoSpecForKnob(knobId, presetId) {
    const p = SLOW_MO_PRESETS[presetId || state.slowMoPreset] || SLOW_MO_PRESETS.dream_drift;
    if (p && p.knobs && p.knobs[knobId]) return p.knobs[knobId];
    if (SLOW_MO_FALLBACK_SPECS[knobId]) return SLOW_MO_FALLBACK_SPECS[knobId];
    const mNum = parseInt(String(knobId).replace('macro_', ''), 10) || 1;
    return { lo: 0.12, hi: 0.84, mul: 1.0 + (mNum % 3) * 0.45, mul2: 2.3 + (mNum % 2) * 0.8, phase: (mNum * 0.91) % 6.28 };
  }

  function slowMoSafeClamp(knobId, val) {
    const spec = KNOBS.find((x) => x.id === knobId);
    if (!spec) return val;
    if (knobId === 'filter_pos') return Math.max(-0.88, Math.min(0.85, val));
    if (knobId === 'reverb_size') return Math.max(0.16, Math.min(0.91, val));
    if (knobId === 'delay_fb') return Math.max(0.05, Math.min(0.76, val));
    return Math.max(spec.min, Math.min(Math.min(spec.max, 0.88), val));
  }

  function getKnobLimits(specOrId) {
    const spec = typeof specOrId === 'string' ? KNOBS.find((x) => x.id === specOrId) : specOrId;
    if (!spec) return { min: 0, max: 1, isCustom: false };
    const span = spec.max - spec.min;
    const minGap = Math.max(spec.step || 0.01, span * 0.04);
    const raw = (state.knobLimits && state.knobLimits[spec.id]) || null;
    let lo = raw && Number.isFinite(+raw.min) ? Math.max(spec.min, Math.min(spec.max - minGap, +raw.min)) : spec.min;
    let hi = raw && Number.isFinite(+raw.max) ? Math.max(lo + minGap, Math.min(spec.max, +raw.max)) : spec.max;
    const dec = spec.step >= 1 ? 0 : 2;
    lo = +lo.toFixed(dec);
    hi = +hi.toFixed(dec);
    const isCustom = (lo > spec.min + 1e-4) || (hi < spec.max - 1e-4);
    return { min: lo, max: hi, isCustom };
  }

  function setKnobLimits(knobId, lo, hi, opts) {
    const spec = KNOBS.find((x) => x.id === knobId);
    if (!spec) return null;
    const span = spec.max - spec.min;
    const minGap = Math.max(spec.step || 0.01, span * 0.04);
    const dec = spec.step >= 1 ? 0 : 2;
    const cur = getKnobLimits(spec);
    let nextLo = Number.isFinite(+lo) ? +lo : cur.min;
    let nextHi = Number.isFinite(+hi) ? +hi : cur.max;
    nextLo = Math.max(spec.min, Math.min(spec.max - minGap, nextLo));
    nextHi = Math.max(nextLo + minGap, Math.min(spec.max, nextHi));
    nextLo = +nextLo.toFixed(dec);
    nextHi = +nextHi.toFixed(dec);
    if (!state.knobLimits) state.knobLimits = {};
    if (nextLo <= spec.min + 1e-4 && nextHi >= spec.max - 1e-4) {
      delete state.knobLimits[knobId];
    } else {
      state.knobLimits[knobId] = { min: nextLo, max: nextHi };
    }
    const clampedVal = Math.max(nextLo, Math.min(nextHi, +state[knobId] || 0));
    if (Math.abs(clampedVal - (+state[knobId] || 0)) > 1e-4) {
      state[knobId] = +clampedVal.toFixed(dec);
      if (opts && opts.push !== false) pushState();
    }
    if (_dialSyncFns && typeof _dialSyncFns[knobId] === 'function') _dialSyncFns[knobId](state[knobId]);
    return getKnobLimits(spec);
  }
  HX.djGetKnobLimits = getKnobLimits;
  HX.djSetKnobLimits = setKnobLimits;

  function getKnobAutoSpeed(knobId) {
    const v = state.slowMoKnobSpeeds && state.slowMoKnobSpeeds[knobId];
    return Number.isFinite(+v) && +v > 0 ? Math.max(0.25, Math.min(4.0, +v)) : 1.0;
  }

  function knobSpeedSliderToMul(pct) {
    const p = Math.max(0, Math.min(100, Number.isFinite(+pct) ? +pct : 50));
    return +Math.pow(4, (p - 50) / 50).toFixed(2);
  }

  function knobSpeedMulToSlider(mul) {
    const m = Math.max(0.25, Math.min(4.0, Number.isFinite(+mul) ? +mul : 1.0));
    return Math.round(50 + 50 * (Math.log(m) / Math.log(4)));
  }

  function setKnobAutoSpeed(knobId, mul, skipRender) {
    const m = Math.max(0.25, Math.min(4.0, Number.isFinite(+mul) ? +mul : 1.0));
    if (!state.slowMoKnobSpeeds) state.slowMoKnobSpeeds = {};
    if (Math.abs(m - 1.0) < 0.03) delete state.slowMoKnobSpeeds[knobId];
    else state.slowMoKnobSpeeds[knobId] = +m.toFixed(2);
    if (!skipRender) render();
    if (state.slowMo && state.slowMoKnobs && state.slowMoKnobs[knobId]) tickSlowMo(true);
    return getKnobAutoSpeed(knobId);
  }
  HX.djGetKnobAutoSpeed = getKnobAutoSpeed;
  HX.djSetKnobAutoSpeed = setKnobAutoSpeed;

  function slowMoEvalAtBeats(beats, opts) {
    const presetId = (opts && opts.preset) || state.slowMoPreset || 'dream_drift';
    const bars = Math.max(0.5, +((opts && opts.bars) || state.slowMoBars) || 16);
    const cycleBeats = Math.max(1, barBeats() * bars);
    const enabledAuto = (opts && opts.knobs) || state.slowMoKnobs || {};
    const biasMap = (opts && opts.bias) || state._slowMoBias || {};
    const speedMap = (opts && opts.speeds) || state.slowMoKnobSpeeds || {};
    const shedSet = (opts && opts.ignoreLoad) ? new Set() : activeLoadShedSet(state);
    const out = {};
    KNOBS.forEach((k) => {
      if (!enabledAuto[k.id]) return;
      if (!isKnobEnabled(k.id)) return;
      if (shedSet.has(k.id)) return;
      const sp = slowMoSpecForKnob(k.id, presetId);
      const spdMul = Number.isFinite(+speedMap[k.id]) && +speedMap[k.id] > 0
        ? Math.max(0.25, Math.min(4.0, +speedMap[k.id]))
        : 1.0;
      const effCycle = Math.max(0.5, cycleBeats / spdMul);
      const styleMap = (opts && opts.autoStyles) || state.knobAutoStyle || {};
      let w;
      if (styleMap[k.id] === 'rhythmic') {
        const barBeat = ((beats % 4) + 4) % 4;
        const cycleB = state.rhythmicReturn === '1' ? 4 : 2;
        const cycIdx = Math.floor(beats / cycleB);
        const ph = ((beats % cycleB) + cycleB) % cycleB / cycleB;
        const h1 = Math.abs(Math.sin(cycIdx * 127.1 + 311.7) * 43758.5453) % 1;
        const push = state.rhythmicLastUpbeat ?? 0.90;
        const rest = state.rhythmicRest ?? 0.22;
        if (ph < 0.22) {
          w = 0.0; // clean 1/1 downbeat lock
        } else if (barBeat >= 3.0 && barBeat < 3.92 && push > 0.05) {
          const surge = (barBeat - 3.0) / 0.92;
          w = Math.min(1, 0.55 + surge * push * 0.45);
        } else if (h1 < rest || ph > 0.92) {
          w = 0.0;
        } else {
          const u = (ph - 0.22) / 0.70;
          w = Math.sin(u * Math.PI) * (0.45 + 0.45 * push);
        }
      } else {
        const p1 = (2 * Math.PI * (beats / (effCycle * (sp.mul || 1)))) + (sp.phase || 0);
        const p2 = (2 * Math.PI * (beats / (effCycle * (sp.mul2 || 2.5)))) + ((sp.phase || 0) * 1.618 + 0.73);
        w = 0.68 * (0.5 - 0.5 * Math.cos(p1)) + 0.32 * (0.5 + 0.5 * Math.sin(p2));
        w = Math.max(0, Math.min(1, w));
        if (sp.skew && sp.skew > 0) w = Math.pow(w, sp.skew);
      }
      const lim = getKnobLimits(k);
      let raw;
      if (lim.isCustom) {
        raw = lim.min + (lim.max - lim.min) * w + (+biasMap[k.id] || 0);
        raw = Math.max(lim.min, Math.min(lim.max, raw));
      } else {
        raw = sp.lo + (sp.hi - sp.lo) * w + (+biasMap[k.id] || 0);
        raw = slowMoSafeClamp(k.id, raw);
      }
      out[k.id] = +(raw).toFixed(k.step >= 1 ? 0 : 3);
    });
    return out;
  }
  HX.djSlowMoEvalAtBeats = slowMoEvalAtBeats;

  function currentSlowMoBeats(nowMs) {
    const bpm = Math.max(30, Math.min(260, +tempo() || 120));
    if (HX.T && HX.T.playing && typeof HX.pos === 'function') {
      const p = +HX.pos();
      if (Number.isFinite(p) && p >= 0) {
        _slowMoWallBeats = p;
        _slowMoLastWallMs = nowMs;
        return p;
      }
    }
    if (!_slowMoLastWallMs) _slowMoLastWallMs = nowMs;
    const dtSec = Math.max(0, Math.min(0.25, (nowMs - _slowMoLastWallMs) / 1000));
    _slowMoLastWallMs = nowMs;
    _slowMoWallBeats += dtSec * (bpm / 60);
    return _slowMoWallBeats;
  }

  function stopSlowMoLoop() {
    if (_slowMoTimer) {
      clearInterval(_slowMoTimer);
      _slowMoTimer = null;
    }
  }

  function tickSlowMo(forceImmediate) {
    if (!state.slowMo) { stopSlowMoLoop(); return; }
    if (anyPadActive()) return;
    const now = Date.now();
    const beats = currentSlowMoBeats(now);
    const targets = slowMoEvalAtBeats(beats);
    const elapsed = Math.max(0, now - (_slowMoStartedAt || now));
    const env = Math.min(1, elapsed / 3500);
    const smoothEnv = env * env * (3 - 2 * env);
    const appEl = typeof document !== 'undefined' && document.getElementById ? document.getElementById('app') : null;
    const bottomClosed = !!(appEl && appEl.classList && appEl.classList.contains('bottom-min'));
    let anyMoved = false;

    const hiddenTab = typeof document !== 'undefined' && document.hidden;
    Object.keys(targets).forEach((kid) => {
      if (_activeGestureControl === kid) return;
      const spec = KNOB_BY_ID.get(kid);
      if (!spec) return;
      const baseV = (_slowMoSaved && typeof _slowMoSaved[kid] === 'number') ? _slowMoSaved[kid] : state[kid];
      const nextRaw = smoothEnv < 0.999 ? (baseV + (targets[kid] - baseV) * smoothEnv) : targets[kid];
      const v = +(Math.max(spec.min, Math.min(spec.max, nextRaw))).toFixed(spec.step >= 1 ? 0 : 2);
      if (Math.abs((+state[kid] || 0) - v) >= 0.003 || forceImmediate) {
        state[kid] = v;
        if (!hiddenTab && _dialSyncFns && typeof _dialSyncFns[kid] === 'function') _dialSyncFns[kid](v);
        const hasCustomMacro = !!(state.macroMap && state.macroMap[kid] && state.macroMap[kid].length);
        if (!bottomClosed || hasCustomMacro) {
          applyMacroMappings(spec, isKnobEnabled(kid) && !isKnobShedByLoad(kid) ? v : bypassValueForKnob(kid));
        }
        anyMoved = true;
      }
    });

    if (anyMoved || forceImmediate) {
      _lastSlowMoTickAt = now;
      if (forceImmediate || (now - _slowMoLastEngineMs >= 90 && !link.busy)) {
        _slowMoLastEngineMs = now;
        syncEngine(false, { quiet: true });
        if (!_pushTimer) {
          _pushTimer = setTimeout(() => { _pushTimer = null; pushState(true); }, 320);
        }
      }
    }
  }

  function startSlowMoLoop() {
    stopSlowMoLoop();
    _slowMoLastWallMs = Date.now();
    if (typeof HX.pos === 'function') {
      const p = +HX.pos();
      if (Number.isFinite(p) && p >= 0) _slowMoWallBeats = p;
    }
    _slowMoTimer = setInterval(() => tickSlowMo(false), 75);
    if (_slowMoTimer && typeof _slowMoTimer.unref === 'function') _slowMoTimer.unref();
  }

  function applySlowMoPreset(presetId, opts) {
    const p = SLOW_MO_PRESETS[presetId];
    if (!p) return false;
    state.slowMoPreset = presetId;
    state.slowMoKnobs = defaultSlowMoKnobs(presetId);
    state._slowMoBias = {};
    const touched = state._userTouchedKnobs || {};
    if (p.modes) {
      Object.entries(p.modes).forEach(([mk, mv]) => {
        if (!touched[mk]) state[mk] = mv;
      });
      syncKnobPresetsToState();
    }
    if (p.wet) {
      Object.entries(p.wet).forEach(([kid, wv]) => {
        if (touched['wet:' + kid]) return;
        if (kid === 'filter_pos' && touched.filter_mix) return;
        if (kid === 'pump_depth' && touched.pump_mix) return;
        setKnobWet(kid, wv, false);
      });
    }
    if (!(opts && opts.skipRender)) render();
    if (state.slowMo) {
      _slowMoStartedAt = Date.now();
      tickSlowMo(true);
    }
    return true;
  }
  HX.djApplySlowMoPreset = applySlowMoPreset;

  function setSlowMoRate(bars) {
    const b = parseFloat(bars);
    if (!Number.isFinite(b) || b <= 0) return false;
    state.slowMoBars = b;
    state.slowMoSpeed = slowMoSpeedFromBars(b);
    render();
    if (state.slowMo) tickSlowMo(true);
    return true;
  }
  HX.djSetSlowMoRate = setSlowMoRate;

  function setSlowMoSpeed(speedPct, skipFullRender) {
    const s = Math.max(0, Math.min(100, Number.isFinite(+speedPct) ? Math.round(+speedPct) : 28));
    state.slowMoSpeed = s;
    state.slowMoBars = slowMoBarsFromSpeed(s);
    if (!skipFullRender) render();
    if (state.slowMo) tickSlowMo(true);
    return state.slowMoBars;
  }
  HX.djSetSlowMoSpeed = setSlowMoSpeed;

  function setEffectLoad(loadPct, skipFullRender) {
    const p = Math.max(0, Math.min(100, Number.isFinite(+loadPct) ? Math.round(+loadPct) : 75));
    const prevMax = maxActiveEffectsForLoad(state.effectLoad);
    state.effectLoad = p;
    const nextMax = maxActiveEffectsForLoad(p);
    link.sent = {};
    if (!skipFullRender || prevMax !== nextMax) render();
    pushState();
    return nextMax;
  }
  HX.djSetEffectLoad = setEffectLoad;

  function setSlowMo(enable, opts) {
    const next = enable == null ? !state.slowMo : !!enable;
    if (next === !!state.slowMo && !(opts && opts.force)) return state.slowMo;
    cancelPresetCrossfade();
    if (next) {
      _slowMoSaved = {};
      KNOBS.forEach((k) => { _slowMoSaved[k.id] = state[k.id]; });
      state._slowMoBias = {};
      if (!state.slowMoKnobs || !Object.values(state.slowMoKnobs).some(Boolean)) {
        state.slowMoKnobs = defaultSlowMoKnobs(state.slowMoPreset || 'dream_drift');
      }
      const p = SLOW_MO_PRESETS[state.slowMoPreset || 'dream_drift'];
      const touched = state._userTouchedKnobs || {};
      if (p && p.modes) {
        Object.entries(p.modes).forEach(([mk, mv]) => {
          if (!touched[mk]) state[mk] = mv;
        });
        syncKnobPresetsToState();
      }
      if (p && p.wet) {
        Object.entries(p.wet).forEach(([kid, wv]) => {
          if (touched['wet:' + kid]) return;
          if (kid === 'filter_pos' && touched.filter_mix) return;
          if (kid === 'pump_depth' && touched.pump_mix) return;
          setKnobWet(kid, wv, false);
        });
      }
      state.slowMo = true;
      _slowMoStartedAt = Date.now();
      render();
      startSlowMoLoop();
      tickSlowMo(true);
    } else {
      const prevSnap = Object.assign({}, state);
      state.slowMo = false;
      stopSlowMoLoop();
      if (_slowMoSaved && !(opts && opts.keepCurrent)) {
        const touched = state._userTouchedKnobs || {};
        KNOBS.forEach((k) => {
          if (!touched[k.id] && typeof _slowMoSaved[k.id] === 'number') {
            state[k.id] = _slowMoSaved[k.id];
          }
          applyMacroMappings(k, isKnobEnabled(k.id) ? state[k.id] : bypassValueForKnob(k.id));
        });
      }
      _slowMoSaved = null;
      link.sent = {};
      Object.values(link.companions || {}).forEach((c) => { if (c) c.sent = {}; });
      render();
      startEngineCrossfade(prevSnap, Object.assign({}, state), 180);
    }
    return state.slowMo;
  }
  HX.djSetSlowMo = setSlowMo;

  function toggleKnobEnabled(knobId, forceVal) {
    const spec = KNOBS.find((x) => x.id === knobId);
    if (!spec && knobId !== 'trance') return false;
    if (!state.knobEnabled) state.knobEnabled = {};
    const prevSnap = Object.assign({}, state, { knobEnabled: Object.assign({}, state.knobEnabled) });
    const next = forceVal == null ? !isKnobEnabled(knobId) : !!forceVal;
    state.knobEnabled[knobId] = next;
    if (spec) applyMacroMappings(spec, next ? state[knobId] : bypassValueForKnob(knobId));
    link.sent = {};
    Object.values(link.companions || {}).forEach((c) => { if (c) c.sent = {}; });
    render();
    startEngineCrossfade(prevSnap, Object.assign({}, state, { knobEnabled: Object.assign({}, state.knobEnabled) }), 90);
    return next;
  }
  HX.djToggleKnobEnabled = toggleKnobEnabled;

  function toggleKnobAuto(knobId, forceVal) {
    const spec = KNOBS.find((x) => x.id === knobId);
    if (!spec) return false;
    if (!state.slowMo) {
      const wantOn = forceVal == null ? true : !!forceVal;
      if (!wantOn) return false;
      const singleMap = {};
      KNOBS.forEach((k) => { singleMap[k.id] = k.id === knobId; });
      state.slowMoKnobs = singleMap;
      setSlowMo(true);
      return true;
    }
    if (!state.slowMoKnobs) state.slowMoKnobs = defaultSlowMoKnobs(state.slowMoPreset || 'dream_drift');
    const next = forceVal == null ? !state.slowMoKnobs[knobId] : !!forceVal;
    state.slowMoKnobs[knobId] = next;
    if (next && _slowMoSaved && _slowMoSaved[knobId] === undefined) {
      _slowMoSaved[knobId] = state[knobId];
    }
    if (!next && !Object.values(state.slowMoKnobs).some(Boolean)) {
      setSlowMo(false, { keepCurrent: true });
      return false;
    }
    render();
    if (state.slowMo && next) tickSlowMo(true);
    return next;
  }
  HX.djToggleKnobAuto = toggleKnobAuto;

  function resetDj() {
    markUserInput(null, false);
    stopSlowMoLoop();
    _slowMoSaved = null;
    cancelPresetCrossfade();
    cancelDrop();
    if (_padAnimTimer) { clearInterval(_padAnimTimer); _padAnimTimer = null; }
    Object.keys(PAD_ENGAGE_AT).forEach((k) => delete PAD_ENGAGE_AT[k]);
    _lastPadActiveAt = Date.now();
    state._userPickedReverbPreset = false;
    state._userPickedDistPreset = false;
    state._userTouchedKnobs = {};
    state._forceMonoWidth = false;
    state.knobEnabled = {};
    state.slowMo = false;
    state._slowMoBias = {};
    state.slowMoKnobs = defaultSlowMoKnobs(state.slowMoPreset || 'dream_drift');
    Object.assign(state, PRESETS.clean_flat, {
      preset: 'clean_flat',
      filter_pos: 0.0,
      filter_mix: 0.85,
      filter_mode: 'lp_hp',
      filter_res: 0.0,
      filter_drift: 0.0,
      drift_bars: 16,
      washout: 0.0,
      reverb_mix: 0.0,
      reverb_size: 0.70,
      reverb_mode: 'hall',
      delay_mix: 0.0,
      delay_fb: 0.45,
      delay_mode: 'pingpong',
      delay_div: '3/16',
      delayDrumsOnly: false,
      phaser_mix: 0.0,
      phaser_stages: 4,
      width_mod: 0.0,
      pump_depth: 0.0,
      pump_mix: 0.50,
      pump_rate: '1/4',
      pump_shift_beat: false,
      pump_drums_dry: true,
      pump_auto_beat: true,
      saturation: 0.0,
      sat_mode: 'tape',
      distortion: 0.0,
      dist_mode: 'soft',
      warmth: 0.0,
      mix: 1.0,
      trance: 0.0,
      iso_low: 1.0,
      iso_mid: 1.0,
      iso_high: 1.0,
      keep_lows: true,
      keep_lows_hz: 120,
      kill_low: false,
      kill_mid: false,
      kill_high: false,
      latch: false,
      activePads: {},
    });
    state.knobWet = defaultKnobWet('clean_flat');
    for (let i = 1; i <= 16; i++) state['macro_' + i] = 0.0;
    state.knobPresets = defaultKnobPresets();
    /* Force re-send of EVERY parameter to the live engine & zero any mounted companion LV2 Wet/Mix levels */
    link.sent = {};
    Object.values(link.companions || {}).forEach((c) => { if (c) c.sent = {}; });
    ALL_PARAMS.forEach((spec) => applyMacroMappings(spec, state[spec.id]));
    render();
    pushState(true);
  }
  HX.djReset = resetDj;

  const _svgNS = 'http://www.w3.org/2000/svg';
  const _polar = (cx, cy, r, deg) => {
    const rad = (deg - 90) * Math.PI / 180;
    return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
  };
  const _arcPath = (cx, cy, r, a0, a1) => {
    if (Math.abs(a1 - a0) < 0.5) return '';
    const s = a0 < a1 ? a0 : a1, e = a0 < a1 ? a1 : a0;
    const [x0, y0] = _polar(cx, cy, r, s), [x1, y1] = _polar(cx, cy, r, e);
    return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 ${(e - s) > 180 ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
  };
  function makeDjKnobEl(k, idx, root) {
    const h = HX.h;
    const gid = 'djPrismG' + idx;
    const bi = k.min < 0 && k.max > 0;
    const mkSvg = (tag, attrs) => {
      const el = document.createElementNS ? document.createElementNS(_svgNS, tag) : document.createElement(tag);
      if (attrs) Object.keys(attrs).forEach((ak) => el.setAttribute(ak, attrs[ak]));
      return el;
    };
    const svg = mkSvg('svg', { viewBox: '0 0 80 80', class: 'fx-knob-svg', 'aria-hidden': 'true' });
    const defs = mkSvg('defs');
    const grad = mkSvg('linearGradient', { id: gid, x1: '0%', y1: '0%', x2: '100%', y2: '100%' });
    [['0%', '#3b82f6'], ['48%', '#60a5fa'], ['78%', '#f5a623'], ['100%', '#ff8c24']].forEach(([off, col]) => {
      grad.appendChild(mkSvg('stop', { offset: off, 'stop-color': col }));
    });
    defs.appendChild(grad);
    svg.appendChild(defs);
    for (let i = 0; i <= 10; i++) {
      const a = -135 + i * 27;
      const [x0, y0] = _polar(40, 40, 35.5, a), [x1, y1] = _polar(40, 40, i % 5 === 0 ? 39 : 37.8, a);
      svg.appendChild(mkSvg('line', {
        x1: x0.toFixed(1), y1: y0.toFixed(1), x2: x1.toFixed(1), y2: y1.toFixed(1),
        class: 'fx-tick' + (i % 5 === 0 ? ' maj' : ''),
      }));
    }
    svg.appendChild(mkSvg('path', { class: 'fx-arc-bg', d: _arcPath(40, 40, 31, -135, 135) }));
    const limZonePath = mkSvg('path', { class: 'fx-arc-limit-zone', d: '' });
    svg.appendChild(limZonePath);
    const fgPath = mkSvg('path', { class: 'fx-arc-fg', stroke: 'url(#' + gid + ')', d: '' });
    svg.appendChild(fgPath);

    // Subtle draggable Min & Max limit dots right on the knob's outer arc
    const mkLimitDot = (which) => {
      const g = mkSvg('g', {
        class: 'dj-limit-dot ' + which,
        'data-limit-dot': which,
        'data-limit-knob': k.id,
        role: 'slider',
        'aria-label': `${knobLabel(k)} ${which === 'min' ? 'Minimum' : 'Maximum'} limit`,
      });
      const stem = mkSvg('line', { class: 'dj-limit-stem', x1: '40', y1: '40', x2: '40', y2: '40' });
      const hit = mkSvg('circle', { class: 'dj-limit-hit', r: '12.5', cx: '40', cy: '40' });
      const vis = mkSvg('circle', { class: 'dj-limit-vis', r: '4.6', cx: '40', cy: '40' });
      const titleEl = mkSvg('title');
      titleEl.textContent = which === 'min'
        ? 'Drag around knob to set minimum limit · Double-click or ⌥-click to reset'
        : 'Drag around knob to set maximum limit · Double-click or ⌥-click to reset';
      g.appendChild(titleEl);
      g.appendChild(stem);
      g.appendChild(hit);
      g.appendChild(vis);
      return { g, stem, hit, vis };
    };
    const minDot = mkLimitDot('min');
    const maxDot = mkLimitDot('max');
    svg.appendChild(minDot.g);
    svg.appendChild(maxDot.g);

    const cap = h('div.fx-cap', null, h('div.fx-cap-inner', null, h('span.fx-needle')));
    const dial = h('div.fx-knob.dj-rotary', {
      role: 'slider', tabindex: '0', 'data-rotary': k.id,
      'aria-label': k.label, 'aria-valuemin': String(k.min), 'aria-valuemax': String(k.max),
      title: 'Drag to turn · Drag arc dots to set Min/Max limits · Double-click to open device · ⌥-click to reset',
      'data-info': `${k.label} · drag up/down (Shift = fine) · drag arc dots for Min/Max limits · double-click to open device · ⌥-click to reset`,
      style: { '--prism-delay': (-idx * 1.1) + 's' },
    }, svg, cap);

    const syncLimitDots = () => {
      const lim = getKnobLimits(k);
      const span = k.max - k.min;
      const loNorm = Math.max(0, Math.min(1, (lim.min - k.min) / span));
      const hiNorm = Math.max(0, Math.min(1, (lim.max - k.min) / span));
      const loDeg = -135 + loNorm * 270;
      const hiDeg = -135 + hiNorm * 270;
      const [lx0, ly0] = _polar(40, 40, 31, loDeg);
      const [lx, ly] = _polar(40, 40, 38.2, loDeg);
      const [hx0, hy0] = _polar(40, 40, 31, hiDeg);
      const [hx, hy] = _polar(40, 40, 38.2, hiDeg);
      minDot.stem.setAttribute('x1', lx0.toFixed(2)); minDot.stem.setAttribute('y1', ly0.toFixed(2));
      minDot.stem.setAttribute('x2', lx.toFixed(2));  minDot.stem.setAttribute('y2', ly.toFixed(2));
      maxDot.stem.setAttribute('x1', hx0.toFixed(2)); maxDot.stem.setAttribute('y1', hy0.toFixed(2));
      maxDot.stem.setAttribute('x2', hx.toFixed(2));  maxDot.stem.setAttribute('y2', hy.toFixed(2));
      [minDot.hit, minDot.vis].forEach((c) => { c.setAttribute('cx', lx.toFixed(2)); c.setAttribute('cy', ly.toFixed(2)); });
      [maxDot.hit, maxDot.vis].forEach((c) => { c.setAttribute('cx', hx.toFixed(2)); c.setAttribute('cy', hy.toFixed(2)); });
      minDot.g.classList.toggle('active', lim.min > k.min + 1e-4);
      maxDot.g.classList.toggle('active', lim.max < k.max - 1e-4);
      limZonePath.setAttribute('d', lim.isCustom ? _arcPath(40, 40, 31, loDeg, hiDeg) : '');
      dial.classList.toggle('has-limits', lim.isCustom);
    };

    const bindLimitDotDrag = (dotObj, which) => {
      dotObj.g.onpointerdown = (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.altKey) {
          const cur = getKnobLimits(k);
          setKnobLimits(k.id, which === 'min' ? k.min : cur.min, which === 'max' ? k.max : cur.max);
          return;
        }
        const now = Date.now();
        if (dotObj.g._lastDownAt && (now - dotObj.g._lastDownAt) < 300) {
          dotObj.g._lastDownAt = 0;
          const cur = getKnobLimits(k);
          setKnobLimits(k.id, which === 'min' ? k.min : cur.min, which === 'max' ? k.max : cur.max);
          return;
        }
        dotObj.g._lastDownAt = now;
        dotObj.g.classList.add('dragging');
        HX.dragging = true;
        const rect = svg.getBoundingClientRect ? svg.getBoundingClientRect() : { left: 0, top: 0, width: 80, height: 80 };
        const cx = rect.left + rect.width / 2;
        const cy = rect.top + rect.height / 2;
        const updateFromPtr = (ev) => {
          let deg = (Math.atan2(ev.clientY - cy, ev.clientX - cx) * 180 / Math.PI) + 90;
          if (deg > 180) deg -= 360;
          if (deg < -180) deg += 360;
          deg = Math.max(-135, Math.min(135, deg));
          const norm = (deg + 135) / 270;
          const val = k.min + norm * (k.max - k.min);
          const cur = getKnobLimits(k);
          const next = which === 'min'
            ? setKnobLimits(k.id, val, cur.max)
            : setKnobLimits(k.id, cur.min, val);
          const vEl = root.querySelector ? root.querySelector('#val_' + k.id) : null;
          if (vEl && next) {
            vEl.textContent = (which === 'min' ? 'Min ' : 'Max ') + k.fmt(which === 'min' ? next.min : next.max);
          }
        };
        updateFromPtr(e);
        const onUp = () => {
          dotObj.g.classList.remove('dragging');
          HX.dragging = false;
          const vEl = root.querySelector ? root.querySelector('#val_' + k.id) : null;
          if (vEl) vEl.textContent = k.fmt(state[k.id]);
          if (window.removeEventListener) {
            window.removeEventListener('pointermove', updateFromPtr);
            window.removeEventListener('pointerup', onUp);
            window.removeEventListener('pointercancel', onUp);
          }
        };
        if (window.addEventListener) {
          window.addEventListener('pointermove', updateFromPtr);
          window.addEventListener('pointerup', onUp);
          window.addEventListener('pointercancel', onUp);
        }
      };
      dotObj.g.ondblclick = (e) => {
        e.preventDefault();
        e.stopPropagation();
        const cur = getKnobLimits(k);
        setKnobLimits(k.id, which === 'min' ? k.min : cur.min, which === 'max' ? k.max : cur.max);
      };
    };
    bindLimitDotDrag(minDot, 'min');
    bindLimitDotDrag(maxDot, 'max');

    const syncDial = (v) => {
      const span = k.max - k.min;
      const norm = Math.max(0, Math.min(1, (v - k.min) / span));
      const deg = -135 + norm * 270;
      if (dial.style && dial.style.setProperty) dial.style.setProperty('--norm', norm.toFixed(3));
      if (cap.style && cap.style.setProperty) cap.style.setProperty('--deg', deg.toFixed(1) + 'deg');
      dial.classList.toggle('active', bi ? Math.abs(v) >= 0.015 : norm > 0.005);
      if (fgPath) fgPath.setAttribute('d', bi ? _arcPath(40, 40, 31, 0, deg) : _arcPath(40, 40, 31, -135, deg));
      syncLimitDots();
      dial.setAttribute('aria-valuenow', String(v));
      dial.setAttribute('aria-valuetext', k.fmt(v));
      const vEl = root.querySelector ? root.querySelector('#val_' + k.id) : null;
      if (vEl) vEl.textContent = k.fmt(v);
    };
    const commitVal = (nv) => {
      cancelPresetCrossfade();
      markUserInput(k.id, true);
      const lim = getKnobLimits(k);
      const clamped = Math.max(lim.min, Math.min(lim.max, +(nv).toFixed(k.step >= 1 ? 0 : 2)));
      if (state.slowMo && state.slowMoKnobs && state.slowMoKnobs[k.id]) {
        const curAuto = slowMoEvalAtBeats(currentSlowMoBeats(Date.now()), { bias: {} })[k.id];
        if (typeof curAuto === 'number') {
          if (!state._slowMoBias) state._slowMoBias = {};
          state._slowMoBias[k.id] = +(clamped - curAuto).toFixed(3);
        }
      }
      state[k.id] = clamped;
      syncDial(clamped);
      syncLoadShedDom(root);
      applyMacroMappings(k, isKnobEnabled(k.id) && !isKnobShedByLoad(k.id) ? (k.isCustom ? effectiveParamValue(k.id, state, null) : clamped) : bypassValueForKnob(k.id));
      if (HX.recordAutomationPoint) HX.recordAutomationPoint(k.id, clamped);
      pushState();
    };
    _dialSyncFns[k.id] = syncDial;
    syncDial(state[k.id]);

    dial.onpointerdown = (e) => {
      if (state.midiLearn || e.button !== 0) return;
      if (e.altKey) { e.preventDefault(); e.stopPropagation(); commitVal(k.def); return; }
      if (state.mapMode) {
        e.preventDefault(); e.stopPropagation();
        state.mappingKnob = k.id;
        if (HX.toast) HX.toast(`Click any parameter in Device View below to map "${knobLabel(k)}"`, 2600);
        render();
        return;
      }
      const now = Date.now();
      if (dial._lastDownAt && (now - dial._lastDownAt) < 300 && Math.hypot(e.clientX - (dial._lastDownX || 0), e.clientY - (dial._lastDownY || 0)) < 8) {
        dial._lastDownAt = 0;
        dial._dblHandledAt = now;
        e.preventDefault();
        e.stopPropagation();
        openDeviceForControl(k.id);
        return;
      }
      dial._lastDownAt = now;
      dial._lastDownX = e.clientX;
      dial._lastDownY = e.clientY;
      e.preventDefault();
      dial.focus();
      const startY = e.clientY, startX = e.clientX, span = k.max - k.min;
      let lastY = e.clientY, accVal = +state[k.id] || 0;
      let moved = false;
      _activeGestureControl = k.id;
      markUserInput(k.id, false);
      HX.dragging = true;
      dial.classList.add('dragging');
      if (dial.setPointerCapture && e.pointerId != null) try { dial.setPointerCapture(e.pointerId); } catch (_) {}
      const move = (ev) => {
        if (!moved && Math.hypot(ev.clientX - startX, ev.clientY - startY) >= 1.5) moved = true;
        if (!moved) { lastY = ev.clientY; return; }
        const dy = lastY - ev.clientY;
        lastY = ev.clientY;
        const sens = ev.shiftKey ? 480 : 140;
        accVal = Math.max(k.min, Math.min(k.max, accVal + (dy / sens) * span));
        commitVal(accVal);
      };
      const up = () => {
        _activeGestureControl = null;
        markUserInput(k.id, moved);
        HX.dragging = false;
        dial.classList.remove('dragging');
        if (window.removeEventListener) {
          window.removeEventListener('pointermove', move);
          window.removeEventListener('pointerup', up);
          window.removeEventListener('pointercancel', up);
        }
      };
      if (window.addEventListener) {
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
        window.addEventListener('pointercancel', up);
      }
    };
    dial.ondblclick = (e) => {
      if (state.midiLearn) return;
      e.stopPropagation();
      if (dial._dblHandledAt && Date.now() - dial._dblHandledAt < 450) return;
      openDeviceForControl(k.id);
    };
    dial.addEventListener('wheel', (e) => {
      e.preventDefault(); e.stopPropagation();
      commitVal(state[k.id] + (e.deltaY < 0 ? 1 : -1) * (e.shiftKey ? 0.01 : 0.04) * (k.max - k.min));
    }, { passive: false });
    dial.addEventListener('keydown', (e) => {
      const step = (e.shiftKey ? 0.01 : 0.05) * (k.max - k.min);
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); commitVal(state[k.id] + step); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); commitVal(state[k.id] - step); }
      else if (e.key === 'Backspace' || e.key === 'Delete') { e.preventDefault(); commitVal(k.def); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openDeviceForControl(k.id); }
    });
    return dial;
  }

  function makeDjFaderEl(f, idx, root) {
    const h = HX.h;
    const fill = h('div.fx-fader-fill');
    const thumb = h('div.fx-fader-cap');
    const track = h('div.fx-fader-track.dj-fader-track', {
      role: 'slider', tabindex: '0', 'data-param': f.id,
      'aria-label': f.label, 'aria-valuemin': String(f.min), 'aria-valuemax': String(f.max),
      title: 'Drag to adjust · Double-click to open device · ⌥-click to reset',
      'data-info': `${f.label} · drag (Shift = fine) · double-click to open device · ⌥-click to reset`,
      style: { '--prism-delay': (-idx * 1.8) + 's' },
    }, h('div.fx-fader-ticks', { 'aria-hidden': 'true' }), fill, thumb);

    const syncFader = (v) => {
      const pct = Math.max(0, Math.min(100, ((v - f.min) / (f.max - f.min)) * 100));
      fill.style.height = pct.toFixed(1) + '%';
      thumb.style.bottom = `calc(${(pct / 100).toFixed(4)} * (100% - 22px))`;
      track.classList.toggle('active', pct > 0.5);
      track.setAttribute('aria-valuenow', String(v));
      track.setAttribute('aria-valuetext', f.fmt(v));
      const vEl = root.querySelector('#val_' + f.id);
      if (vEl) vEl.textContent = f.fmt(v);
    };
    const commitVal = (nv) => {
      cancelPresetCrossfade();
      markUserInput(f.id, true);
      const clamped = Math.max(f.min, Math.min(f.max, +(nv).toFixed(f.step >= 1 ? 0 : 2)));
      state[f.id] = clamped;
      syncFader(clamped);
      applyMacroMappings(f, clamped);
      if (HX.recordAutomationPoint) HX.recordAutomationPoint(f.id, clamped);
      pushState();
    };
    syncFader(state[f.id]);

    track.onpointerdown = (e) => {
      if (state.midiLearn || e.button !== 0) return;
      if (e.altKey) { e.preventDefault(); e.stopPropagation(); commitVal(f.def); return; }
      const now = Date.now();
      if (!state.mapMode && track._lastDownAt && (now - track._lastDownAt) < 300 && Math.hypot(e.clientX - (track._lastDownX || 0), e.clientY - (track._lastDownY || 0)) < 8) {
        track._lastDownAt = 0;
        track._dblHandledAt = now;
        e.preventDefault();
        e.stopPropagation();
        openDeviceForControl(f.id);
        return;
      }
      track._lastDownAt = now;
      track._lastDownX = e.clientX;
      track._lastDownY = e.clientY;
      e.preventDefault();
      track.focus();
      const startY = e.clientY, startX = e.clientX, span = f.max - f.min;
      let lastY = e.clientY, accVal = +state[f.id] || 0;
      const onCap = !!(e.target && e.target.closest && e.target.closest('.fx-fader-cap'));
      let moved = false;
      _activeGestureControl = f.id;
      markUserInput(f.id, false);
      HX.dragging = true;
      track.classList.add('dragging');
      if (track.setPointerCapture && e.pointerId != null) try { track.setPointerCapture(e.pointerId); } catch (_) {}
      const setFromY = (cy) => {
        const r = track.getBoundingClientRect();
        const norm = Math.max(0, Math.min(1, (r.bottom - cy) / Math.max(1, r.height)));
        accVal = f.min + norm * span;
        commitVal(accVal);
      };
      const move = (ev) => {
        if (!moved && Math.hypot(ev.clientX - startX, ev.clientY - startY) >= 1.5) moved = true;
        if (!moved) { lastY = ev.clientY; return; }
        const dy = lastY - ev.clientY;
        lastY = ev.clientY;
        if (ev.shiftKey) {
          accVal = Math.max(f.min, Math.min(f.max, accVal + (dy / 420) * span));
          commitVal(accVal);
        } else {
          setFromY(ev.clientY);
        }
      };
      const up = (ev) => {
        _activeGestureControl = null;
        markUserInput(f.id, true);
        HX.dragging = false;
        track.classList.remove('dragging');
        if (window.removeEventListener) {
          window.removeEventListener('pointermove', move);
          window.removeEventListener('pointerup', up);
          window.removeEventListener('pointercancel', up);
        }
        if (!moved && !onCap) setFromY(ev.clientY);
      };
      if (window.addEventListener) {
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
        window.addEventListener('pointercancel', up);
      }
    };
    track.ondblclick = (e) => {
      if (state.midiLearn) return;
      e.stopPropagation();
      if (track._dblHandledAt && Date.now() - track._dblHandledAt < 450) return;
      openDeviceForControl(f.id);
    };
    track.addEventListener('wheel', (e) => {
      e.preventDefault(); e.stopPropagation();
      commitVal(state[f.id] + (e.deltaY < 0 ? 1 : -1) * (e.shiftKey ? 0.01 : 0.04) * (f.max - f.min));
    }, { passive: false });
    track.addEventListener('keydown', (e) => {
      const step = (e.shiftKey ? 0.01 : 0.05) * (f.max - f.min);
      if (e.key === 'ArrowUp' || e.key === 'ArrowRight') { e.preventDefault(); commitVal(state[f.id] + step); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowLeft') { e.preventDefault(); commitVal(state[f.id] - step); }
      else if (e.key === 'Backspace' || e.key === 'Delete') { e.preventDefault(); commitVal(f.def); }
      else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openDeviceForControl(f.id); }
    });
    return track;
  }

  /* The bar's last measured width: render() builds a new bar on every visit, and reading clientWidth right after
     that forces a full layout of the whole new view. Render uses this number instead; the bar's ResizeObserver
     (set up in render) measures for real one frame later and corrects it. */
  let lastDjBarW = 0;
  function isNarrowDjBar(barEl, cachedOnly) {
    if (cachedOnly && lastDjBarW > 40) return lastDjBarW < (state.slowMo ? 1320 : 1140);
    if (barEl && barEl.clientWidth > 40) { lastDjBarW = barEl.clientWidth; return lastDjBarW < (state.slowMo ? 1320 : 1140); }
    if (typeof window === 'undefined' || !window.innerWidth) return false;
    return window.innerWidth > 0 && window.innerWidth < 860;
  }

  function syncDjBarResponsive(djBarEl, cachedOnly) {
    const bar = djBarEl || (typeof document !== 'undefined' && document.querySelector ? document.querySelector('#viewDj .dj-bar') : null);
    if (!bar || !bar.querySelectorAll) return;
    const narrow = isNarrowDjBar(bar, cachedOnly);
    const unchanged = bar._djNarrowApplied === narrow;
    bar._djNarrowApplied = narrow;
    bar.querySelectorAll('.dj-wide-btn').forEach((el) => {
      el.hidden = narrow;
      if (narrow) {
        if (el.dataset) delete el.dataset.pin;
        if (el.removeAttribute) el.removeAttribute('data-pin');
      } else {
        if (el.dataset) el.dataset.pin = '1';
        if (el.setAttribute) el.setAttribute('data-pin', '1');
      }
    });
    const root = document.getElementById ? document.getElementById('viewDj') : null;
    const narrowItems = root && root.querySelectorAll ? root.querySelectorAll('.dj-narrow-item') : bar.querySelectorAll('.dj-narrow-item');
    narrowItems.forEach((el) => {
      el.hidden = !narrow;
      if (narrow) {
        if (el.dataset) el.dataset.hxMore = '1';
        if (el.setAttribute) el.setAttribute('data-hx-more', '1');
      } else {
        if (el.dataset) delete el.dataset.hxMore;
        if (el.removeAttribute) el.removeAttribute('data-hx-more');
      }
    });
    /* from render(): the overflow folder already re-measures itself on the next frame (bindToolbarOverflow) */
    if (!cachedOnly && !unchanged && bar._hxOverflow && typeof bar._hxOverflow.reflow === 'function') {
      bar._hxOverflow.reflow();
    }
  }

  const DRIFT_GRID_OPTS = [
    [0.25, '1/4', 'Synced Dubstep Wobble: 1/4 note'],
    [0.125, '1/8', 'Synced Dubstep Wobble: 1/8 note'],
    [0.0833, '1/8T', 'Synced Triplet Wobble: 1/8T'],
    [0.0625, '1/16', 'Synced Fast Wobble: 1/16 note'],
    [4, '4b', 'LFO Drift cycle: 4 bars'],
    [8, '8b', 'LFO Drift cycle: 8 bars'],
    [16, '16b', 'LFO Drift cycle: 16 bars'],
    [32, '32b', 'LFO Drift cycle: 32 bars'],
  ];

  function render() {
    const root = document.getElementById('viewDj');
    if (!root) return;
    _dialSyncFns = {};
    root.dataset.djTheme = state.theme;
    root.dataset.slowMo = state.slowMo ? '1' : '0';
    const app = document.getElementById('app');
    if (app && !app.dataset.djPeek) app.dataset.djPeek = state.peek;
    ensurePeekResizer();
    const h = HX.h;
    const opt = (v, label, cur) => h('option', { value: v, selected: cur === v }, label);
    const cls = (...c) => c.filter(Boolean).join(' ') || null;
    const ccBadge = id => {
      const c = ccFor(id);
      if (!c) return null;
      const busName = { master: 'Master', drums: 'Drums', music: 'Music', vocals: 'Vocals' }[state.bus] || 'Master';
      const spec = ALL_PARAMS.find(x => x.id === id);
      const pName = spec ? spec.label : id.replace(/^pad:/, '');
      return h('span.dj-cc', { title: `${c} → ${busName} · ${pName}` }, `${c} · ${busName}: ${pName}`);
    };
    const midiLabel = state.midiLearn
      ? (state.learningParam ? `Twist MIDI CC for ${state.learningParam}…` : 'MIDI Learn: click any fader/knob/pad')
      : 'MIDI Learn';
    const mappedCount = Object.keys(state.midiMap).length;
    const isoLive = state.connected && (link.paramCount == null || link.paramCount >= 28);
    const narrowBar = isNarrowDjBar();

    const toggleMidiLearn = () => {
      state.midiLearn = !state.midiLearn;
      state.learningParam = null;
      if (state.midiLearn) initMidi();
      render();
    };

    const nearVal = (a, b) => Math.abs((+a || 0) - b) < 0.015;
    const setQuickKnobVal = (kSpec, nv, extraFn) => {
      cancelPresetCrossfade();
      markUserInput(kSpec.id, true);
      const clamped = Math.max(kSpec.min, Math.min(kSpec.max, +(nv).toFixed(kSpec.step >= 1 ? 0 : 2)));
      if (state.slowMo && state.slowMoKnobs && state.slowMoKnobs[kSpec.id]) {
        const curAuto = slowMoEvalAtBeats(currentSlowMoBeats(Date.now()), { bias: {} })[kSpec.id];
        if (typeof curAuto === 'number') {
          if (!state._slowMoBias) state._slowMoBias = {};
          state._slowMoBias[kSpec.id] = +(clamped - curAuto).toFixed(3);
        }
      }
      state[kSpec.id] = clamped;
      if (extraFn) extraFn();
      applyMacroMappings(kSpec, isKnobEnabled(kSpec.id) && !isKnobShedByLoad(kSpec.id)
        ? (kSpec.isCustom ? effectiveParamValue(kSpec.id, state, null) : clamped)
        : bypassValueForKnob(kSpec.id));
      if (HX.recordAutomationPoint) HX.recordAutomationPoint(kSpec.id, clamped);
      render();
      pushState();
    };

    const makeKnobOptsEl = (k, maps) => {
      const wrap = (row1, row2) => h('div.dj-knob-opts', {
        onpointerdown: (e) => e.stopPropagation(),
        ondblclick: (e) => e.stopPropagation(),
      }, row1, row2);
      const valRow = (pairs, extraFn) => h('div.dj-knob-sub', null,
        pairs.map(([v, lbl]) => h('button', {
          type: 'button',
          class: cls(nearVal(state[k.id], v) && 'on'),
          title: `${knobLabel(k)}: ${lbl}`,
          onclick: (e) => { e.stopPropagation(); setQuickKnobVal(k, v, extraFn); },
        }, lbl)));

      if (k.id === 'filter_pos') {
        const curMode = state.filter_mode || 'lp_hp';
        return wrap(
          h('div.dj-knob-sub', { role: 'group', 'aria-label': 'Filter mode' },
            [['lp_hp', 'LP/HP', 'deep_kill'], ['wah', 'Wah', 'wah_bp'], ['vowel', 'Vowel', 'vowel_talk']].map(([m, lbl, kp]) => h('button', {
              type: 'button',
              class: cls(curMode === m && 'on'),
              title: `Filter mode: ${lbl}`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('filter_mode', true);
                state.filter_mode = m;
                if (!state.knobPresets) state.knobPresets = defaultKnobPresets();
                state.knobPresets.filter_pos = kp;
                delete link.sent[4];
                render();
                pushState();
              },
            }, lbl))),
          valRow([[-0.42, 'LP'], [0.0, 'Flat'], [0.42, 'HP']])
        );
      }
      if (k.id === 'filter_res') {
        const curRes = (state.knobPresets && state.knobPresets.filter_res) || 'warm_vocal';
        return wrap(
          h('div.dj-knob-sub', { role: 'group', 'aria-label': 'Resonance character' },
            [['res_smooth', 'Smooth', 'butterworth'], ['res_warm', 'Warm', 'warm_vocal'], ['res_acid', 'Acid', 'acid_whistle']].map(([pid, lbl, altId]) => h('button', {
              type: 'button',
              class: cls((curRes === pid || curRes === altId) && 'on'),
              title: `Resonance character: ${lbl}`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('filter_res_char', false);
                if (!state.knobPresets) state.knobPresets = defaultKnobPresets();
                state.knobPresets.filter_res = pid;
                render();
                pushState();
              },
            }, lbl))),
          valRow([[0.15, '15%'], [0.35, '35%'], [0.60, '60%']])
        );
      }
      if (k.id === 'filter_drift') {
        return wrap(
          h('div.dj-knob-sub.drift-grid', { role: 'group', 'aria-label': 'LFO Drift cycle' },
            DRIFT_GRID_OPTS.map(([b, lbl, tip]) => h('button', {
              type: 'button',
              class: cls(Math.abs((+state.drift_bars || 16) - b) < 0.005 && 'on'),
              'data-dbars': String(b),
              title: tip,
            }, lbl))),
          valRow([[0.22, 'Subtle'], [0.45, 'Med'], [0.72, 'Wide']])
        );
      }
      if (k.id === 'washout') {
        return wrap(
          h('div.dj-knob-sub.drop-row', { style: { gridTemplateColumns: '1fr' } },
            h('button#djDrop.dj-drop-btn', {
              type: 'button',
              class: cls('dj-drop-btn', state.dropArmed && 'on'),
              'data-action': 'drop',
              title: 'Return Washout to 0 on the next downbeat',
            }, state.dropArmed ? 'Drop Armed…' : 'Drop on Beat')),
          valRow([[0.22, 'Mist'], [0.48, 'Lift'], [0.76, 'Peak']])
        );
      }
      if (k.id === 'reverb_mix') {
        const curRev = state.reverb_mode || 'hall';
        return wrap(
          h('div.dj-knob-sub', { role: 'group', 'aria-label': 'Reverb mode' },
            [['hall', 'Hall'], ['plate', 'Plate'], ['shimmer', 'Shim']].map(([m, lbl]) => h('button', {
              type: 'button',
              class: cls(curRev === m && 'on'),
              title: `Reverb mode: ${lbl}`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('reverb_mode', true);
                state.reverb_mode = m;
                syncKnobPresetsToState();
                render();
                pushState();
              },
            }, lbl))),
          valRow([[0.20, '20%'], [0.40, '40%'], [0.65, '65%']])
        );
      }
      if (k.id === 'reverb_size') {
        return wrap(
          valRow([[0.32, 'Tight'], [0.62, 'Club'], [0.88, 'Lush']]),
          valRow([[0.22, 'Short'], [0.52, 'Med'], [0.96, 'Inf']])
        );
      }
      if (k.id === 'delay_mix') {
        const modeLbl = { pingpong: 'Ping', tape: 'Tape', dub: 'Dub', stereo: 'Stereo', slap: 'Slap', shimmer: 'Shim' };
        return wrap(
          h('div.dj-delay-opts', null,
            h('div.dj-knob-sub.delay-modes', { role: 'group', 'aria-label': 'Delay mode' },
              DELAY_MODES.map(m => h('button', {
                type: 'button',
                class: cls(state.delay_mode === m && 'on'),
                'data-dmode': m,
                title: `Delay type: ${m}`,
              }, modeLbl[m] || m))),
            h('div.dj-knob-sub.delay-divs', { role: 'group', 'aria-label': 'Delay time' },
              DELAY_DIVS.map(d => h('button', {
                type: 'button',
                class: cls(state.delay_div === d && 'on'),
                'data-ddiv': d,
                title: d === '1/8T' ? '1/8 Triplet delay' : `Delay time: ${d}`,
              }, d === '1 bar' ? '1b' : d === '2 bar' ? '2b' : d))))
        );
      }
      if (k.id === 'delay_fb') {
        return wrap(
          h('div.dj-knob-sub', { role: 'group', 'aria-label': 'Delay sync feel' },
            ['1/8', '3/16', '1/4'].map(d => h('button', {
              type: 'button',
              class: cls(state.delay_div === d && 'on'),
              'data-ddiv': d,
              title: `Delay time: ${d}`,
            }, d))),
          valRow([[0.20, 'Slap'], [0.45, 'Echo'], [0.74, 'Dub']])
        );
      }
      if (k.id === 'phaser_mix') {
        const curStg = +state.phaser_stages || 4;
        return wrap(
          h('div.dj-knob-sub.cols-4', { role: 'group', 'aria-label': 'Phaser stages' },
            [[2, '2-Stg'], [4, '4-Stg'], [6, '6-Stg'], [8, '8-Stg']].map(([stg, lbl]) => h('button', {
              type: 'button',
              class: cls(curStg === stg && 'on'),
              title: `${stg}-Stage Phaser`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('phaser_stages', true);
                state.phaser_stages = stg;
                syncKnobPresetsToState();
                render();
                pushState();
              },
            }, lbl))),
          valRow([[0.18, 'Silk'], [0.42, 'Swirl'], [0.72, 'Jet']])
        );
      }
      if (k.id === 'width_mod') {
        const isMono = !!state._forceMonoWidth;
        return wrap(
          h('div.dj-knob-sub', { role: 'group', 'aria-label': 'Stereo image' },
            h('button', {
              type: 'button',
              class: cls(isMono && 'on'),
              title: 'Mono check (collapse stereo width to mono)',
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('width_mod', true);
                state._forceMonoWidth = true;
                state.width_mod = 0;
                if (!state.knobPresets) state.knobPresets = defaultKnobPresets();
                state.knobPresets.width_mod = 'mono_0';
                delete link.sent[12];
                render();
                pushState();
              },
            }, 'Mono'),
            h('button', {
              type: 'button',
              class: cls(!isMono && nearVal(state.width_mod, 0.25) && 'on'),
              title: 'Natural stereo image',
              onclick: (e) => {
                e.stopPropagation();
                setQuickKnobVal(k, 0.25, () => {
                  state._forceMonoWidth = false;
                  if (!state.knobPresets) state.knobPresets = defaultKnobPresets();
                  state.knobPresets.width_mod = 'natural_15';
                  delete link.sent[12];
                });
              },
            }, '100%'),
            h('button', {
              type: 'button',
              class: cls(!isMono && nearVal(state.width_mod, 0.62) && 'on'),
              title: 'Wide stereo spread',
              onclick: (e) => {
                e.stopPropagation();
                setQuickKnobVal(k, 0.62, () => {
                  state._forceMonoWidth = false;
                  if (!state.knobPresets) state.knobPresets = defaultKnobPresets();
                  state.knobPresets.width_mod = 'wide_55';
                  delete link.sent[12];
                });
              },
            }, 'Wide')),
          h('div.dj-knob-sub', { role: 'group', 'aria-label': 'Width spread' },
            [[0.12, 'Tight'], [0.40, 'Air'], [0.80, '3D']].map(([v, lbl]) => h('button', {
              type: 'button',
              class: cls(!isMono && nearVal(state.width_mod, v) && 'on'),
              title: `Stereo spread: ${lbl}`,
              onclick: (e) => {
                e.stopPropagation();
                setQuickKnobVal(k, v, () => {
                  state._forceMonoWidth = false;
                  delete link.sent[12];
                });
              },
            }, lbl)))
        );
      }
      if (k.id === 'pump_depth') {
        const curRate = state.pump_rate || '1/4';
        return wrap(
          h('div.dj-knob-sub.cols-4.dj-pump-rate', { role: 'group', 'aria-label': 'Pump rate and auto beat' },
            ...['1/4', '1/8', '1/2'].map(r => h('button', {
              type: 'button',
              class: cls(curRate === r && 'on'),
              title: `Pump rate: ${r}`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('pump_rate', true);
                state.pump_rate = r;
                syncKnobPresetsToState();
                render();
                pushState();
              },
            }, r)),
            h('button#djPumpAutoBeat.dj-pump-tog', {
              type: 'button',
              class: cls('dj-pump-tog', state.pump_auto_beat && 'on'),
              'aria-pressed': String(!!state.pump_auto_beat),
              title: 'Auto Beat: sync gentle sidechain pump cleanly to detected beat grid',
            }, 'Auto Beat')),
          h('div.dj-knob-sub.dj-pump-opts.cols-2', {
            role: 'group',
            'aria-label': 'Pump timing and drum dry options',
            style: { gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' },
            onpointerdown: (e) => e.stopPropagation(),
            ondblclick: (e) => e.stopPropagation(),
          },
            h('button#djPumpShift.dj-pump-tog', {
              type: 'button',
              class: cls('dj-pump-tog', state.pump_shift_beat && 'on'),
              'aria-pressed': String(!!state.pump_shift_beat),
              'data-info': 'Shift the start of the pump +1 beat so Beat 1 (the downbeat) plays un-ducked at full impact',
              title: '+1 Beat: skip Beat 1 so the downbeat is never cut out',
            }, '+1 Beat'),
            h('button#djPumpDrumsDry.dj-pump-tog', {
              type: 'button',
              class: cls('dj-pump-tog', state.pump_drums_dry && 'on'),
              'aria-pressed': String(!!state.pump_drums_dry),
              'data-info': 'Let drums and kick transients play dry so the pump only ducks synths, pads, vocals, and tails',
              title: 'Drums Dry: keep drum hits & kick punch un-ducked while everything else pumps',
            }, 'Drums Dry'))
        );
      }
      if (k.id === 'saturation') {
        const curSat = state.sat_mode || 'tape';
        return wrap(
          h('div.dj-knob-sub', { role: 'group', 'aria-label': 'Saturation circuit' },
            [['tape', 'Tape'], ['tube', 'Tube'], ['warm', 'Warm']].map(([m, lbl]) => h('button', {
              type: 'button',
              class: cls(curSat === m && 'on'),
              title: `Saturation circuit: ${lbl}`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('sat_mode', true);
                state.sat_mode = m;
                syncKnobPresetsToState();
                render();
                pushState();
              },
            }, lbl))),
          valRow([[0.16, 'Gentle'], [0.36, 'Glue'], [0.65, 'Hot']])
        );
      }
      if (k.id === 'distortion') {
        const curDist = state.dist_mode || 'soft';
        return wrap(
          h('div.dj-knob-sub.cols-4.dj-dist-modes', { role: 'group', 'aria-label': 'Distortion circuit' },
            [['soft', 'Soft'], ['tape_crunch', 'Crunch'], ['fuzz', 'Fuzz'], ['fold', 'Fold']].map(([m, lbl]) => h('button', {
              type: 'button',
              class: cls(curDist === m && 'on'),
              title: `Distortion circuit: ${lbl}`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('dist_mode', true);
                state.dist_mode = m;
                syncKnobPresetsToState();
                render();
                pushState();
              },
            }, lbl))),
          valRow([[0.14, 'Edge'], [0.35, 'Bite'], [0.64, 'Crush']])
        );
      }
      if (k.id === 'gate_depth') {
        const curRate = state.gate_rate || '1/16';
        const curPat = state.gate_pattern || 'trance';
        return wrap(
          h('div.dj-knob-sub.cols-4', { role: 'group', 'aria-label': 'Trance Gate rate' },
            ['1/4', '1/8', '1/8T', '1/16'].map((r) => h('button', {
              type: 'button',
              class: cls(curRate === r && 'on'),
              title: `Trance Gate rate: ${r}`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('gate_rate', true);
                state.gate_rate = r;
                syncKnobPresetsToState();
                render();
                pushState();
              },
            }, r))),
          h('div.dj-knob-sub', { role: 'group', 'aria-label': 'Trance Gate pattern' },
            [['pulse', 'Pulse'], ['trance', 'Trance'], ['chop', 'Chop']].map(([pat, lbl]) => h('button', {
              type: 'button',
              class: cls(curPat === pat && 'on'),
              title: `Trance Gate shape: ${lbl}`,
              onclick: (e) => {
                e.stopPropagation();
                markUserInput('gate_pattern', true);
                state.gate_pattern = pat;
                syncKnobPresetsToState();
                render();
                pushState();
              },
            }, lbl)))
        );
      }
      return wrap(
        valRow([[0, '0%'], [0.5, '50%'], [1.0, '100%']]),
        h('div.dj-knob-sub.cols-2', { role: 'group', 'aria-label': 'Macro actions' },
          h('button', {
            type: 'button',
            class: cls(maps.length > 0 && 'on'),
            title: 'Map or rename custom macro knob',
            onclick: (e) => { e.stopPropagation(); openKnobEditor(k, e.currentTarget); },
          }, 'Map'),
          h('button', {
            type: 'button',
            title: 'Reset custom macro to 0%',
            onclick: (e) => { e.stopPropagation(); setQuickKnobVal(k, 0); },
          }, 'Reset'))
      );
    };

    const makeKnobWetEl = (k) => {
      const isFilter = k.id === 'filter_pos';
      const isPump = k.id === 'pump_depth';
      const sliderId = isFilter ? 'djFilterWet' : (isPump ? 'djPumpWet' : ('djWet_' + k.id));
      const valId = isFilter ? 'val_filter_mix' : (isPump ? 'val_pump_mix' : ('val_wet_' + k.id));
      const gestKey = isFilter ? 'filter_mix' : (isPump ? 'pump_mix' : ('wet:' + k.id));
      const curPct = Math.round(getKnobWet(k.id) * 100);
      const recPct = Math.round(recommendedWetForKnob(k.id, state.preset) * 100);
      const ariaLbl = isFilter ? 'DJ Filter Wet/Dry Mix' : (isPump ? 'Pump Wet/Dry Mix' : (knobLabel(k) + ' Wet/Dry Mix'));
      const titleName = isFilter ? 'DJ Filter' : (isPump ? 'Pump' : knobLabel(k));
      const applyReset = (targetEl) => {
        const rec = recommendedWetForKnob(k.id, state.preset);
        const rp = Math.round(rec * 100);
        setKnobWet(k.id, rec, false);
        if (state._userTouchedKnobs) {
          delete state._userTouchedKnobs['wet:' + k.id];
          if (isFilter) delete state._userTouchedKnobs.filter_mix;
          if (isPump) delete state._userTouchedKnobs.pump_mix;
        }
        if (k.isCustom) {
          applyMacroMappings(k, isKnobEnabled(k.id) && !isKnobShedByLoad(k.id) ? effectiveParamValue(k.id, state, null) : bypassValueForKnob(k.id));
        }
        if (targetEl) targetEl.value = String(rp);
        const ro = root.querySelector ? root.querySelector('#' + valId) : null;
        if (ro) ro.textContent = rp + '%';
        pushState();
      };
      return h(isPump ? 'div.dj-filter-wet.dj-pump-wet.dj-knob-wet' : 'div.dj-filter-wet.dj-knob-wet', {
        onpointerdown: (e) => e.stopPropagation(),
        onclick: (e) => e.stopPropagation(),
        ondblclick: (e) => e.stopPropagation(),
      },
        h('span.dj-wet-lbl', null, 'Wet/Dry'),
        h('input.dj-wet-slider#' + sliderId, {
          type: 'range', min: '0', max: '100', step: '1',
          value: String(curPct),
          'aria-label': ariaLbl,
          title: `${titleName} Wet/Dry blend (default ${recPct}% · double-click or ⌥-click to reset to ${recPct}%)`,
          onpointerdown: (e) => {
            e.stopPropagation();
            _activeGestureControl = gestKey;
            markUserInput(gestKey, true);
            const clr = () => {
              _activeGestureControl = null;
              markUserInput(gestKey, true);
              if (typeof window !== 'undefined' && window.removeEventListener) {
                window.removeEventListener('pointerup', clr);
                window.removeEventListener('pointercancel', clr);
              }
            };
            if (typeof window !== 'undefined' && window.addEventListener) {
              window.addEventListener('pointerup', clr);
              window.addEventListener('pointercancel', clr);
            }
            if (e.altKey) {
              e.preventDefault();
              applyReset(e.currentTarget);
            }
          },
          oninput: (e) => {
            e.stopPropagation();
            cancelPresetCrossfade();
            markUserInput(gestKey, true);
            const rawVal = Number(e.target.value);
            const pct = Math.max(0, Math.min(100, Number.isFinite(rawVal) ? Math.round(rawVal) : 0));
            const w = setKnobWet(k.id, +(pct / 100).toFixed(2), false);
            if (k.isCustom) {
              applyMacroMappings(k, isKnobEnabled(k.id) && !isKnobShedByLoad(k.id) ? effectiveParamValue(k.id, state, null) : bypassValueForKnob(k.id));
            }
            const ro = root.querySelector ? root.querySelector('#' + valId) : null;
            if (ro) ro.textContent = Math.round(w * 100) + '%';
            pushState();
          },
          ondblclick: (e) => {
            e.preventDefault();
            e.stopPropagation();
            markUserInput(gestKey, false);
            applyReset(e.currentTarget);
          },
        }),
        h('span.dj-wet-val#' + valId, null, curPct + '%'));
    };

    function setRackMode(mode, genreId) {
      const next = (mode === 'dubstep' || mode === 'genre') ? mode : 'dj';
      if (next === 'genre') {
        if (genreId) state.genreId = genreId;
        if (!state.genreId || !genreById(state.genreId)) { state.rackMode = 'dj'; HX.djRackMode = 'dj'; render(); return; }
      }
      state.rackMode = next;
      HX.djRackMode = next;
      if (next === 'dubstep' && HX.dubstep && HX.dubstep.state && HX.dubstep.state.enabled && typeof HX.dubstep.attachToEngine === 'function') {
        HX.dubstep.attachToEngine();
      }
      render();
    }
    HX.setDjRackMode = setRackMode;
    HX.djRackMode = state.rackMode || 'dj';

    if (state.rackMode === 'dubstep' && HX.dubstep && typeof HX.dubstep.renderInto === 'function') {
      HX.dubstep.renderInto(root, setRackMode);
      return;
    }
    if (state.rackMode === 'genre' && HX.genres && typeof HX.genres.renderInto === 'function' && genreById(state.genreId)) {
      HX.genres.renderInto(root, setRackMode, state.genreId);
      return;
    }

    root.replaceChildren(
      h('div.dj-bar', null,
        h('div.dj-mode-seg', { role: 'group', 'aria-label': 'DJ Rack Mode' },
          h('button#djModeBtnDj', {
            type: 'button',
            class: 'active',
            'aria-pressed': 'true',
            onclick: () => setRackMode('dj'),
          }, 'DJ'),
          HX.djGenresMenu(setRackMode, state.rackMode, state.genreId)),
        h('button#djPowerToggle', {
          type: 'button',
          class: cls('dj-power-btn', state.djEnabled && 'on'),
          'data-pin': '1',
          'aria-pressed': String(!!state.djEnabled),
          title: state.djEnabled ? 'DJ Mode is ON — click to bypass Entrancer FX' : 'DJ Mode is OFF by default — click to enable DJ Mode FX',
          onclick: () => setDjEnabled(!state.djEnabled),
        }, h('span.dj-power-dot', { 'aria-hidden': 'true' }), state.djEnabled ? 'DJ: ON' : 'DJ: OFF'),
        h('span.dj-title', null, 'DJ Mode'),
        state.connected
          ? h('span.dj-live-badge', { 'data-info': isoLive
            ? 'The 3-Band Isolator, Performance Macros, open-source LV2 companions, 3 Master Faders, Hall/Plate/Shimmer Reverb, all 6 Delay modes & 7 divisions, Keep Lows, Drop and momentary Release FX pads drive the live rack on ' + (BUS_NAMES[state.bus] || state.bus)
            : 'The Performance Macros, 3 Master Faders, Drift bars, all 6 Delay modes/divisions, Keep Lows, Drop and momentary Release FX pads drive the HypnoMix Entrancer plug-in on ' + (BUS_NAMES[state.bus] || state.bus) + '. The 3-Band Isolator, its kills and variable Sub Hz shape the offline render only' }, 'Engine: Entrancer on ' + (BUS_NAMES[state.bus] || state.bus))
          : h('span.dj-preview-badge', { 'data-info': 'Preview only: ' + (link.reason || 'the Studio engine is not running') + '. The knobs do not change the sound until the HypnoMix Entrancer plug-in is on the bus' }, 'Preview only: ' + (link.reason ? 'not connected' : 'engine not running')),
        h('div.dj-peek-seg', { role: 'group', 'aria-label': 'Top strip view' },
          [['arrange', 'Arrange'], ['session', 'Session'], ['player', 'Tracks & Files'], ['off', 'Hide Strip']].map(([m, lbl]) => h('button', {
            type: 'button',
            id: m === 'player' ? 'djTabPlayer' : undefined,
            class: cls(state.peek === m && 'active'),
            'data-peek': m,
            'data-info': m === 'player'
              ? 'DJ Track Player & File Browser: switch between tracks/cues/scenes within the session, open saved songs/snapshots, or preview & load audio files'
              : undefined,
          }, lbl))),
        h('button#djDecksToggle', {
          type: 'button',
          class: cls('dj-decks-toggle-btn', HX.djHardware && HX.djHardware.getState && !HX.djHardware.getState().collapsed && 'active'),
          'data-pin': '1',
          'aria-pressed': String(!!(HX.djHardware && HX.djHardware.getState && !HX.djHardware.getState().collapsed)),
          'aria-expanded': String(!!(HX.djHardware && HX.djHardware.getState && !HX.djHardware.getState().collapsed)),
          title: 'Show or hide the Dual-Deck Hardware Console (hidden by default so DJ effects knobs take the full screen)',
          onclick: () => {
            if (HX.djHardware && typeof HX.djHardware.toggleDecks === 'function') {
              HX.djHardware.toggleDecks();
            }
          },
        }, 'DJ Decks'),
        h('label', null, 'Bus: ', h('select#djBus', null,
          opt('master', 'Master', state.bus), opt('drums', 'Drums Group', state.bus),
          opt('music', 'Music Group', state.bus), opt('vocals', 'Vocals Group', state.bus))),
        h('label', null, 'Preset: ', h('select#djPreset', null,
          PRESET_GROUPS.map(g => h('optgroup', { label: g.genre },
            g.items.map(it => opt(it.id, it.label, state.preset)))))),
        h('span.dj-slowmo-wrap', { 'data-pin': '1' },
          h('button#djSlowMo', {
            class: cls('dj-slowmo-btn', state.slowMo && 'active'),
            type: 'button',
            'data-pin': '1',
            'aria-pressed': String(!!state.slowMo),
            title: 'Slow-Mo: gentle tempo-synced knob automations that make repetitive sections breathe and evolve organically',
          }, h('span.dj-slowmo-dot', { 'aria-hidden': 'true' }), 'Slow-Mo'),
          h('span.dj-slowmo-ctls', {
            hidden: !state.slowMo,
          },
            h('select#djSlowMoPreset', {
              'aria-label': 'Slow-Mo preset',
              title: 'Slow-Mo evolution style (never maxes knobs out)',
            }, Object.values(SLOW_MO_PRESETS).map((sp) => opt(sp.id, sp.label, state.slowMoPreset))),
            h('span.dj-bar-slider-pill', {
              title: 'Slow-Mo phrase speed: Slow (48 bars) to Fast (1 bar)',
            },
              h('span.dj-pill-lbl.dj-pill-edge', null, 'Slow'),
              h('input#djSlowMoSpeed', {
                type: 'range', min: '0', max: '100', step: '1',
                value: String(Math.round(state.slowMoSpeed ?? 28)),
                'aria-label': 'Slow-Mo automation speed',
              }),
              h('span.dj-pill-lbl.dj-pill-edge', null, 'Fast'),
              h('span#val_slowmo_speed.dj-pill-val', null, Math.round(state.slowMoBars || 16) + 'b')),
            h('select#djSlowMoRate', {
              hidden: true,
              'aria-label': 'Slow-Mo tempo cycle',
              title: 'Tempo-synced Slow-Mo phrase speed',
            }, SLOW_MO_RATES.map((r) => opt(String(r.bars), r.label, String(Math.round(state.slowMoBars || 16))))))),
        h('span.dj-bar-slider-pill', {
          'data-pin': '1',
          title: 'CPU Performance / Effect Load: Minimal (4 mainstays) to Maximum (all 13 FX)',
        },
          h('span.dj-pill-lbl.dj-pill-edge', {
            title: 'Minimal CPU load: keeps DJ Filter, Reverb, Delay & Gentle Pump active while shedding secondary FX',
          }, 'Min'),
          h('input#djEffectLoad', {
            type: 'range', min: '0', max: '100', step: '1',
            value: String(Math.round(state.effectLoad ?? 75)),
            'aria-label': 'DJ effect CPU load Minimal to Maximum',
          }),
          h('span.dj-pill-lbl.dj-pill-edge', null, 'Max'),
          h('span#val_effect_load.dj-pill-val', null, maxActiveEffectsForLoad(state.effectLoad) >= 14 ? 'Max' : (maxActiveEffectsForLoad(state.effectLoad) + ' FX'))),
        h('label', null, 'Gear Theme: ', h('select#djTheme', null,
          opt('analog', 'Classic Analog', state.theme), opt('retro', 'Retro Console', state.theme),
          opt('club', 'Modern Club', state.theme), opt('neon', 'Neon Rack', state.theme),
          opt('studio', 'System Default', state.theme))),
        h('button#djChain', { class: cls(app && !app.classList.contains('bottom-min') && 'active'), type: 'button', title: 'Show or hide the Device Chain bar below DJ Mode' }, 'Device Chain'),
        h('button#djMapMode', { class: cls('dj-map-btn', state.mapMode && 'active'), type: 'button', title: 'Macro Map: click a DJ knob, then click any parameter in Device View to link them' }, state.mapMode ? 'Done Mapping' : 'Map'),
        h('button#djAddFx', { type: 'button', title: 'Add a plug-in / device to this bus so you can map DJ knobs to it' }, '+ Add FX'),
        mappedCount ? h('button#djClearMidi', { type: 'button' }, `Clear MIDI (${mappedCount})`) : null,
        h('button#djMidi', {
          class: cls('dj-wide-btn', state.midiLearn && 'active'),
          type: 'button',
          'data-pin': narrowBar ? null : '1',
          hidden: narrowBar,
        }, midiLabel),
        h('button#djReset', {
          class: 'dj-wide-btn',
          type: 'button',
          'data-pin': narrowBar ? null : '1',
          hidden: narrowBar,
          title: 'Reset all DJ controls, isolator, filter, macros, and companion FX to Clean Flat (Off)',
        }, 'Reset'),
        h('button#djMidiMore', {
          class: cls('dj-narrow-item', state.midiLearn && 'active'),
          type: 'button',
          'data-hx-more': narrowBar ? '1' : null,
          hidden: !narrowBar,
          onclick: toggleMidiLearn,
        }, midiLabel),
        h('button#djResetMore', {
          class: 'dj-narrow-item',
          type: 'button',
          'data-hx-more': narrowBar ? '1' : null,
          hidden: !narrowBar,
          title: 'Reset all DJ controls to Clean Flat (Off)',
          onclick: () => resetDj(),
        }, 'Reset')),

      /* Row 1 (Top): 1-Row Performance Knobs Deck */
      h('div.dj-panel.dj-knobs-panel', null,
        h('h3', { 'data-info': state.connected ? 'One-row Performance Knobs drive the HypnoMix Entrancer plug-in, open-source LV2 companions, and custom-mapped device parameters' : 'Double-click any knob or card to open its device · ✎ to map/rename · ⌥-click to reset' },
          h('span#djMacrosCount', null, `Performance Knobs (${KNOBS.filter(k => !k.isCustom || state.showCustomMacros || (state.macroMap[k.id] && state.macroMap[k.id].length) || (state.customLabels && state.customLabels[k.id])).length})`),
          h('span.dj-head-right', { style: { display: 'inline-flex', alignItems: 'center', gap: '8px', minWidth: '0' } },
            h('span.dj-hint', null, state.mapMode ? `Mapping "${knobLabel(KNOBS.find(x => x.id === state.mappingKnob) || KNOBS[0])}" → click any parameter in Device View` : 'Double-click knob → open device · ✎ → map/rename · ⌥-click → reset'),
            h('button#djToggleCustomMacros.dj-keeplows', {
              type: 'button',
              class: cls('dj-keeplows', state.showCustomMacros && 'on'),
              'aria-pressed': String(!!state.showCustomMacros),
              title: 'Show or hide assignable Custom Macro knob slots',
            }, state.showCustomMacros ? 'Hide Custom' : '+ Custom'))),
        h('div.dj-knobs.dj-knobs-row#djKnobsGrid', null, KNOBS.map((k, idx) => {
          const maps = state.macroMap[k.id] || [];
          const mapSummary = maps.length === 1 ? `${maps[0].devName} · ${maps[0].paramName}` : maps.length > 1 ? `${maps.length} params mapped` : null;
          const editBtn = h('button.dj-knob-edit', {
            type: 'button', title: 'Advanced Settings, Presets & Macro Map (or right-click knob)', 'aria-label': `Advanced settings for ${knobLabel(k)}`,
            onclick: (e) => { e.stopPropagation(); openKnobEditor(k, editBtn); },
          }, '⚙');
          const kPresetOpts = k.isCustom ? KNOB_PRESETS.custom : (KNOB_PRESETS[k.id] || []);
          const rawKPreset = (state.knobPresets && state.knobPresets[k.id]) || '';
          const resAlias = { res_smooth: 'butterworth', res_warm: 'warm_vocal', res_acid: 'acid_whistle' };
          const curKPreset = k.isCustom
            ? 'custom_idle'
            : ((k.id === 'filter_res' && resAlias[rawKPreset]) || rawKPreset || (kPresetOpts[0] && kPresetOpts[0].id) || '');
          const kOn = isKnobEnabled(k.id);
          const kShed = isKnobShedByLoad(k.id);
          const kAuto = !!(state.slowMoKnobs && state.slowMoKnobs[k.id]);
          const customLocked = !!(maps.length || (state.customLabels && state.customLabels[k.id]));
          return h('div', {
            class: cls(
              'dj-knob',
              k.hasDelayOpts && 'delay-card',
              (k.id === 'filter_pos' || k.id === 'pump_depth' || k.hasDelayOpts || k.hasDriftOpts) && 'feature-card',
              k.isCustom && 'custom-slot',
              !kOn && 'knob-off',
              kShed && 'knob-shed',
              state.slowMo && kOn && kAuto && 'auto-evolving',
              state.learningParam === k.id && 'learning',
              state.mapMode && state.mappingKnob === k.id && 'mapping',
              maps.length && 'mapped'
            ),
            'data-learn': k.id,
            'data-extra-fill': k.extraFill ? '1' : null,
            hidden: !!(k.isCustom && !state.showCustomMacros && !customLocked),
            title: `${knobLabel(k)} · double-click knob or card to open device`,
            style: { '--prism-delay': (-idx * 1.1) + 's' },
            ondblclick: (e) => {
              if (state.midiLearn) return;
              if (e.target && e.target.closest && e.target.closest('button, select, input, .dj-filter-wet, .dj-knob-toggles, .dj-knob-opts, .dj-knob-speed, .dj-limit-dot')) return;
              e.stopPropagation();
              openDeviceForControl(k.id);
            },
            oncontextmenu: (e) => { e.preventDefault(); openKnobEditor(k, e.currentTarget); },
          },
            h('div.dj-knob-head', {
              title: 'Double-click to open this effect in Device View',
              onclick: (e) => {
                if (state.midiLearn) return;
                if (e.target && e.target.closest && e.target.closest('.dj-knob-edit')) return;
                if (state.mapMode) { e.stopPropagation(); state.mappingKnob = k.id; render(); }
              },
            },
              h('span.dj-knob-name', null, knobLabel(k)),
              ccBadge(k.id),
              h('span.dj-knob-val', { id: 'val_' + k.id }, k.fmt(state[k.id])),
              editBtn),
            h('div.dj-knob-toggles', {
              onpointerdown: (e) => e.stopPropagation(),
              ondblclick: (e) => e.stopPropagation(),
            },
              h('button.dj-knob-onoff', {
                type: 'button',
                class: cls('dj-knob-onoff', kOn && 'on'),
                'data-konoff': k.id,
                'aria-pressed': String(kOn),
                'aria-label': `${knobLabel(k)} ${kOn ? 'On' : 'Off'}`,
                title: kOn ? `Turn ${knobLabel(k)} Off (bypasses effect while remembering knob position)` : `Turn ${knobLabel(k)} On`,
              }, kOn ? 'On' : 'Off'),
              h('button.dj-knob-auto', {
                type: 'button',
                class: cls('dj-knob-auto', state.slowMo && kAuto && 'on'),
                'data-kauto': k.id,
                'aria-pressed': String(!!(state.slowMo && kAuto)),
                'aria-label': `${knobLabel(k)} Slow-Mo Automation`,
                title: (state.slowMo && kAuto)
                  ? `Slow-Mo Auto On for ${knobLabel(k)} (click to hold steady)`
                  : `Turn on Slow-Mo gentle automation for ${knobLabel(k)}`,
              }, 'Auto')),
            k.id === 'delay_mix'
              ? h('div.dj-knob-dial-row.has-side', null,
                  makeDjKnobEl(k, idx, root),
                  h('div.dj-delay-side-src', {
                    role: 'group',
                    'aria-label': 'Delay input source',
                    onpointerdown: (e) => e.stopPropagation(),
                    ondblclick: (e) => e.stopPropagation(),
                  },
                    h('button#djDelayFull', {
                      type: 'button',
                      class: cls(!state.delayDrumsOnly && 'on'),
                      'data-dsrc': 'full',
                      'aria-pressed': String(!state.delayDrumsOnly),
                      title: 'Full Mix: feed full audio signal into Delay',
                    }, 'Full Mix'),
                    h('button#djDelayDrums', {
                      type: 'button',
                      class: cls(state.delayDrumsOnly && 'on'),
                      'data-dsrc': 'drums',
                      'aria-pressed': String(!!state.delayDrumsOnly),
                      title: 'Drums Only: percussive transient gate sends only drum hits & crisp transients into Delay',
                    }, 'Drums Only')))
              : h('div.dj-knob-dial-row', null, makeDjKnobEl(k, idx, root)),
            (state.slowMo && kAuto) ? (() => {
              const spdMul = getKnobAutoSpeed(k.id);
              const spdPct = knobSpeedMulToSlider(spdMul);
              const fmtMul = (m) => (m >= 1 ? m.toFixed(1).replace(/\.0$/, '') : m.toFixed(2).replace(/0$/, '')) + '×';
              return h('div.dj-knob-speed', {
                onpointerdown: (e) => e.stopPropagation(),
                ondblclick: (e) => e.stopPropagation(),
                title: `Per-knob Slow-Mo speed (${fmtMul(spdMul)} of master tempo) · Double-click to reset to 1×`,
              },
                h('span.dj-kspeed-lbl', null, 'Spd'),
                h('input.dj-kspeed-rng', {
                  type: 'range',
                  min: '0',
                  max: '100',
                  step: '1',
                  value: String(spdPct),
                  'data-kspeed': k.id,
                  'aria-label': `${knobLabel(k)} automation speed`,
                  oninput: (e) => {
                    const m = knobSpeedSliderToMul(e.target.value);
                    setKnobAutoSpeed(k.id, m, true);
                    const vNode = root.querySelector && root.querySelector('#spd_' + k.id);
                    if (vNode) vNode.textContent = fmtMul(m);
                  },
                  ondblclick: (e) => {
                    e.stopPropagation();
                    setKnobAutoSpeed(k.id, 1.0, false);
                  },
                }),
                h('span.dj-kspeed-val.mono', { id: 'spd_' + k.id }, fmtMul(spdMul)));
            })() : null,
            makeKnobOptsEl(k, maps),
            makeKnobWetEl(k),
            mapSummary ? h('span.dj-map-chip', { title: 'Custom macro mapping · click to edit, × to unmap', onclick: (e) => { e.stopPropagation(); openKnobEditor(k, e.currentTarget); } },
              h('span.dj-map-chip-txt', null, mapSummary),
              h('button.dj-map-chip-x', {
                type: 'button', title: 'Remove mapping', 'aria-label': `Unmap ${knobLabel(k)}`,
                onclick: (e) => { e.stopPropagation(); delete state.macroMap[k.id]; saveMacroMap(); render(); if (HX.renderDevices) HX.renderDevices(); },
              }, '×')) : null,
            kPresetOpts.length ? h('select.dj-knob-preset', {
              'data-kpreset': k.id,
              'aria-label': `${knobLabel(k)} preset`,
              title: `Select character or open-source LV2 processor for ${knobLabel(k)}`,
              onpointerdown: (e) => e.stopPropagation(),
              onclick: (e) => e.stopPropagation(),
              ondblclick: (e) => e.stopPropagation(),
              onchange: (e) => { e.stopPropagation(); applyKnobPreset(k.id, e.target.value); },
            }, kPresetOpts.map((o) => {
              const lbl = (k.isCustom && o.id === 'custom_idle' && mapSummary) ? `Mapped: ${mapSummary}` : o.label;
              return opt(o.id, lbl, curKPreset);
            })) : null);
        }))),

      /* Row 2 (Middle): Live Release FX Pads + Turnaround Fill Triggers */
      h('div.dj-panel.dj-pads-panel', null,
        h('h3', { 'data-info': 'Live Release FX Pads: press and hold (or hold keys 1–8) to drive momentary beat rolls, vinyl brake, backspin, dub echo-out, and riser sweeps. Releasing immediately snaps back to your knob values.' },
          h('span', null, 'Release FX Pads (Hold to Engage)'),
          h('span.dj-fill-btns', { style: { display: 'inline-flex', gap: '6px', alignItems: 'center' } },
            h('button#djFillMaster.dj-keeplows', { type: 'button', 'data-info': 'Auto-add HypnoMix Turnaround on Master (before Limiter) if needed and trigger a turnaround fill on the next beat' }, 'Fill: Master'),
            h('button#djFillDrums.dj-keeplows', { type: 'button', 'data-info': 'Auto-add HypnoMix Turnaround on Drums Group or active Drum tracks (before Limiter) and trigger a turnaround fill on the next beat' }, 'Fill: Drums'))),
        h('div.dj-pads', null, PADS.map(p =>
          h('button', { class: cls('dj-pad', state.activePads[p.id] && 'held', state.learningParam === 'pad:' + p.id && 'learning'), 'data-pad': p.id, 'data-learn': 'pad:' + p.id, type: 'button' },
            p.label, ccBadge('pad:' + p.id), h('small', null, `Key ${p.key}`))))),

      /* Row 3 (Bottom): Unified 1-Row Faders Console (3-Band Isolator, Sub & Master Faders) */
      h('div.dj-panel.dj-faders-panel', null,
        h('h3', { 'data-info': isoLive ? '3-Band Isolator EQ & Kills, Sub Hz, Warmth, Dry/Wet, Trance, and Keep Lows run in one unified fader console' : 'Warmth, Dry/Wet, Trance and Keep Lows drive the live engine; Isolator & Sub Hz shape the offline render' },
          h('span', null, 'Faders — 3-Band Isolator, Sub & Master'),
          h('span.dj-head-right', { style: { display: 'inline-flex', alignItems: 'center', gap: '8px' } },
            !isoLive ? h('span.dj-hint', null, 'isolator offline only') : null,
            h('button#djKeepLows', { type: 'button', class: cls('dj-keeplows', state.keep_lows && 'on'), 'aria-pressed': String(!!state.keep_lows), 'data-info': 'Keep Lows: the engine plug-in keeps everything under 120 Hz dry (fixed crossover). Sub Hz shapes the offline render' }, 'Keep Lows'))),
        h('div.dj-faders-row', null,
          ...ISO_FADERS.map((f, idx) =>
            h('div', {
              class: cls('dj-fader-col', 'iso-col', idx === ISO_FADERS.length - 1 && 'group-end', state.learningParam === f.id && 'learning'),
              'data-learn': f.id,
              title: `${f.label} · double-click card or fader to open device`,
              style: { '--prism-delay': (-idx * 1.8) + 's' },
              ondblclick: (e) => {
                if (state.midiLearn) return;
                if (e.target && e.target.closest && e.target.closest('button')) return;
                e.stopPropagation();
                openDeviceForControl(f.id);
              },
            },
              h('span.dj-fader-lbl', null, f.label),
              ccBadge(f.id),
              makeDjFaderEl(f, idx, root),
              h('span.dj-knob-val', { id: 'val_' + f.id }, f.fmt(state[f.id])),
              f.kill
                ? h('button', { class: cls('dj-kill', state['kill_' + f.kill] && 'killed'), 'data-kill': f.kill, type: 'button' }, 'KILL')
                : h('span.dj-fader-tag', null, 'X-OVER'))),
          ...MASTER_FADERS.map((f, idx) =>
            h('div', {
              class: cls('dj-fader-col', 'master-col', state.learningParam === f.id && 'learning'),
              'data-learn': f.id,
              title: `${f.label} · double-click card or fader to open device`,
              style: { '--prism-delay': (-(idx + 4) * 1.8) + 's' },
              ondblclick: (e) => {
                if (state.midiLearn) return;
                if (e.target && e.target.closest && e.target.closest('button')) return;
                e.stopPropagation();
                openDeviceForControl(f.id);
              },
            },
              h('span.dj-fader-lbl', null, f.label),
              ccBadge(f.id),
              makeDjFaderEl(f, idx + 4, root),
              h('span.dj-knob-val', { id: 'val_' + f.id }, f.fmt(state[f.id])),
              h('span.dj-fader-tag', null, 'MASTER'))))));

    root.querySelectorAll('[data-peek]').forEach(btn => {
      btn.onclick = () => setPeek(btn.dataset.peek);
    });
    const dropBtn = root.querySelector('#djDrop');
    if (dropBtn) dropBtn.onclick = () => armDrop();
    const pumpShiftBtn = root.querySelector('#djPumpShift');
    if (pumpShiftBtn) pumpShiftBtn.onclick = (e) => {
      e.stopPropagation();
      markUserInput('pump_shift_beat', false);
      state.pump_shift_beat = !state.pump_shift_beat;
      render();
      pushState();
    };
    const pumpDrumsDryBtn = root.querySelector('#djPumpDrumsDry');
    if (pumpDrumsDryBtn) pumpDrumsDryBtn.onclick = (e) => {
      e.stopPropagation();
      markUserInput('pump_drums_dry', false);
      state.pump_drums_dry = !state.pump_drums_dry;
      render();
      pushState();
    };
    const pumpAutoBeatBtn = root.querySelector('#djPumpAutoBeat');
    if (pumpAutoBeatBtn) pumpAutoBeatBtn.onclick = (e) => {
      e.stopPropagation();
      markUserInput('pump_auto_beat', true);
      state.pump_auto_beat = !state.pump_auto_beat;
      render();
      pushState();
    };
    const customMacrosBtn = root.querySelector('#djToggleCustomMacros');
    if (customMacrosBtn) customMacrosBtn.onclick = (e) => {
      e.stopPropagation();
      state.showCustomMacros = !state.showCustomMacros;
      render();
    };
    root.querySelector('#djBus').onchange = e => { state.bus = e.target.value; render(); syncEngine(true).then(() => { render(); pushState(true); }); };
    const fillMasterBtn = root.querySelector('#djFillMaster');
    if (fillMasterBtn) fillMasterBtn.onclick = (e) => { e.stopPropagation(); triggerTurnaroundOnScope('master'); };
    const fillDrumsBtn = root.querySelector('#djFillDrums');
    if (fillDrumsBtn) fillDrumsBtn.onclick = (e) => { e.stopPropagation(); triggerTurnaroundOnScope('drums'); };
    root.querySelector('#djKeepLows').onclick = e => { e.stopPropagation(); markUserInput('keep_lows', false); state.keep_lows = !state.keep_lows; render(); pushState(); };
    root.querySelector('#djPreset').onchange = e => {
      applyDjPreset(e.target.value);
    };
    const slowMoBtn = root.querySelector('#djSlowMo');
    if (slowMoBtn) slowMoBtn.onclick = (e) => { e.stopPropagation(); setSlowMo(!state.slowMo); };
    const slowMoPresetSel = root.querySelector('#djSlowMoPreset');
    if (slowMoPresetSel) slowMoPresetSel.onchange = (e) => { e.stopPropagation(); applySlowMoPreset(e.target.value); };
    const slowMoSpeedIn = root.querySelector('#djSlowMoSpeed');
    if (slowMoSpeedIn) {
      slowMoSpeedIn.oninput = (e) => {
        e.stopPropagation();
        const bars = setSlowMoSpeed(e.target.value, true);
        const lbl = root.querySelector('#val_slowmo_speed');
        if (lbl) lbl.textContent = Math.round(bars || 16) + 'b';
      };
      slowMoSpeedIn.ondblclick = (e) => {
        e.preventDefault();
        e.stopPropagation();
        const bars = setSlowMoSpeed(28, true);
        slowMoSpeedIn.value = '28';
        const lbl = root.querySelector('#val_slowmo_speed');
        if (lbl) lbl.textContent = Math.round(bars || 16) + 'b';
      };
    }
    const slowMoRateSel = root.querySelector('#djSlowMoRate');
    if (slowMoRateSel) slowMoRateSel.onchange = (e) => { e.stopPropagation(); setSlowMoRate(e.target.value); };
    const effectLoadIn = root.querySelector('#djEffectLoad');
    if (effectLoadIn) {
      effectLoadIn.oninput = (e) => {
        e.stopPropagation();
        const p = Math.max(0, Math.min(100, Number.isFinite(+e.target.value) ? Math.round(+e.target.value) : 75));
        state.effectLoad = p;
        const maxFx = maxActiveEffectsForLoad(p);
        const lbl = root.querySelector('#val_effect_load');
        if (lbl) lbl.textContent = maxFx >= 13 ? 'Max' : (maxFx + ' FX');
        syncLoadShedDom(root);
        link.sent = {};
        pushState();
      };
      effectLoadIn.ondblclick = (e) => {
        e.preventDefault();
        e.stopPropagation();
        state.effectLoad = 75;
        effectLoadIn.value = '75';
        const maxFx = maxActiveEffectsForLoad(75);
        const lbl = root.querySelector('#val_effect_load');
        if (lbl) lbl.textContent = maxFx >= 13 ? 'Max' : (maxFx + ' FX');
        syncLoadShedDom(root);
        link.sent = {};
        pushState();
      };
    }
    root.querySelectorAll('[data-konoff]').forEach((btn) => {
      btn.onclick = (e) => { e.stopPropagation(); toggleKnobEnabled(btn.dataset.konoff); };
    });
    root.querySelectorAll('[data-kauto]').forEach((btn) => {
      btn.onclick = (e) => { e.stopPropagation(); toggleKnobAuto(btn.dataset.kauto); };
    });
    root.querySelector('#djTheme').onchange = e => {
      state.theme = e.target.value;
      root.dataset.djTheme = state.theme;
      if (HX.prefs) HX.prefs.set('djTheme', state.theme);
    };
    root.querySelector('#djChain').onclick = () => {
      if (HX.toggleBottom) HX.toggleBottom();
      render();
      const raf = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
      raf(() => {
        applyClampedPeekHeight();
        syncDjScale();
      });
    };
    const mapBtn = root.querySelector('#djMapMode');
    if (mapBtn) mapBtn.onclick = () => setMapMode(!state.mapMode);
    const addFxBtn = root.querySelector('#djAddFx');
    if (addFxBtn) addFxBtn.onclick = (e) => {
      e.stopPropagation();
      const tr = busTrack(state.bus) || (sess() && sess().master);
      if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
      if (HX.S && HX.S.ui) HX.S.ui.bottom = 'devices';
      if (tr && HX.select) HX.select(tr.id);
      if (HX.emit) HX.emit('bottom');
      if (HX.openDevicePicker) HX.openDevicePicker(tr, addFxBtn);
    };
    root.querySelector('#djMidi').onclick = toggleMidiLearn;
    const clearBtn = root.querySelector('#djClearMidi');
    if (clearBtn) clearBtn.onclick = () => { state.midiMap = {}; state.learningParam = null; saveMidiMap(); render(); };
    root.querySelector('#djReset').onclick = () => resetDj();
    const djBarEl = root.querySelector('.dj-bar');
    if (djBarEl && HX.bindToolbarOverflow) HX.bindToolbarOverflow(djBarEl, { keepFirst: 1, label: 'More' });
    syncDjBarResponsive(djBarEl, lastDjBarW > 40);
    if (barResizeObs) {
      try { barResizeObs.disconnect(); } catch (_) {}
      barResizeObs = null;
    }
    if (djBarEl && typeof ResizeObserver === 'function') {
      let djBarRaf = 0;
      barResizeObs = new ResizeObserver(() => {
        if (djBarRaf) return;
        djBarRaf = (typeof requestAnimationFrame === 'function' ? requestAnimationFrame : setTimeout)(() => {
          djBarRaf = 0;
          if (djBarEl.isConnected) syncDjBarResponsive(djBarEl);
        }, 0);
      });
      barResizeObs.observe(djBarEl);
    }
    if (state.peek === 'player') { renderPlayerHead(); renderPlayerBody(); updatePlayerFrame(); }
    const rafFn = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => setTimeout(fn, 0);
    rafFn(syncMacroGridFill);

    root.querySelectorAll('[data-learn]').forEach(el => {
      el.onclick = e => {
        if (!state.midiLearn) return;
        e.stopPropagation();
        state.learningParam = el.dataset.learn;
        render();
      };
    });

    root.querySelectorAll('[data-kill]').forEach(btn => {
      btn.onclick = e => {
        e.stopPropagation();
        markUserInput('kill_' + btn.dataset.kill, false);
        const k = 'kill_' + btn.dataset.kill;
        state[k] = !state[k];
        render(); pushState();
      };
    });

    root.querySelectorAll('[data-dmode]').forEach(btn => {
      btn.onclick = e => { e.stopPropagation(); markUserInput('delay_mode', false); state.delay_mode = btn.dataset.dmode; render(); pushState(); };
    });
    root.querySelectorAll('[data-ddiv]').forEach(btn => {
      btn.onclick = e => { e.stopPropagation(); markUserInput('delay_div', false); state.delay_div = btn.dataset.ddiv; render(); pushState(); };
    });
    root.querySelectorAll('[data-dsrc]').forEach(btn => {
      btn.onclick = e => {
        e.stopPropagation();
        markUserInput('delayDrumsOnly', false);
        state.delayDrumsOnly = btn.dataset.dsrc === 'drums';
        delete link.sent[8];
        render();
        pushState();
      };
    });
    root.querySelectorAll('[data-dbars]').forEach(btn => {
      btn.onclick = e => {
        e.stopPropagation();
        markUserInput('drift_bars', false);
        const bv = parseFloat(btn.dataset.dbars);
        if (Number.isFinite(bv) && bv > 0) state.drift_bars = bv;
        syncKnobPresetsToState();
        render();
        pushState();
      };
    });

    /* Release FX pads: strictly momentary (hold to engage, immediate snap-back on release) */
    root.querySelectorAll('[data-pad]').forEach(btn => {
      const id = btn.dataset.pad;
      btn.onpointerdown = e => {
        if (state.midiLearn || e.button !== 0) return;
        e.preventDefault();
        try { if (btn.setPointerCapture && e.pointerId != null) btn.setPointerCapture(e.pointerId); } catch (_) {}
        engagePad(id);
      };
      btn.onpointerup = () => { if (!state.midiLearn) releasePad(id); };
      btn.onpointercancel = () => { if (!state.midiLearn) releasePad(id); };
      btn.onlostpointercapture = () => { if (!state.midiLearn) releasePad(id); };
    });

    if (HX.djHardware && typeof HX.djHardware.mount === 'function') {
      HX.djHardware.mount(root, { djState: state });
    }
  }

  let djScaleObs = null;
  let barResizeObs = null;
  function syncMacroGridFill() {
    const grid = document.getElementById('djKnobsGrid');
    if (!grid || !grid.isConnected || !grid.clientWidth || typeof getComputedStyle !== 'function') return;
    if (grid.classList && grid.classList.contains('dj-knobs-row')) {
      const allCards = Array.from(grid.querySelectorAll('.dj-knob'));
      const visCount = allCards.filter((el) => !el.hidden).length;
      const cnt = document.getElementById('djMacrosCount');
      if (cnt) cnt.textContent = `Performance Knobs (${visCount})`;
      return;
    }
    const tpl = getComputedStyle(grid).gridTemplateColumns || '';
    const cols = tpl.trim().split(/\s+/).filter(Boolean).length;
    if (cols < 2) return;
    const allCards = Array.from(grid.querySelectorAll('.dj-knob'));
    const nonExtraCards = allCards.filter((el) => el.dataset.extraFill !== '1');
    const extras = allCards.filter((el) => el.dataset.extraFill === '1');
    const isLocked = (el) => {
      const id = el.dataset.learn;
      return !!((state.macroMap && state.macroMap[id] && state.macroMap[id].length) || (state.customLabels && state.customLabels[id]));
    };
    const lockedCount = extras.filter(isLocked).length;
    const baseCells = nonExtraCards.reduce((sum, el) => sum + (el.hidden ? 0 : (el.classList.contains('wide') ? Math.min(2, cols) : 1)), 0);
    const rem = (baseCells + lockedCount) % cols;
    const needUnlocked = rem === 0 ? 0 : (cols - rem);
    let unlockedShown = 0;
    let shownExtras = 0;
    extras.forEach((el) => {
      const locked = isLocked(el);
      let show = locked;
      if (!locked && unlockedShown < needUnlocked) {
        show = true;
        unlockedShown++;
      }
      el.hidden = !show;
      if (show) shownExtras++;
    });
    const cnt = document.getElementById('djMacrosCount');
    if (cnt) cnt.textContent = `Performance Macros (${nonExtraCards.length + shownExtras})`;
  }
  HX.djSyncMacroGridFill = syncMacroGridFill;

  function syncDjScale() {
    const root = document.getElementById('viewDj');
    if (!root || !root.clientHeight) return;
    const sc = Math.max(0.76, Math.min(1.18, root.clientHeight / 580));
    if (root.style && root.style.setProperty) root.style.setProperty('--dj-scale', sc.toFixed(3));
    syncMacroGridFill();
  }
  HX.renderDj = render;
  HX.djPushState = pushState;
  HX.djSyncDial = (kid, val) => {
    if (_dialSyncFns && typeof _dialSyncFns[kid] === 'function') {
      try { _dialSyncFns[kid](val); } catch (_) {}
    }
  };

  /* Global momentary pad release, responsive DJ bar check, & keyboard hotkeys 1..8 */
  if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('pointerup', () => { _activeGestureControl = null; releaseAllPads(); });
    window.addEventListener('pointercancel', () => { _activeGestureControl = null; releaseAllPads(); });
    window.addEventListener('blur', () => { _activeGestureControl = null; releaseAllPads(); });
    window.addEventListener('resize', () => {
      if (inDj()) {
        applyClampedPeekHeight();
        syncDjBarResponsive();
      }
    });
    /* Pad hotkeys 1..8 follow the physical number-row key (e.code), so they also work on layouts where the digits
       sit behind Shift (AZERTY), and each key remembers the pad it engaged: pressing or letting go of Shift while
       a pad key is down changes e.key ('1' becomes '!'), which used to leave the pad stuck on. */
    const padKeysDown = new Map();
    const padKeyId = (e) => (e && (e.code || e.key)) || '';
    const padForKeyEvent = (e) => {
      if (!e || e.shiftKey) return null;
      const byKey = PAD_BY_KEY.get(e.key);
      if (byKey) return byKey;
      const m = /^Digit([1-8])$/.exec(e.code || '');
      return m ? (PAD_BY_KEY.get(m[1]) || null) : null;
    };
    window.addEventListener('keydown', (e) => {
      if (!inDjView() || state.midiLearn || e.repeat || e.metaKey || e.ctrlKey || e.altKey) return;
      if (HX.modalOpen && HX.modalOpen()) return;      /* a dialog over the deck keeps its own keys */
      const tgt = e.target;
      if (tgt && (tgt.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/i.test(tgt.tagName || ''))) return;
      const pad = padForKeyEvent(e);
      if (!pad) return;
      e.preventDefault();
      padKeysDown.set(padKeyId(e), pad.id);
      engagePad(pad.id);
    });
    window.addEventListener('keyup', (e) => {
      const kid = padKeyId(e);
      let padId = padKeysDown.get(kid);
      padKeysDown.delete(kid);
      if (!padId) { const pad = PAD_BY_KEY.get(e.key); padId = pad && pad.id; }
      if (padId && state.activePads && state.activePads[padId]) {
        e.preventDefault();
        releasePad(padId);
      }
    });
    window.addEventListener('blur', () => padKeysDown.clear());
  }

  document.addEventListener('DOMContentLoaded', () => {
    ensureDjInlineStyle();
    render();
    const root = document.getElementById('viewDj');
    if (root && typeof ResizeObserver === 'function' && !djScaleObs) {
      let djScRaf = 0;
      djScaleObs = new ResizeObserver(() => {
        if (djScRaf) return;
        if (typeof requestAnimationFrame === 'function') {
          djScRaf = requestAnimationFrame(() => { djScRaf = 0; syncDjScale(); });
        } else {
          syncDjScale();
        }
      });
      djScaleObs.observe(root);
      syncDjScale();
    }
  });
  /* "on enable": opening DJ Mode links the bus (adding the plug-in when it is missing); a new session or engine re-links */
  if (HX.onFrame) HX.onFrame(() => { if (inDj() && state.peek === 'player') updatePlayerFrame(); });
  if (HX.on) {
    /* entering DJ Mode, in its view or as the Session view's DJ Mode tab (clips.js): link the Entrancer and draw */
    const activateDj = (docked) => {
      if (!docked) {
        ensurePeekResizer();
        focusMasterInArrangePeek();
      }
      if (state.peek === 'player') { renderPlayerHead(); renderPlayerBody(); updatePlayerFrame(); }
      const t = busTrack(state.bus);
      if (state.connected && t && t.id === link.trackId) {
        render();
        pushState(true);
        return;
      }
      syncEngine(true).then(() => { render(); pushState(true); });
    };
    HX.djActivate = () => { if (inDj()) activateDj(!inDjView()); };
    HX.djDeactivate = () => { if (!inDj()) releaseAllPads(); };
    HX.on('view', (v) => {
      syncSessionCueStripVisibility();
      if (v !== 'dj') { releaseAllPads(); return; }
      activateDj(false);
    });
    HX.on('browser', () => { if (inDj() && state.peek === 'player' && state.playerTab === 'files') renderPlayerBody(); });
    HX.on('snapshots', () => { if (inDj() && state.peek === 'player' && state.playerTab === 'songs') renderPlayerBody(); });
    HX.on('locators', () => { if (inDj() && state.peek === 'player') { renderPlayerBody(); updatePlayerFrame(); } });
    /* Bidirectional link: turning a mapped or Entrancer knob in Device View updates DJ Mode live */
    HX.on('param', (op) => {
      if (_syncingDjToDevice || !op || op.param !== 'devParam' || !Array.isArray(op.key)) return;
      /* Protect active/recent DJ knob & slider gestures (>= 850ms grace window), momentary pads, and preset crossfades from pollEngine echoes */
      const now = Date.now();
      if (
        _activeGestureControl != null
        || HX.dragging
        || state.slowMo
        || (now - _lastSlowMoTickAt < 850)
        || (now - _lastUserInputAt < 850)
        || anyPadActive()
        || (now - _lastPadActiveAt < 850)
        || _xfadeOverride != null
      ) return;
      const [di, pi] = op.key;
      const tr = HX.track ? HX.track(op.trackId) : null;
      const dev = tr && tr.devices && tr.devices[di];
      const p = dev && dev.params && dev.params[pi];
      if (!p) return;
      let changed = false;
      /* Check custom macro maps */
      for (const spec of ALL_PARAMS) {
        const list = state.macroMap && state.macroMap[spec.id];
        if (!list || !list.length) continue;
        const m = list.find((x) => x.trackId === op.trackId && x.devIdx === di && x.paramIdx === pi);
        if (!m) continue;
        const pNorm = (p.log && p.min > 0 && p.max > p.min)
          ? Math.log(Math.max(p.min, p.v) / p.min) / Math.log(p.max / p.min)
          : (p.v - p.min) / ((p.max - p.min) || 1);
        const lo = (Number.isFinite(m.minPct) ? m.minPct : 0) / 100;
        const hi = (Number.isFinite(m.maxPct) ? m.maxPct : 100) / 100;
        const kNorm = Math.abs(hi - lo) > 1e-6 ? Math.max(0, Math.min(1, (pNorm - lo) / (hi - lo))) : pNorm;
        const nextV = +(spec.min + kNorm * (spec.max - spec.min)).toFixed(spec.step >= 1 ? 0 : 2);
        if (Math.abs(state[spec.id] - nextV) > 1e-4) { state[spec.id] = nextV; changed = true; }
      }
      /* Check Entrancer direct params (never overwrite companion-routed knobs with Entrancer's muted 0 port!) */
      if (/entrancer/i.test((dev && dev.name) || '')) {
        const realIx = p.realIndex != null ? p.realIndex : pi;
        const entry = ENGINE_MAP.find((x) => x[1] === realIx);
        if (entry) {
          const key = entry[0];
          const compRouted = (key === 'reverb_mix' || key === 'distortion' || key === 'saturation') && !!activeCompanionForKnob(key);
          if (!compRouted && !(link.sent[realIx] !== undefined && Math.abs(link.sent[realIx] - (+p.v)) < 0.0025)) {
            const rawFrom = entry[3] ? entry[3](p.v) : +p.v;
            const nextV = unscaleWetFromEngine(key, rawFrom);
            link.sent[realIx] = +p.v;
            if (typeof nextV === 'number' ? Math.abs((+state[key] || 0) - nextV) > 1e-4 : state[key] !== nextV) {
              state[key] = nextV;
              if (key === 'filter_mix' && state.knobWet) state.knobWet.filter_pos = nextV;
              changed = true;
            }
          }
        }
      }
      if (changed && inDj()) render();
    });
    HX.on('scale', () => {
      if (!inDj()) return;
      applyClampedPeekHeight();
      if (state.peek === 'arrange') focusMasterInArrangePeek();
    });
    /* a session load never adds HypnoMix Entrancer (owner's choice): it goes on the bus when DJ Mode is used
       (DJ: ON); outside the DJ view nothing is linked, inside it only an Entrancer already on the bus is */
    let songKey = null;
    HX.on('session', () => {
      syncSessionCueStripVisibility();
      const now = HX.S && HX.S.session, key = now ? String(now.id || now.path || now.name || '') : '';
      if (key && songKey && key !== songKey) {   /* another song: ON or OFF is what that song has, not what the last one had */
        state.djEnabled = false;
        if (state.connected) unlink('');
      }
      if (key) songKey = key;
      const t = busTrack(state.bus);
      if (state.connected && t && t.id === link.trackId) return;
      if (!inDj()) {
        if (state.connected) unlink('');
        return;
      }
      syncEngine(true).then(() => { render(); pushState(true); });
    });
    /* groups.js marks group buses a moment after a load ('session-light'): try the link again then */
    HX.on('session-light', () => {
      syncSessionCueStripVisibility();
      /* only after a "no such bus" miss: any other failure keeps the 4 s retry limit ('session-light' comes often) */
      if (!inDj() || state.connected || link.busy || state.bus === 'master' || !link.noBus || !busTrack(state.bus)) return;
      syncEngine(true).then(() => { render(); pushState(true); });
    });
    HX.on('transport', () => {
      if (link._pendingMountOnStop && !(HX.T && HX.T.playing) && state.connected) {
        link._pendingMountOnStop = false;
        syncEngine(false);
      }
    });
    /* the engine stopped or went away: the badge and the server's owner go back to the app at once */
    HX.on('live', () => {
      if (mcpOn() || !state.connected) return;
      unlink('Start the Studio engine to hear DJ Mode');
      render(); pushState(true);
    });
  }
})();
