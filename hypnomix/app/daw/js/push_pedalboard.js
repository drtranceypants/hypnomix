/* HypnoMix Studio · Guitar Pedalboard-Style 960x160 Push 3 LCD Renderer (window.HX.pushPedalboard)
 *
 * Renders pixel-crisp 960x160 stompbox & context-aware Push 3 LCD screens on HTML5 Canvas:
 *   - 9 Anodized Stompbox Colorways (crimson Drive/Saturator, cobalt EQ, amber/charcoal Comp,
 *     teal Delay/Mod, emerald Reverb, brass Entrancer, slate Modular, amethyst Synth, indigo MIDI FX)
 *   - Glowing bypass footswitch LED + chrome bezel + corner hex screws + brushed aluminum sheen
 *   - 8 Rotary Stompbox Knobs aligned 1:1 with the 8 Push 3 encoders (120px column centers)
 *   - Instant capacitive-touch column halo + expanded value readout banner
 *   - Live Mini Visualizers: EQ frequency curve, Compressor GR meter, P31 phosphor CRT scope
 *   - Dedicated LCD views for all 7 Push 3 modes:
 *       pedalboard | dj | looper | modular | mpe | mixer | session
 *   - Built-in BGR565 pixel packer for streaming the exact 960x160 Canvas frame to Push 3 USB!
 */
(function () {
  'use strict';

  const HX = (window.HX = window.HX || {});
  const W = 960;
  const H = 160;
  const COL_W = 120;

  const P31_BG = '#050d08';
  const P31_GRID = '#1a5c32';
  const P31_CORE = '#4dff88';
  const P31_HOT = '#a8ffc4';

  const STOMPBOX_THEMES = {
    sat: {
      key: 'sat',
      label: 'DRIVE / SATURATOR',
      top: '#7e1a24',
      mid: '#5a121a',
      bottom: '#32090e',
      accent: '#ff5c5c',
      led: '#ff444c',
      knobRing: '#ff7660',
      knobCap: '#221416',
      visualizer: 'crt',
    },
    eq: {
      key: 'eq',
      label: 'EQUALIZER / FILTER',
      top: '#163a72',
      mid: '#0f2852',
      bottom: '#081632',
      accent: '#58b6ff',
      led: '#4ac6ff',
      knobRing: '#60c0ff',
      knobCap: '#121b28',
      visualizer: 'eq',
    },
    dynamics: {
      key: 'dynamics',
      label: 'COMPRESSOR / DYNAMICS',
      top: '#322b24',
      mid: '#231e19',
      bottom: '#151210',
      accent: '#f4a82e',
      led: '#ffb030',
      knobRing: '#f8b038',
      knobCap: '#1e1a16',
      visualizer: 'gr',
    },
    mod: {
      key: 'mod',
      label: 'DELAY / MODULATION',
      top: '#105258',
      mid: '#0b3a3e',
      bottom: '#062226',
      accent: '#40e8e0',
      led: '#38f0e4',
      knobRing: '#48e4dc',
      knobCap: '#112224',
      visualizer: 'crt',
    },
    reverb: {
      key: 'reverb',
      label: 'REVERB / SPACE',
      top: '#12563a',
      mid: '#0c3d29',
      bottom: '#062317',
      accent: '#48ec98',
      led: '#44f494',
      knobRing: '#54ec9c',
      knobCap: '#10221a',
      visualizer: 'crt',
    },
    entrancer: {
      key: 'entrancer',
      label: 'THE ENTRANCER',
      top: '#624816',
      mid: '#44320f',
      bottom: '#261b08',
      accent: '#fcce58',
      led: '#ffd452',
      knobRing: '#fccc56',
      knobCap: '#211a0e',
      visualizer: 'crt',
    },
    modular: {
      key: 'modular',
      label: 'MODULAR RACK',
      top: '#2c3440',
      mid: '#1f252f',
      bottom: '#13171e',
      accent: '#4dff88',
      led: '#4dff88',
      knobRing: '#6af69e',
      knobCap: '#181c22',
      visualizer: 'crt',
    },
    inst: {
      key: 'inst',
      label: 'INSTRUMENT / SYNTH',
      top: '#402266',
      mid: '#2c1748',
      bottom: '#190d2a',
      accent: '#bc84ff',
      led: '#b880ff',
      knobRing: '#c08aff',
      knobCap: '#1c1428',
      visualizer: 'crt',
    },
    midifx: {
      key: 'midifx',
      label: 'MIDI FX',
      top: '#282e62',
      mid: '#1c2046',
      bottom: '#10132b',
      accent: '#8498ff',
      led: '#8094ff',
      knobRing: '#8ea0ff',
      knobCap: '#15182c',
      visualizer: 'crt',
    },
  };

  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return n < lo ? lo : n > hi ? hi : n;
  }

  function classifyCategory(device) {
    if (!device) return 'eq';
    const k = String(device.kind || device.category || '').toLowerCase().trim();
    const n = String(device.name || '').toLowerCase();
    if (STOMPBOX_THEMES[k]) return k;
    if (k === 'dj' || k === 'entrancer') return 'entrancer';
    if (k === 'modular' || k === 'eurorack') return 'modular';
    if (k === 'sat' || k === 'saturator' || k === 'drive' || k === 'distortion') return 'sat';
    if (k === 'reverb' || k === 'space') return 'reverb';
    if (k === 'delay' || k === 'mod' || k === 'chorus' || k === 'flanger' || k === 'phaser') return 'mod';
    if (k === 'comp' || k === 'limiter' || k === 'deess' || k === 'dynamics' || k === 'gate') return 'dynamics';
    if (k === 'eq' || k === 'filter') return 'eq';
    if (k === 'midifx' || k === 'midi_fx') return 'midifx';
    if (k === 'inst' || k === 'instrument' || k === 'synth' || k === 'sampler' || k === 'drum_rack' || device.isInstrument) return 'inst';
    if (n.includes('entrancer')) return 'entrancer';
    if (/\b(seq-?16|vco|vcf|adsr|lfo|crt-?31|modular)\b/.test(n)) return 'modular';
    if (/\b(reverb\w*|hall|plate|shimmer|spring|room|chamber|ambient)\b/.test(n)) return 'reverb';
    if (/\b(delay|echo|chorus|flang\w*|phas\w*|trem\w*|vibr\w*|rotary|turnaround)\b/.test(n)) return 'mod';
    if (/\b(sat\w*|drive|dist\w*|fuzz|overdrive|amp|tape|tube|warm\w*|clipper|crunch)\b/.test(n)) return 'sat';
    if (/\b(comp\w*|limit\w*|gate|expand\w*|de-?ess\w*|dyn\w*|maxim\w*|transient)\b/.test(n)) return 'dynamics';
    if (/\b(eq|equaliz\w*|filter|hpf|lpf|shelf|tilt)\b/.test(n)) return 'eq';
    if (/\b(arp\w*|chord|scale|midi[\s_-]*fx)\b/.test(n)) return 'midifx';
    return 'eq';
  }

  function formatParamValue(p) {
    if (!p) return '—';
    const val = p.v !== undefined ? p.v : p.value;
    const unit = String(p.unit || '').trim();
    if (typeof val === 'boolean') return val ? 'ON' : 'OFF';
    if (typeof val === 'number' && Number.isFinite(val)) {
      let s;
      if (Math.abs(val) >= 100) s = Math.round(val).toString();
      else if (Math.abs(val) >= 10) s = val.toFixed(1);
      else s = val.toFixed(2).replace(/\.?0+$/, '');
      if (s === '-0') s = '0';
      return unit ? s + unit : s;
    }
    return String(val != null ? val : '—').slice(0, 10);
  }

  function paramNorm(p) {
    if (!p) return 0;
    const val = Number(p.v !== undefined ? p.v : p.value);
    const lo = Number(p.min != null ? p.min : 0);
    const hi = Number(p.max != null ? p.max : 1);
    if (!Number.isFinite(val) || !Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) return 0.5;
    return clamp((val - lo) / (hi - lo), 0, 1);
  }

  function roundRect(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w * 0.5, h * 0.5);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  function drawAnodizedChassis(ctx, theme, bypassed) {
    const g = ctx.createLinearGradient(0, 0, 0, H);
    if (bypassed) {
      g.addColorStop(0, '#23272e');
      g.addColorStop(0.5, '#191c22');
      g.addColorStop(1, '#101216');
    } else {
      g.addColorStop(0, theme.top);
      g.addColorStop(0.55, theme.mid);
      g.addColorStop(1, theme.bottom);
    }
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);

    // Subtle brushed-aluminum horizontal micro-sheen
    ctx.save();
    ctx.globalAlpha = bypassed ? 0.04 : 0.075;
    ctx.fillStyle = '#ffffff';
    for (let y = 2; y < H; y += 3) {
      if ((y * 7) % 5 < 2) ctx.fillRect(0, y, W, 1);
    }
    // Top specular stage-light highlight
    const spot = ctx.createRadialGradient(W * 0.5, 0, 30, W * 0.5, 16, W * 0.62);
    spot.addColorStop(0, 'rgba(255,255,255,0.16)');
    spot.addColorStop(0.6, 'rgba(255,255,255,0.03)');
    spot.addColorStop(1, 'rgba(0,0,0,0.34)');
    ctx.globalAlpha = 1;
    ctx.fillStyle = spot;
    ctx.fillRect(0, 0, W, H);
    ctx.restore();

    // Machined stompbox outer & inner accent border
    ctx.strokeStyle = bypassed ? 'rgba(130,138,150,0.45)' : 'rgba(255,255,255,0.22)';
    ctx.lineWidth = 1;
    ctx.strokeRect(1.5, 1.5, W - 3, H - 3);
    ctx.strokeStyle = bypassed ? 'rgba(92,98,108,0.5)' : theme.accent;
    ctx.globalAlpha = bypassed ? 0.45 : 0.72;
    ctx.strokeRect(3.5, 3.5, W - 7, H - 7);
    ctx.globalAlpha = 1;

    // 4 Corner stompbox screws
    const screws = [[11, 11], [W - 11, 11], [11, H - 11], [W - 11, H - 11]];
    for (let i = 0; i < screws.length; i++) {
      const sx = screws[i][0];
      const sy = screws[i][1];
      ctx.beginPath();
      ctx.arc(sx, sy, 4, 0, Math.PI * 2);
      ctx.fillStyle = '#242830';
      ctx.fill();
      ctx.strokeStyle = 'rgba(210,218,230,0.45)';
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(sx - 2.3, sy - 2.3);
      ctx.lineTo(sx + 2.3, sy + 2.3);
      ctx.strokeStyle = '#0d0f13';
      ctx.stroke();
    }
  }

  function drawFootswitchLed(ctx, x, y, color, active) {
    // Chrome footswitch collar
    ctx.beginPath();
    ctx.arc(x, y, 11, 0, Math.PI * 2);
    ctx.fillStyle = '#14171d';
    ctx.fill();
    ctx.strokeStyle = active ? 'rgba(230,236,245,0.75)' : 'rgba(120,126,136,0.45)';
    ctx.lineWidth = 1.6;
    ctx.stroke();

    if (active) {
      const bloom = ctx.createRadialGradient(x, y, 2, x, y, 20);
      bloom.addColorStop(0, color);
      bloom.addColorStop(0.45, color + '88');
      bloom.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = bloom;
      ctx.beginPath();
      ctx.arc(x, y, 20, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.beginPath();
    ctx.arc(x, y, 6.2, 0, Math.PI * 2);
    ctx.fillStyle = active ? color : '#2c3038';
    ctx.fill();
    if (active) {
      ctx.beginPath();
      ctx.arc(x - 2, y - 2.2, 2.1, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff';
      ctx.fill();
    }
  }

  function drawMiniEq(ctx, x, y, w, h, device, accent) {
    roundRect(ctx, x, y, w, h, 4);
    ctx.fillStyle = '#070d18';
    ctx.fill();
    ctx.strokeStyle = '#2a4a76';
    ctx.lineWidth = 1;
    ctx.stroke();

    const midY = y + h * 0.5;
    ctx.strokeStyle = 'rgba(72,126,196,0.32)';
    ctx.beginPath();
    ctx.moveTo(x + 3, midY);
    ctx.lineTo(x + w - 3, midY);
    ctx.stroke();
    for (let gx = 1; gx <= 3; gx++) {
      const px = x + (w * gx) / 4;
      ctx.beginPath();
      ctx.moveTo(px, y + 3);
      ctx.lineTo(px, y + h - 3);
      ctx.stroke();
    }

    const params = (device && device.params) || [];
    const low = params[0] && Number.isFinite(Number(params[0].v)) ? Number(params[0].v) : 0;
    const mid = params[1] && Number.isFinite(Number(params[1].v)) ? Number(params[1].v) : 0;
    const high = params[2] && Number.isFinite(Number(params[2].v)) ? Number(params[2].v) : 0;

    ctx.beginPath();
    const amp = (h - 8) * 0.48;
    for (let i = 0; i <= w - 6; i += 3) {
      const u = i / Math.max(1, w - 6);
      const db =
        low * (1 / (1 + Math.exp((u - 0.22) * 14))) +
        mid * Math.exp(-Math.pow(u - 0.52, 2) / 0.03) +
        high * (1 / (1 + Math.exp(-(u - 0.78) * 14)));
      const clamped = clamp(db, -15, 15);
      const py = midY - (clamped / 15) * amp;
      if (i === 0) ctx.moveTo(x + 3 + i, py);
      else ctx.lineTo(x + 3 + i, py);
    }
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = '#8cc4f4';
    ctx.font = 'bold 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('EQ RESPONSE', x + 6, y + 11);
  }

  function drawMiniGr(ctx, x, y, w, h, state, accent) {
    roundRect(ctx, x, y, w, h, 4);
    ctx.fillStyle = '#110e0b';
    ctx.fill();
    ctx.strokeStyle = '#5c4420';
    ctx.lineWidth = 1;
    ctx.stroke();

    const grDb = Math.abs(Number(state && state.gr_db != null ? state.gr_db : 3.2));
    const norm = clamp(grDb / 18, 0, 1);

    ctx.fillStyle = accent;
    ctx.font = 'bold 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('GAIN REDUCTION  -' + grDb.toFixed(1) + ' dB', x + 7, y + 12);

    const bx = x + 7;
    const by = y + 19;
    const bw = w - 14;
    const bh = h - 25;
    ctx.fillStyle = '#201b16';
    ctx.fillRect(bx, by, bw, bh);

    // Classic right-to-left amber GR LED segments
    const segs = 24;
    const activeSegs = Math.round(norm * segs);
    const segW = (bw - (segs - 1) * 2) / segs;
    for (let i = 0; i < segs; i++) {
      const sx = bx + bw - (i + 1) * segW - i * 2;
      const lit = i < activeSegs;
      ctx.fillStyle = lit ? (i > 16 ? '#ff5448' : accent) : '#2e261f';
      ctx.fillRect(sx, by + 2, Math.max(2, segW), bh - 4);
    }
  }

  function drawMiniCrtScope(ctx, x, y, w, h, state) {
    roundRect(ctx, x, y, w, h, 4);
    ctx.fillStyle = P31_BG;
    ctx.fill();
    ctx.strokeStyle = P31_GRID;
    ctx.lineWidth = 1;
    ctx.stroke();

    const midY = y + h * 0.5;
    ctx.strokeStyle = 'rgba(26,92,50,0.65)';
    ctx.beginPath();
    ctx.moveTo(x + 3, midY);
    ctx.lineTo(x + w - 3, midY);
    ctx.stroke();

    const samples = state && Array.isArray(state.scope) && state.scope.length >= 8 ? state.scope : null;
    const phase = Number((state && state.phase) || 0);
    const amp = (h - 8) * 0.42;

    ctx.save();
    ctx.beginPath();
    for (let i = 0; i <= w - 6; i += 2) {
      let s;
      if (samples) {
        const idx = Math.min(samples.length - 1, Math.floor((i / Math.max(1, w - 6)) * samples.length));
        s = clamp(samples[idx], -1, 1);
      } else {
        const u = (i / Math.max(1, w - 6)) * Math.PI * 5 + phase;
        s = 0.62 * Math.sin(u) + 0.28 * Math.sin(u * 2.03 + 0.5);
      }
      const py = midY - s * amp;
      if (i === 0) ctx.moveTo(x + 3 + i, py);
      else ctx.lineTo(x + 3 + i, py);
    }
    ctx.strokeStyle = P31_CORE;
    ctx.lineWidth = 1.9;
    ctx.shadowColor = P31_CORE;
    ctx.shadowBlur = 5;
    ctx.stroke();
    ctx.restore();

    ctx.fillStyle = P31_HOT;
    ctx.font = 'bold 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('P31 CRT', x + 6, y + 11);
  }

  function drawStompboxKnob(ctx, colIdx, param, accent, capColor, touched, bypassed) {
    const x0 = colIdx * COL_W;
    const cx = x0 + COL_W * 0.5;

    if (colIdx > 0) {
      ctx.strokeStyle = touched ? 'rgba(255,255,255,0.45)' : 'rgba(255,255,255,0.09)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x0 + 0.5, 58);
      ctx.lineTo(x0 + 0.5, H - 8);
      ctx.stroke();
    }

    if (touched) {
      roundRect(ctx, x0 + 4, 58, COL_W - 8, H - 64, 6);
      ctx.fillStyle = 'rgba(8, 12, 18, 0.72)';
      ctx.fill();
      ctx.strokeStyle = accent;
      ctx.lineWidth = 1.8;
      ctx.stroke();
    }

    if (!param) {
      ctx.fillStyle = 'rgba(180,188,200,0.32)';
      ctx.font = '600 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillText('—', cx, 108);
      ctx.textAlign = 'left';
      return;
    }

    const name = String(param.n || param.label || param.name || ('P' + (colIdx + 1))).toUpperCase().slice(0, 12);
    const valTxt = formatParamValue(param);
    const norm = paramNorm(param);

    // Parameter name above knob
    ctx.textAlign = 'center';
    ctx.fillStyle = touched ? '#ffffff' : 'rgba(235,240,248,0.88)';
    ctx.font = (touched ? '700 ' : '600 ') + '10px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText(name, cx, 71);

    // Rotary stompbox knob centered at (cx, 104)
    const cy = 104;
    const rArc = touched ? 23.5 : 21;
    const rCap = touched ? 16 : 14.5;
    const startRad = (135 * Math.PI) / 180;
    const endRad = (405 * Math.PI) / 180;
    const valRad = startRad + norm * ((270 * Math.PI) / 180);

    // Background arc
    ctx.beginPath();
    ctx.arc(cx, cy, rArc, startRad, endRad, false);
    ctx.strokeStyle = 'rgba(0,0,0,0.52)';
    ctx.lineWidth = 4.2;
    ctx.lineCap = 'round';
    ctx.stroke();

    // Active value arc
    if (norm > 0.004) {
      ctx.beginPath();
      ctx.arc(cx, cy, rArc, startRad, valRad, false);
      ctx.strokeStyle = bypassed ? '#7b828e' : accent;
      ctx.lineWidth = 4.2;
      ctx.lineCap = 'round';
      ctx.stroke();
    }

    // Stompbox fluted cap body
    const capGrad = ctx.createRadialGradient(cx - 4, cy - 4, 2, cx, cy, rCap);
    capGrad.addColorStop(0, '#4a505d');
    capGrad.addColorStop(0.55, capColor || '#20242c');
    capGrad.addColorStop(1, '#0c0e12');
    ctx.beginPath();
    ctx.arc(cx, cy, rCap, 0, Math.PI * 2);
    ctx.fillStyle = capGrad;
    ctx.fill();
    ctx.strokeStyle = touched ? '#ffffff' : 'rgba(220,228,240,0.45)';
    ctx.lineWidth = touched ? 1.6 : 1.1;
    ctx.stroke();

    // Pointer indicator line
    const px = cx + Math.cos(valRad) * (rCap - 2.5);
    const py = cy + Math.sin(valRad) * (rCap - 2.5);
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(valRad) * 3, cy + Math.sin(valRad) * 3);
    ctx.lineTo(px, py);
    ctx.strokeStyle = bypassed ? '#b4bac6' : '#ffffff';
    ctx.lineWidth = 2.2;
    ctx.lineCap = 'round';
    ctx.stroke();

    // Crisp numeric readout below knob
    ctx.fillStyle = touched ? accent : '#f2f5fa';
    ctx.font = '700 11px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(valTxt, cx, 146);
    ctx.textAlign = 'left';
  }

  function drawTouchOverlay(ctx, colIdx, param, accent) {
    const boxW = 228;
    const bx = clamp(colIdx * COL_W + 60 - boxW * 0.5, 10, W - boxW - 10);
    const by = 7;
    const bh = 48;

    ctx.save();
    roundRect(ctx, bx, by, boxW, bh, 6);
    ctx.fillStyle = 'rgba(7, 10, 15, 0.96)';
    ctx.fill();
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.stroke();

    const name = String(param.n || param.label || ('PARAM ' + (colIdx + 1))).toUpperCase().slice(0, 18);
    const valTxt = formatParamValue(param);
    const norm = paramNorm(param);

    ctx.fillStyle = accent;
    ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('ENC ' + (colIdx + 1) + '  •  ' + name, bx + 10, by + 15);

    ctx.fillStyle = '#ffffff';
    ctx.font = '700 18px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(valTxt, bx + 10, by + 35);

    // Value bar
    const barX = bx + 10;
    const barW = boxW - 20;
    ctx.fillStyle = '#1f2530';
    ctx.fillRect(barX, by + bh - 8, barW, 4);
    ctx.fillStyle = accent;
    ctx.fillRect(barX, by + bh - 8, Math.round(barW * norm), 4);
    ctx.restore();
  }

  /* ── Mode 1: Guitar Pedalboard Stompbox Card (+ Modular Rack variant) ── */
  function renderPedalboard(ctx, state, forceCategory) {
    const devices = Array.isArray(state.devices) ? state.devices : [];
    const selIdx = clamp(Number(state.selected_device_idx || 0), 0, Math.max(0, devices.length - 1));
    const device = state.device || devices[selIdx] || { name: 'ACE EQ', kind: 'eq', on: true, params: [] };
    const cat = forceCategory || classifyCategory(device);
    const theme = STOMPBOX_THEMES[cat] || STOMPBOX_THEMES.eq;
    const bypassed = device.on === false;

    drawAnodizedChassis(ctx, theme, bypassed);

    // Top LCD faceplate strip (y=7..54)
    roundRect(ctx, 18, 7, W - 36, 47, 5);
    ctx.fillStyle = 'rgba(8, 10, 14, 0.84)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,0.14)';
    ctx.lineWidth = 1;
    ctx.stroke();

    // Glowing Footswitch LED (hit area tracked for click-to-bypass!)
    drawFootswitchLed(ctx, 42, 30.5, theme.led, !bypassed);

    // Stompbox Nameplate
    const devName = String(device.name || 'HYPNOMIX FX').toUpperCase().slice(0, 26);
    const trackName = String(state.track_name || 'Master').toUpperCase().slice(0, 16);
    const bank = Number(state.bank || 0);
    ctx.fillStyle = bypassed ? '#9298a4' : '#f7f9fc';
    ctx.font = '800 15px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText(devName, 66, 26);

    ctx.fillStyle = bypassed ? '#7b828e' : theme.accent;
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(trackName + '  •  ' + (bypassed ? 'BYPASSED' : theme.label) + '  •  BANK ' + (bank + 1), 66, 44);

    // Device Chain Mini-Stompbox Tabs (center-left x=364..648)
    let tabX = 368;
    for (let i = 0; i < Math.min(5, devices.length); i++) {
      const cd = devices[i];
      const ct = STOMPBOX_THEMES[classifyCategory(cd)] || STOMPBOX_THEMES.eq;
      const isSel = i === selIdx;
      roundRect(ctx, tabX, 13, 52, 34, 4);
      ctx.fillStyle = isSel ? ct.top : '#161920';
      ctx.fill();
      ctx.strokeStyle = isSel ? ct.accent : 'rgba(255,255,255,0.16)';
      ctx.lineWidth = isSel ? 1.5 : 1;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(tabX + 8, 21, 3, 0, Math.PI * 2);
      ctx.fillStyle = cd.on === false ? '#3a3f48' : ct.led;
      ctx.fill();

      ctx.fillStyle = isSel ? '#ffffff' : '#9ca4b4';
      ctx.font = '700 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(String(cd.name || ('FX' + (i + 1))).toUpperCase().slice(0, 7), tabX + 5, 41);
      tabX += 56;
    }

    // Live Mini Visualizer (right side x=664..936, y=11..50)
    if (theme.visualizer === 'eq') drawMiniEq(ctx, 664, 11, 272, 39, device, theme.accent);
    else if (theme.visualizer === 'gr') drawMiniGr(ctx, 664, 11, 272, 39, state, theme.accent);
    else drawMiniCrtScope(ctx, 664, 11, 272, 39, state);

    // 8 Rotary Stompbox Knobs aligned 1:1 with Push 3 encoders
    const params = Array.isArray(device.params) ? device.params : [];
    const offset = bank * 8;
    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];

    let activeTouchIdx = -1;
    for (let col = 0; col < 8; col++) {
      const isTouched = !!touched[col];
      if (isTouched) activeTouchIdx = col;
      drawStompboxKnob(ctx, col, params[offset + col] || null, theme.knobRing, theme.knobCap, isTouched, bypassed);
    }

    if (activeTouchIdx >= 0 && params[offset + activeTouchIdx]) {
      drawTouchOverlay(ctx, activeTouchIdx, params[offset + activeTouchIdx], theme.accent);
    }
  }

  /* ── Mode 2: DJ Performance Mode (Dual Deck HUD + Active Touch FX) ── */
  function renderDj(ctx, state) {
    const theme = STOMPBOX_THEMES.entrancer;
    drawAnodizedChassis(ctx, theme, false);

    const dj = state.dj || {};
    const deckA = dj.A || { bpm: 128, playing: false, eqLow: 0.5, eqMid: 0.5, eqHigh: 0.5, filter: 0.5 };
    const deckB = dj.B || { bpm: 128, playing: false, eqLow: 0.5, eqMid: 0.5, eqHigh: 0.5, filter: 0.5 };
    const xf = clamp(Number(dj.crossfader || 0), -1, 1);
    const activeFx = Array.isArray(state.active_dj_fx) ? state.active_dj_fx : [];

    roundRect(ctx, 16, 7, W - 32, 47, 5);
    ctx.fillStyle = 'rgba(9, 11, 16, 0.9)';
    ctx.fill();
    ctx.strokeStyle = theme.accent;
    ctx.lineWidth = 1.2;
    ctx.stroke();

    // Deck A status (left)
    ctx.fillStyle = '#4adbf2';
    ctx.font = '800 13px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('DECK A  ' + Number(deckA.bpm || 128).toFixed(1) + ' BPM  ' + (deckA.playing ? '▶ PLAY' : '■ CUE'), 26, 25);

    // Deck B status (right)
    ctx.textAlign = 'right';
    ctx.fillStyle = '#ec6cd8';
    ctx.fillText('DECK B  ' + Number(deckB.bpm || 128).toFixed(1) + ' BPM  ' + (deckB.playing ? '▶ PLAY' : '■ CUE'), W - 26, 25);
    ctx.textAlign = 'left';

    // Crossfader visual bar (center)
    ctx.fillStyle = '#1d222d';
    ctx.fillRect(390, 15, 180, 12);
    ctx.strokeStyle = 'rgba(255,255,255,0.28)';
    ctx.strokeRect(390, 15, 180, 12);
    const xfX = 480 + xf * 82;
    ctx.fillStyle = '#fcce58';
    ctx.fillRect(xfX - 7, 12, 14, 18);

    // Active Touch FX pills row
    ctx.fillStyle = activeFx.length ? '#fcce58' : '#b7af9a';
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    const fxLine = activeFx.length
      ? 'ACTIVE TOUCH FX:  ' + activeFx.join('  •  ').toUpperCase()
      : '64-PAD DJ MATRIX ARMED  •  TOUCH FX  •  HOT CUES  •  AUTO-LOOPS  •  STEM MUTES';
    ctx.fillText(fxLine.slice(0, 96), 26, 45);

    const bank = Number(state.bank || 0);
    const ent = state.djState || {};
    const knobs = bank === 0
      ? [
          { n: 'A LOW', v: Math.round((deckA.eqLow != null ? deckA.eqLow : 0.5) * 100), min: 0, max: 100, unit: '%' },
          { n: 'A MID', v: Math.round((deckA.eqMid != null ? deckA.eqMid : 0.5) * 100), min: 0, max: 100, unit: '%' },
          { n: 'A HIGH', v: Math.round((deckA.eqHigh != null ? deckA.eqHigh : 0.5) * 100), min: 0, max: 100, unit: '%' },
          { n: 'A FILT', v: Math.round((deckA.filter != null ? deckA.filter : 0.5) * 100), min: 0, max: 100, unit: '%' },
          { n: 'B LOW', v: Math.round((deckB.eqLow != null ? deckB.eqLow : 0.5) * 100), min: 0, max: 100, unit: '%' },
          { n: 'B MID', v: Math.round((deckB.eqMid != null ? deckB.eqMid : 0.5) * 100), min: 0, max: 100, unit: '%' },
          { n: 'B HIGH', v: Math.round((deckB.eqHigh != null ? deckB.eqHigh : 0.5) * 100), min: 0, max: 100, unit: '%' },
          { n: 'B FILT', v: Math.round((deckB.filter != null ? deckB.filter : 0.5) * 100), min: 0, max: 100, unit: '%' },
        ]
      : [
          { n: 'FILTER', v: Math.round(((ent.filter_pos || 0) + 1) * 50), min: 0, max: 100, unit: '%' },
          { n: 'RESO', v: Math.round((ent.filter_res || 0) * 100), min: 0, max: 100, unit: '%' },
          { n: 'WASHOUT', v: Math.round((ent.washout || 0) * 100), min: 0, max: 100, unit: '%' },
          { n: 'REVERB', v: Math.round((ent.reverb_mix || 0) * 100), min: 0, max: 100, unit: '%' },
          { n: 'DELAY', v: Math.round((ent.delay_mix || 0) * 100), min: 0, max: 100, unit: '%' },
          { n: 'PUMP', v: Math.round((ent.pump_depth || 0) * 100), min: 0, max: 100, unit: '%' },
          { n: 'WARMTH', v: Math.round((ent.warmth || 0) * 100), min: 0, max: 100, unit: '%' },
          { n: 'TRANCE', v: Math.round((ent.trance || 0) * 100), min: 0, max: 100, unit: '%' },
        ];
    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];
    for (let col = 0; col < 8; col++) {
      const acc = bank === 0 ? (col < 4 ? '#4adbf2' : '#ec6cd8') : theme.knobRing;
      drawStompboxKnob(ctx, col, knobs[col], acc, theme.knobCap, !!touched[col], false);
    }
  }

  /* ── Mode 3: Multi-Slot Hardware Looper (8 Radial Loop-Ring Visualizers) ── */
  function renderLooper(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#1c2432', mid: '#141a24', bottom: '#0b0e15', accent: '#48d4ff' }, false);

    const looper = state.looper || {};
    const slots = Array.isArray(looper.slots) && looper.slots.length === 8
      ? looper.slots
      : Array.from({ length: 8 }, (_, i) => ({ slot: i, name: 'LOOP ' + (i + 1), state: 'empty', bars: 4, phase: 0, level: 0.85 }));
    const tempo = Number(looper.tempo || state.tempo || 120);
    const quant = String(looper.quantize || '1 Bar').toUpperCase();
    const defBars = Number(looper.default_bars || 4);
    const sel = Number(looper.selected_slot || 0);

    roundRect(ctx, 14, 6, W - 28, 28, 4);
    ctx.fillStyle = 'rgba(10, 13, 20, 0.9)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(72,212,255,0.45)';
    ctx.stroke();

    ctx.fillStyle = '#f4f7fc';
    ctx.font = '800 13px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText('HYPNOMIX PUSH 3 LOOPER', 24, 24);
    ctx.fillStyle = '#58d4ff';
    ctx.font = '700 11px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(tempo.toFixed(1) + ' BPM   •   ' + defBars + ' BARS   •   QUANT ' + quant, 260, 24);

    const STATE_COLORS = {
      recording: '#f43a44',
      armed: '#ff6454',
      overdubbing: '#f8a22a',
      playing: '#3ae47a',
      muted: '#4888f6',
      stopped: '#6092d4',
      empty: '#4c5464',
    };

    for (let i = 0; i < 8; i++) {
      const s = slots[i];
      const x0 = i * COL_W;
      const cx = x0 + 60;
      const cy = 96;
      const st = String(s.state || 'empty');
      const col = STATE_COLORS[st] || '#647082';

      roundRect(ctx, x0 + 4, 38, COL_W - 8, 116, 6);
      ctx.fillStyle = i === sel ? 'rgba(18, 24, 36, 0.92)' : 'rgba(12, 16, 24, 0.82)';
      ctx.fill();
      ctx.strokeStyle = i === sel ? col : 'rgba(255,255,255,0.12)';
      ctx.lineWidth = i === sel ? 2 : 1;
      ctx.stroke();

      ctx.textAlign = 'center';
      ctx.fillStyle = '#dce2ee';
      ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText('L' + (i + 1) + ' · ' + (s.bars || 4) + 'B', cx, 52);

      // Radial loop-ring / bar-phase arc
      const r = 27;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.strokeStyle = '#252c38';
      ctx.lineWidth = 5.5;
      ctx.stroke();

      const ph = clamp(Number(s.phase || 0), 0, 1);
      if (st !== 'empty') {
        const start = -Math.PI / 2;
        const end = start + Math.max(0.06, ph) * Math.PI * 2;
        ctx.save();
        ctx.beginPath();
        ctx.arc(cx, cy, r, start, end, false);
        ctx.strokeStyle = col;
        ctx.lineWidth = 5.5;
        ctx.lineCap = 'round';
        ctx.shadowColor = col;
        ctx.shadowBlur = 8;
        ctx.stroke();
        ctx.restore();
      }

      const STATE_LABELS = { recording: 'REC', armed: 'ARM', overdubbing: 'OVDB', playing: 'PLAY', muted: 'MUTE', stopped: 'STOP', empty: 'EMPTY' };
      ctx.fillStyle = col;
      ctx.font = '800 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(STATE_LABELS[st] || st.slice(0, 4).toUpperCase(), cx, cy + 4);

      ctx.fillStyle = '#9aa6ba';
      ctx.font = '600 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText('LVL ' + Math.round(clamp(Number(s.level != null ? s.level : 0.85), 0, 1) * 100) + '%', cx, 144);
      ctx.textAlign = 'left';
    }
  }

  /* ── Mode 4: 8-Channel Mixer Mode (Live Stereo VU Bridge) ── */
  function renderMixer(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#202632', mid: '#161a24', bottom: '#0c0f15', accent: '#58b6ff' }, false);

    roundRect(ctx, 14, 6, W - 28, 24, 4);
    ctx.fillStyle = 'rgba(10, 12, 18, 0.9)';
    ctx.fill();
    ctx.fillStyle = '#f2f6fc';
    ctx.font = '800 12px -apple-system, BlinkMacSystemFont, "SF Pro Display", sans-serif';
    ctx.fillText('HYPNOMIX 8-CHANNEL MIXER  •  LIVE VU BRIDGE', 24, 22);

    const tracks = Array.isArray(state.tracks) ? state.tracks : [];
    for (let i = 0; i < 8; i++) {
      const tr = tracks[i] || { name: 'Track ' + (i + 1), vol_db: -6, meter: 0.38, mute: false, solo: false };
      const x0 = i * COL_W;
      roundRect(ctx, x0 + 4, 34, COL_W - 8, 120, 5);
      ctx.fillStyle = 'rgba(15, 18, 26, 0.88)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,0.14)';
      ctx.stroke();

      ctx.fillStyle = tr.color || '#58b6ff';
      ctx.fillRect(x0 + 6, 36, COL_W - 12, 3);

      ctx.fillStyle = '#eef2f8';
      ctx.font = '700 10px -apple-system, BlinkMacSystemFont, sans-serif';
      ctx.fillText(String(tr.name || ('TR ' + (i + 1))).toUpperCase().slice(0, 12), x0 + 10, 52);

      // Stereo VU bars
      const meter = clamp(Number(tr.meter != null ? tr.meter : 0.35), 0, 1);
      const my = 58;
      const mh = 72;
      ctx.fillStyle = '#1b202c';
      ctx.fillRect(x0 + 44, my, 12, mh);
      ctx.fillRect(x0 + 62, my, 12, mh);
      const fillH = Math.round(mh * meter);
      if (fillH > 0) {
        const mg = ctx.createLinearGradient(0, my + mh, 0, my);
        mg.addColorStop(0, '#3ae47a');
        mg.addColorStop(0.7, '#f8c434');
        mg.addColorStop(1, '#f24848');
        ctx.fillStyle = mg;
        ctx.fillRect(x0 + 45, my + mh - fillH, 10, fillH);
        ctx.fillRect(x0 + 63, my + mh - fillH, 10, fillH);
      }

      const db = Number(tr.vol_db != null ? tr.vol_db : 0);
      ctx.fillStyle = '#b4c0d4';
      ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText((db >= 0 ? '+' : '') + db.toFixed(1) + ' dB', x0 + 10, 146);

      if (tr.mute) {
        ctx.fillStyle = '#f4a82e';
        ctx.fillText('M', x0 + 96, 146);
      }
      if (tr.solo) {
        ctx.fillStyle = '#4adbf2';
        ctx.fillText('S', x0 + 82, 146);
      }
    }
  }

  /* ── Mode 5: MPE Expressive Instrument Mode ── */
  function renderMpe(ctx, state) {
    const theme = STOMPBOX_THEMES.inst;
    drawAnodizedChassis(ctx, theme, false);

    const mpe = state.mpe || {};
    const root = String(mpe.scale_root || 'A');
    const scale = String(mpe.scale_name || 'Minor').toUpperCase();
    const oct = Number(mpe.octave != null ? mpe.octave : 3);
    const pb = clamp(Number(mpe.pitch_bend || 0), -1, 1);
    const slide = clamp(Number(mpe.slide || 0), 0, 1);
    const pres = clamp(Number(mpe.pressure || 0), 0, 1);

    roundRect(ctx, 16, 8, W - 32, 46, 5);
    ctx.fillStyle = 'rgba(10, 10, 18, 0.9)';
    ctx.fill();
    ctx.strokeStyle = theme.accent;
    ctx.stroke();

    ctx.fillStyle = '#f8f5ff';
    ctx.font = '800 15px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('PUSH 3 EXPRESSIVE MPE  •  ' + root + ' ' + scale + '  •  OCT ' + oct, 28, 28);
    ctx.fillStyle = theme.accent;
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('64 ISOMETRIC 4THS PADS  •  PB ±' + (mpe.pitch_bend_range || 48) + ' ST  •  POLY AFTERTOUCH + SLIDE CC74', 28, 45);

    const bars = [
      { label: 'PRESSURE (Z)', val: pres, col: P31_CORE },
      { label: 'SLIDE (Y · CC74)', val: slide, col: '#54d4f8' },
      { label: 'GLIDE BEND (X)', val: (pb + 1) * 0.5, col: '#f8b644' },
    ];
    for (let i = 0; i < bars.length; i++) {
      const bx = 24 + i * 308;
      roundRect(ctx, bx, 68, 290, 76, 6);
      ctx.fillStyle = 'rgba(10, 12, 20, 0.88)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(188,132,255,0.4)';
      ctx.stroke();
      ctx.fillStyle = '#f0eef8';
      ctx.font = '700 11px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(bars[i].label + '   ' + Math.round(bars[i].val * 100) + '%', bx + 14, 90);
      ctx.fillStyle = '#1b1f2c';
      ctx.fillRect(bx + 14, 104, 262, 22);
      ctx.fillStyle = bars[i].col;
      ctx.fillRect(bx + 14, 104, Math.round(262 * bars[i].val), 22);
    }
  }

  /* ── Mode 6: Session / Clip Launcher Mode ── */
  function renderSession(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#182434', mid: '#101824', bottom: '#090d14', accent: '#48ec98' }, false);

    roundRect(ctx, 14, 6, W - 28, 24, 4);
    ctx.fillStyle = 'rgba(10, 14, 20, 0.9)';
    ctx.fill();
    ctx.fillStyle = '#f0f6fc';
    ctx.font = '800 12px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('HYPNOMIX SESSION CLIP LAUNCHER  •  8×8 PAD MATRIX', 24, 22);

    const tracks = Array.isArray(state.tracks) ? state.tracks : [];
    for (let i = 0; i < 8; i++) {
      const tr = tracks[i] || { name: 'Track ' + (i + 1), clip: 'Clip ' + (i + 1), playing: false };
      const x0 = i * COL_W;
      const playing = !!tr.playing;
      roundRect(ctx, x0 + 4, 34, COL_W - 8, 120, 5);
      ctx.fillStyle = 'rgba(15, 21, 30, 0.9)';
      ctx.fill();
      ctx.strokeStyle = playing ? '#48ec98' : 'rgba(255,255,255,0.14)';
      ctx.lineWidth = playing ? 2 : 1;
      ctx.stroke();

      ctx.fillStyle = tr.color || '#58b6ff';
      ctx.fillRect(x0 + 6, 36, COL_W - 12, 3);
      ctx.fillStyle = '#eef4fa';
      ctx.font = '700 10px -apple-system, BlinkMacSystemFont, sans-serif';
      ctx.fillText(String(tr.name || ('TR ' + (i + 1))).toUpperCase().slice(0, 12), x0 + 10, 54);

      roundRect(ctx, x0 + 10, 66, COL_W - 20, 56, 4);
      ctx.fillStyle = playing ? 'rgba(32, 110, 68, 0.85)' : '#1a202c';
      ctx.fill();
      ctx.strokeStyle = playing ? '#48ec98' : 'rgba(255,255,255,0.14)';
      ctx.stroke();
      ctx.fillStyle = '#f8fbfa';
      ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText((playing ? '▶ ' : '■ ') + String(tr.clip || 'Empty').slice(0, 10), x0 + 16, 98);
    }
  }

  /* ── Mode 7: Multi-Pedal Board & Parallel Split View (4 side-by-side pedals + glowing cables) ── */
  function renderPedalboardBoard(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#1a1d24', mid: '#12151b', bottom: '#0a0c10', accent: '#f4a82e' }, false);
    const pb = state.pedalboard || {};
    const parallel = !!pb.parallel_split;
    const pmix = clamp(Number(pb.parallel_mix != null ? pb.parallel_mix : 0.5), 0, 1);
    const devices = Array.isArray(state.devices) && state.devices.length ? state.devices : [
      { name: 'ACE EQ', kind: 'eq', on: true, params: [{ n: 'Low', v: 2, min: -15, max: 15 }, { n: 'Mid', v: -1, min: -15, max: 15 }, { n: 'High', v: 2.5, min: -15, max: 15 }] },
      { name: 'ACE Compressor', kind: 'comp', on: true, params: [{ n: 'Thresh', v: -18, min: -48, max: 0 }, { n: 'Ratio', v: 4, min: 1, max: 20 }] },
      { name: 'HypnoDrive', kind: 'sat', on: true, params: [{ n: 'Drive', v: 60, min: 0, max: 100 }, { n: 'Warmth', v: 70, min: 0, max: 100 }] },
      { name: 'Shimmer Reverb', kind: 'reverb', on: true, params: [{ n: 'Decay', v: 3.2, min: 0.2, max: 8 }, { n: 'Wet', v: 32, min: 0, max: 100 }] },
    ];
    const selIdx = clamp(Number(state.selected_device_idx || 0), 0, Math.max(0, devices.length - 1));
    const trackName = String(state.track_name || 'Master').toUpperCase().slice(0, 16);

    roundRect(ctx, 14, 5, W - 28, 24, 4);
    ctx.fillStyle = 'rgba(10, 12, 18, 0.9)';
    ctx.fill();
    ctx.strokeStyle = parallel ? '#4dff88' : 'rgba(244,168,46,0.45)';
    ctx.stroke();

    ctx.fillStyle = '#f4f7fc';
    ctx.font = '800 11px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('PEDALBOARD  •  ' + trackName + '  •  ' + (parallel ? ('PARALLEL A/B SPLIT (' + Math.round(pmix * 100) + '% WET)') : 'SERIES STOMPBOX CHAIN'), 24, 21);
    ctx.textAlign = 'right';
    ctx.fillStyle = '#fcce58';
    ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('SHIFT+◀/▶ REORDER  •  CLICK PEDAL TO ZOOM', W - 24, 20);
    ctx.textAlign = 'left';

    const count = Math.min(4, devices.length);
    const cardW = 204;
    const gap = 34;
    const startX = 18;
    for (let i = 0; i < count; i++) {
      const d = devices[i];
      const theme = STOMPBOX_THEMES[classifyCategory(d)] || STOMPBOX_THEMES.eq;
      const bypassed = d.on === false;
      const isSel = i === selIdx;
      const x0 = startX + i * (cardW + gap);
      const y0 = 35;
      const ch = 115;

      // Glowing braided patch cable into next pedal
      if (i < count - 1) {
        const cy = 92;
        ctx.save();
        ctx.strokeStyle = parallel ? '#4dff88' : '#f4a82e';
        ctx.lineWidth = 4;
        ctx.shadowColor = parallel ? '#4dff88' : '#f4a82e';
        ctx.shadowBlur = 7;
        ctx.beginPath();
        ctx.moveTo(x0 + cardW, cy);
        ctx.bezierCurveTo(x0 + cardW + 12, cy + 8, x0 + cardW + gap - 12, cy - 8, x0 + cardW + gap, cy);
        ctx.stroke();
        ctx.restore();
        if (parallel) {
          ctx.strokeStyle = '#54d4f8';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(x0 + 20, 154);
          ctx.lineTo(x0 + cardW + gap + 20, 154);
          ctx.stroke();
        }
      }

      const grad = ctx.createLinearGradient(0, y0, 0, y0 + ch);
      if (bypassed) { grad.addColorStop(0, '#242830'); grad.addColorStop(1, '#13161b'); }
      else { grad.addColorStop(0, theme.top); grad.addColorStop(1, theme.bottom); }
      roundRect(ctx, x0, y0, cardW, ch, 8);
      ctx.fillStyle = grad;
      ctx.fill();
      ctx.strokeStyle = isSel ? '#ffffff' : (bypassed ? '#565c68' : theme.accent);
      ctx.lineWidth = isSel ? 2.2 : 1.2;
      ctx.stroke();

      // Name + status LED
      ctx.fillStyle = bypassed ? '#969ca8' : '#ffffff';
      ctx.font = '800 11px -apple-system, BlinkMacSystemFont, sans-serif';
      ctx.fillText(String(d.name || ('FX ' + (i + 1))).toUpperCase().slice(0, 16), x0 + 10, y0 + 19);
      drawFootswitchLed(ctx, x0 + cardW - 18, y0 + 16, theme.led, !bypassed);

      // Up to 3 mini rotary knobs
      const params = Array.isArray(d.params) ? d.params.slice(0, 3) : [];
      for (let ki = 0; ki < params.length; ki++) {
        const kp = params[ki];
        const kx = x0 + 36 + ki * 64;
        const ky = y0 + 54;
        const nrm = paramNorm(kp);
        const startRad = (135 * Math.PI) / 180;
        const valRad = startRad + nrm * ((270 * Math.PI) / 180);
        ctx.beginPath();
        ctx.arc(kx, ky, 15, startRad, (405 * Math.PI) / 180);
        ctx.strokeStyle = 'rgba(0,0,0,0.5)';
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(kx, ky, 15, startRad, valRad);
        ctx.strokeStyle = bypassed ? '#7b828e' : theme.accent;
        ctx.lineWidth = 3;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(kx, ky, 11, 0, Math.PI * 2);
        ctx.fillStyle = '#181c24';
        ctx.fill();
        ctx.beginPath();
        ctx.moveTo(kx, ky);
        ctx.lineTo(kx + Math.cos(valRad) * 9, ky + Math.sin(valRad) * 9);
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1.8;
        ctx.stroke();
        ctx.textAlign = 'center';
        ctx.fillStyle = '#dce4f0';
        ctx.font = '700 8.5px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillText(String(kp.n || '').toUpperCase().slice(0, 6), kx, ky + 24);
        ctx.textAlign = 'left';
      }

      // Chrome footswitch button at bottom
      const fx = x0 + cardW * 0.5;
      const fy = y0 + ch - 14;
      ctx.beginPath();
      ctx.arc(fx, fy, 9, 0, Math.PI * 2);
      ctx.fillStyle = '#bcc4d0';
      ctx.fill();
      ctx.strokeStyle = '#323842';
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(fx, fy, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = '#eef2f8';
      ctx.fill();
    }
  }

  /* ── Mode 8: MPE X/Y/Pressure Touch-FX Morph Radar ── */
  function renderMorph(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#2b1648', mid: '#1c0e32', bottom: '#0e071a', accent: '#bc84ff' }, false);
    const morph = state.morph || {};
    const mx = clamp(Number(morph.x != null ? morph.x : 0.5), 0, 1);
    const my = clamp(Number(morph.y != null ? morph.y : 0.25), 0, 1);
    const mz = clamp(Number(morph.z != null ? morph.z : 0), 0, 1);
    const active = !!morph.active;

    roundRect(ctx, 14, 6, W - 28, 25, 4);
    ctx.fillStyle = 'rgba(10, 8, 18, 0.9)';
    ctx.fill();
    ctx.strokeStyle = '#bc84ff';
    ctx.stroke();
    ctx.fillStyle = '#f8f4ff';
    ctx.font = '800 11.5px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('PUSH 3 MPE X/Y/Z TOUCH-FX MORPH PAD  •  DJ & ENTRANCER', 24, 22);
    ctx.textAlign = 'right';
    ctx.fillStyle = active ? P31_CORE : '#b2a8cc';
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(active ? '● MORPHING LIVE' : 'DRAG RADAR OR TOUCH ANY PAD', W - 24, 22);
    ctx.textAlign = 'left';

    // Left P31 2D Morph Radar (x=16..420, y=38..152)
    const rx = 16, ry = 38, rw = 404, rh = 114;
    roundRect(ctx, rx, ry, rw, rh, 5);
    ctx.fillStyle = P31_BG;
    ctx.fill();
    ctx.strokeStyle = P31_GRID;
    ctx.lineWidth = 1.6;
    ctx.stroke();

    ctx.strokeStyle = 'rgba(26,92,50,0.65)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(rx + 4, ry + rh * 0.5);
    ctx.lineTo(rx + rw - 4, ry + rh * 0.5);
    ctx.moveTo(rx + rw * 0.5, ry + 4);
    ctx.lineTo(rx + rw * 0.5, ry + rh - 4);
    ctx.stroke();

    const px = rx + 12 + mx * (rw - 24);
    const py = ry + rh - 12 - my * (rh - 24);
    ctx.strokeStyle = 'rgba(77,255,136,0.45)';
    ctx.beginPath();
    ctx.moveTo(rx + 4, py); ctx.lineTo(rx + rw - 4, py);
    ctx.moveTo(px, ry + 4); ctx.lineTo(px, ry + rh - 4);
    ctx.stroke();

    ctx.save();
    const rad = 8 + mz * 18;
    ctx.beginPath();
    ctx.arc(px, py, rad, 0, Math.PI * 2);
    ctx.strokeStyle = P31_HOT;
    ctx.lineWidth = 2;
    ctx.shadowColor = P31_CORE;
    ctx.shadowBlur = 10;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(px, py, 5, 0, Math.PI * 2);
    ctx.fillStyle = P31_CORE;
    ctx.fill();
    ctx.restore();

    ctx.fillStyle = '#68e2f8';
    ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('LP + WET', rx + 8, ry + 13);
    ctx.textAlign = 'right';
    ctx.fillStyle = '#ec78e0';
    ctx.fillText('HP + WET', rx + rw - 8, ry + 13);
    ctx.textAlign = 'left';

    const filtPct = Math.round((mx * 2 - 1) * 100);
    const bars = [
      { lbl: 'X · FILTER SWEEP', val: mx, txt: (filtPct >= 0 ? '+' : '') + filtPct + '%', col: '#54d4f8' },
      { lbl: 'Y · REVERB / WASHOUT', val: my, txt: Math.round(my * 100) + '%', col: '#bc84ff' },
      { lbl: 'Z · PRESSURE / STUTTER', val: mz, txt: Math.round(mz * 100) + '%', col: P31_CORE },
    ];
    for (let i = 0; i < bars.length; i++) {
      const by = 40 + i * 38;
      roundRect(ctx, 440, by, 504, 32, 5);
      ctx.fillStyle = 'rgba(14, 12, 24, 0.9)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(188,132,255,0.35)';
      ctx.stroke();
      ctx.fillStyle = '#e8e4f6';
      ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillText(bars[i].lbl, 452, by + 13);
      ctx.textAlign = 'right';
      ctx.fillStyle = bars[i].col;
      ctx.fillText(bars[i].txt, 932, by + 13);
      ctx.textAlign = 'left';
      ctx.fillStyle = '#1c182c';
      ctx.fillRect(452, by + 19, 480, 7);
      ctx.fillStyle = bars[i].col;
      ctx.fillRect(452, by + 19, Math.round(480 * bars[i].val), 7);
    }
  }

  /* ── Mode 9: Hands-Free AI Mix Review Approval LCD ── */
  function renderReview(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#18283a', mid: '#101b28', bottom: '#080e16', accent: '#58b6ff' }, false);
    const rev = state.review || {};
    const findings = Array.isArray(rev.findings) && rev.findings.length ? rev.findings : [
      { id: 'f1', title: 'Vocal 3.2 kHz Presence Lift', track: 'Lead Vocal', category: 'EQ', detail: '+2.1 dB wide bell for clarity over synths', amount: 75, decision: 'pending' },
    ];
    const idx = clamp(Number(rev.index || 0), 0, findings.length - 1);
    const cur = findings[idx];
    const amt = clamp(Number(rev.amount != null ? rev.amount : (cur.amount != null ? cur.amount : 75)), 0, 100);
    const ab = !!rev.ab_bypass;
    const dec = String(cur.decision || 'pending').toUpperCase();
    const decCol = dec === 'APPROVED' ? '#3ae47a' : (dec === 'DECLINED' ? '#f24848' : '#f6c63e');

    roundRect(ctx, 14, 6, W - 28, 25, 4);
    ctx.fillStyle = 'rgba(10, 14, 22, 0.9)';
    ctx.fill();
    ctx.strokeStyle = '#58b6ff';
    ctx.stroke();
    ctx.fillStyle = '#f6faff';
    ctx.font = '800 11.5px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('HYPNOMIX AI MIX REVIEW  •  FINDING ' + (idx + 1) + ' / ' + findings.length, 24, 22);
    ctx.textAlign = 'right';
    ctx.fillStyle = decCol;
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText(dec + '   ' + (ab ? '[A/B BYPASS]' : '[PROCESSED]'), W - 24, 22);
    ctx.textAlign = 'left';

    roundRect(ctx, 16, 38, 604, 112, 6);
    ctx.fillStyle = 'rgba(12, 16, 26, 0.92)';
    ctx.fill();
    ctx.strokeStyle = decCol;
    ctx.lineWidth = 1.8;
    ctx.stroke();

    ctx.fillStyle = '#ffffff';
    ctx.font = '800 15px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText(String(cur.title || 'Mix Finding').slice(0, 44), 28, 60);
    ctx.fillStyle = '#58b6ff';
    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('TRACK: ' + String(cur.track || 'Master').toUpperCase() + '  •  ' + String(cur.category || 'MIX').toUpperCase(), 28, 80);
    ctx.fillStyle = '#c4cee0';
    ctx.font = '500 11px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText(String(cur.detail || '').slice(0, 68), 28, 100);

    // Clickable hands-free action pills on LCD (A/B, Approve, Decline)
    const pills = [
      { x: 28,  w: 144, bg: ab ? '#704e16' : '#244456', txt: 'PAD 1-2: A/B' },
      { x: 184, w: 196, bg: '#165c36', txt: 'PAD 3-5: APPROVE' },
      { x: 392, w: 196, bg: '#6c1a22', txt: 'PAD 6-8: DECLINE' },
    ];
    for (let i = 0; i < pills.length; i++) {
      roundRect(ctx, pills[i].x, 114, pills[i].w, 26, 4);
      ctx.fillStyle = pills[i].bg;
      ctx.fill();
      ctx.fillStyle = '#f6fafc';
      ctx.font = '800 10px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.textAlign = 'center';
      ctx.fillText(pills[i].txt, pills[i].x + pills[i].w * 0.5, 131);
    }
    ctx.textAlign = 'left';

    // Amount % rotary knob in column 5.5
    drawStompboxKnob(ctx, 5, { n: 'AMOUNT', v: amt, min: 0, max: 100, unit: '%' }, '#58b6ff', '#121b28', false, ab);

    // Progress summary card (right)
    const appN = findings.filter((f) => f.decision === 'approved').length;
    const decN = findings.filter((f) => f.decision === 'declined').length;
    const penN = Math.max(0, findings.length - appN - decN);
    roundRect(ctx, 742, 40, 202, 110, 6);
    ctx.fillStyle = 'rgba(12, 16, 24, 0.9)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(88,182,255,0.35)';
    ctx.stroke();
    ctx.fillStyle = '#9fb2cc';
    ctx.font = '700 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('MIX REVIEW PROGRESS', 756, 58);
    ctx.fillStyle = '#3ae47a'; ctx.font = '700 11px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.fillText('APPROVED : ' + appN, 756, 82);
    ctx.fillStyle = '#f24848';
    ctx.fillText('DECLINED : ' + decN, 756, 102);
    ctx.fillStyle = '#f6c63e';
    ctx.fillText('PENDING  : ' + penN, 756, 122);
  }

  /* ── Mode 10: Groove Drummer & Smart Chord-Pack Mode ── */
  function renderDrummer(ctx, state) {
    drawAnodizedChassis(ctx, { top: '#302016', mid: '#211610', bottom: '#110c09', accent: '#f69830' }, false);
    const dr = state.drummer || {};
    const steps = Array.isArray(dr.steps) && dr.steps.length === 16 ? dr.steps : [1, 0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0];
    const activeStep = Math.floor(Number(dr.active_step || 0)) % 16;

    roundRect(ctx, 14, 6, W - 28, 46, 5);
    ctx.fillStyle = 'rgba(12, 10, 10, 0.9)';
    ctx.fill();
    ctx.strokeStyle = '#f69830';
    ctx.stroke();

    ctx.fillStyle = '#fcf8f2';
    ctx.font = '800 11.5px -apple-system, BlinkMacSystemFont, sans-serif';
    ctx.fillText('GROOVE DRUMMER + CHORD PACK  •  HIT: ' + String(dr.last_hit || 'KICK') + '  •  CHORD: ' + String(dr.last_chord || 'i'), 24, 21);

    // 16-step Groove LED sequencer bar
    for (let si = 0; si < 16; si++) {
      const sx = 24 + si * 39;
      const sv = Number(steps[si] || 0);
      roundRect(ctx, sx, 30, 33, 15, 3);
      ctx.fillStyle = sv === 2 ? '#f24444' : (sv === 1 ? '#f6a82e' : '#24201c');
      ctx.fill();
      ctx.strokeStyle = si === activeStep ? '#ffffff' : 'rgba(255,255,255,0.16)';
      ctx.lineWidth = si === activeStep ? 1.8 : 1;
      ctx.stroke();
    }

    drawMiniCrtScope(ctx, 664, 10, 274, 38, state);

    const knobs = [
      { n: 'SWING',    v: dr.swing != null ? dr.swing : 18,       min: 0, max: 75,  unit: '%' },
      { n: 'HUMANIZE', v: dr.humanize != null ? dr.humanize : 24, min: 0, max: 100, unit: '%' },
      { n: 'GRV LOCK', v: dr.groove_lock != null ? dr.groove_lock : 65, min: 0, max: 100, unit: '%' },
      { n: 'VELOCITY', v: dr.velocity != null ? dr.velocity : 108, min: 1, max: 127, unit: '' },
      { n: 'KICK PCH', v: dr.kick_punch != null ? dr.kick_punch : 72, min: 0, max: 100, unit: '%' },
      { n: 'HAT GRV',  v: dr.hat_groove != null ? dr.hat_groove : 58, min: 0, max: 100, unit: '%' },
      { n: 'KIT DRV',  v: dr.kit_drive != null ? dr.kit_drive : 32, min: 0, max: 100, unit: '%' },
      { n: 'REPEAT',   v: dr.repeat_div || '1/16',                min: 0, max: 1,   unit: '' },
    ];
    const touched = Array.isArray(state.touched_encoders) ? state.touched_encoders : [];
    for (let col = 0; col < 8; col++) {
      drawStompboxKnob(ctx, col, knobs[col], '#f8a834', '#221812', !!touched[col], false);
    }
  }

  /* ── Universal 19px Top Encoder Strip (directly below Push 3's 8 physical knobs!) ── */
  function resolveTopEncoderLabels(state) {
    const mode = String((state && state.mode) || 'pedalboard').toLowerCase();
    const bank = Number((state && state.bank) || 0);
    if (mode === 'dj') {
      const dj = (state && state.dj) || {};
      const a = dj.A || {}; const b = dj.B || {}; const ent = (state && state.djState) || {};
      if (bank === 0) {
        return [
          { n: 'A LOW',  v: Math.round((a.eqLow != null ? a.eqLow : 0.5) * 100) + '%',  c: '#4adbf2' },
          { n: 'A MID',  v: Math.round((a.eqMid != null ? a.eqMid : 0.5) * 100) + '%',  c: '#4adbf2' },
          { n: 'A HIGH', v: Math.round((a.eqHigh != null ? a.eqHigh : 0.5) * 100) + '%', c: '#4adbf2' },
          { n: 'A FILT', v: Math.round((a.filter != null ? a.filter : 0.5) * 100) + '%', c: '#4adbf2' },
          { n: 'B LOW',  v: Math.round((b.eqLow != null ? b.eqLow : 0.5) * 100) + '%',  c: '#ec6cd8' },
          { n: 'B MID',  v: Math.round((b.eqMid != null ? b.eqMid : 0.5) * 100) + '%',  c: '#ec6cd8' },
          { n: 'B HIGH', v: Math.round((b.eqHigh != null ? b.eqHigh : 0.5) * 100) + '%', c: '#ec6cd8' },
          { n: 'B FILT', v: Math.round((b.filter != null ? b.filter : 0.5) * 100) + '%', c: '#ec6cd8' },
        ];
      }
      return [
        { n: 'FILTER',  v: Math.round(((ent.filter_pos || 0) + 1) * 50) + '%', c: '#fcce58' },
        { n: 'RESO',    v: Math.round((ent.filter_res || 0) * 100) + '%',      c: '#fcce58' },
        { n: 'WASHOUT', v: Math.round((ent.washout || 0) * 100) + '%',         c: '#fcce58' },
        { n: 'REVERB',  v: Math.round((ent.reverb_mix || 0) * 100) + '%',      c: '#fcce58' },
        { n: 'DELAY',   v: Math.round((ent.delay_mix || 0) * 100) + '%',       c: '#fcce58' },
        { n: 'PUMP',    v: Math.round((ent.pump_depth || 0) * 100) + '%',      c: '#fcce58' },
        { n: 'WARMTH',  v: Math.round((ent.warmth || 0) * 100) + '%',          c: '#fcce58' },
        { n: 'TRANCE',  v: Math.round((ent.trance || 0) * 100) + '%',          c: '#fcce58' },
      ];
    }
    if (mode === 'looper') {
      const slots = (state && state.looper && state.looper.slots) || [];
      return Array.from({ length: 8 }, (_, i) => {
        const s = slots[i] || { level: 0.85, state: 'empty' };
        return { n: 'L' + (i + 1) + ' LVL', v: Math.round((s.level != null ? s.level : 0.85) * 100) + '%', c: '#58d4ff' };
      });
    }
    if (mode === 'morph') {
      const m = (state && state.morph) || {};
      return [
        { n: 'FILTER X', v: Math.round(((m.x != null ? m.x : 0.5) * 2 - 1) * 100) + '%', c: '#54d4f8' },
        { n: 'WASH Y',   v: Math.round((m.y != null ? m.y : 0.25) * 100) + '%',          c: '#bc84ff' },
        { n: 'PRESS Z',  v: Math.round((m.z || 0) * 100) + '%',                          c: '#4dff88' },
        { n: 'LATCH',    v: m.latch ? 'ON' : 'OFF',                                      c: '#fcce58' },
        { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' },
      ];
    }
    if (mode === 'review') {
      const rv = (state && state.review) || {};
      const tot = Array.isArray(rv.findings) ? rv.findings.length : 1;
      return [
        { n: 'AMOUNT',  v: (rv.amount != null ? rv.amount : 75) + '%', c: '#58b6ff' },
        { n: 'FINDING', v: ((rv.index || 0) + 1) + '/' + tot,          c: '#58b6ff' },
        { n: 'A/B',     v: rv.ab_bypass ? 'BYP' : 'ON',                c: '#fcce58' },
        { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' }, { n: '—', v: '', c: '#4c5464' },
      ];
    }
    if (mode === 'drummer') {
      const dr = (state && state.drummer) || {};
      return [
        { n: 'SWING',    v: Math.round(dr.swing != null ? dr.swing : 18) + '%',         c: '#f8a834' },
        { n: 'HUMANIZE', v: Math.round(dr.humanize != null ? dr.humanize : 24) + '%',   c: '#f8a834' },
        { n: 'GRV LOCK', v: Math.round(dr.groove_lock != null ? dr.groove_lock : 65) + '%', c: '#f8a834' },
        { n: 'VELOCITY', v: String(dr.velocity != null ? dr.velocity : 108),            c: '#f8a834' },
        { n: 'KICK PCH', v: Math.round(dr.kick_punch != null ? dr.kick_punch : 72) + '%', c: '#f8a834' },
        { n: 'HAT GRV',  v: Math.round(dr.hat_groove != null ? dr.hat_groove : 58) + '%', c: '#f8a834' },
        { n: 'KIT DRV',  v: Math.round(dr.kit_drive != null ? dr.kit_drive : 32) + '%',  c: '#f8a834' },
        { n: 'REPEAT',   v: String(dr.repeat_div || '1/16'),                            c: '#f8a834' },
      ];
    }
    if (mode === 'mixer' || mode === 'session') {
      const trs = (state && Array.isArray(state.tracks)) ? state.tracks : [];
      return Array.from({ length: 8 }, (_, i) => {
        const t = trs[i] || { name: 'TR ' + (i + 1), vol_db: -6 };
        return { n: String(t.name || ('TR ' + (i + 1))).toUpperCase().slice(0, 8), v: (Number(t.vol_db || 0).toFixed(0)) + 'dB', c: t.color || '#58b6ff' };
      });
    }
    if (mode === 'mpe') {
      const mp = (state && state.mpe) || {};
      return [
        { n: 'ROOT',    v: String(mp.scale_root || 'A'), c: '#bc84ff' },
        { n: 'SCALE',   v: String(mp.scale_name || 'Min').slice(0, 5), c: '#bc84ff' },
        { n: 'OCTAVE',  v: String(mp.octave != null ? mp.octave : 3), c: '#bc84ff' },
        { n: 'PB RNG',  v: '±' + (mp.pitch_bend_range || 48), c: '#bc84ff' },
        { n: 'PRESS',   v: Math.round((mp.pressure || 0) * 100) + '%', c: '#4dff88' },
        { n: 'SLIDE',   v: Math.round((mp.slide || 0) * 100) + '%', c: '#54d4f8' },
        { n: 'GLIDE',   v: Math.round((mp.pitch_bend || 0) * 100) + '%', c: '#f8b644' },
        { n: 'MPE',     v: mp.enabled !== false ? 'ON' : 'OFF', c: '#bc84ff' },
      ];
    }
    // Pedalboard / Modular: directly read active device's 8 mapped params
    const devices = (state && Array.isArray(state.devices)) ? state.devices : [];
    const selIdx = clamp(Number((state && state.selected_device_idx) || 0), 0, Math.max(0, devices.length - 1));
    const dev = (state && state.device) || devices[selIdx] || { params: [] };
    const cat = mode === 'modular' ? 'modular' : classifyCategory(dev);
    const acc = (STOMPBOX_THEMES[cat] || STOMPBOX_THEMES.eq).accent;
    const params = Array.isArray(dev.params) ? dev.params : [];
    const off = bank * 8;
    return Array.from({ length: 8 }, (_, i) => {
      const p = params[off + i];
      if (!p) return { n: '—', v: '', c: '#4c5464' };
      return { n: String(p.n || p.label || p.name || ('P' + (i + 1))).toUpperCase().slice(0, 9), v: formatParamValue(p), c: acc };
    });
  }

  function drawTopEncoderStrip(ctx, state) {
    const items = resolveTopEncoderLabels(state);
    const touched = (state && Array.isArray(state.touched_encoders)) ? state.touched_encoders : [];

    // Crisp 19px dark hardware strip right at the top edge (y=0..19) beneath Push 3's 8 knobs
    ctx.fillStyle = '#07090e';
    ctx.fillRect(0, 0, W, 19);
    ctx.fillStyle = 'rgba(255,255,255,0.16)';
    ctx.fillRect(0, 18, W, 1);

    for (let i = 0; i < 8; i++) {
      const x0 = i * COL_W;
      const it = items[i] || { n: '—', v: '', c: '#4c5464' };
      const isT = !!touched[i];

      if (isT) {
        ctx.fillStyle = it.c || '#58b6ff';
        ctx.fillRect(x0 + 1, 0, COL_W - 2, 18);
      } else {
        ctx.fillStyle = it.c || '#4c5464';
        ctx.fillRect(x0 + 2, 0, COL_W - 4, 2);
      }

      if (i > 0) {
        ctx.fillStyle = 'rgba(255,255,255,0.14)';
        ctx.fillRect(x0, 2, 1, 16);
      }

      ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      ctx.fillStyle = isT ? '#07090e' : '#f2f6fc';
      ctx.textAlign = 'left';
      ctx.fillText(it.n, x0 + 6, 13.5);

      if (it.v) {
        ctx.font = '700 9px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillStyle = isT ? '#07090e' : (it.c || '#9cb0cc');
        ctx.textAlign = 'right';
        ctx.fillText(String(it.v).slice(0, 7), x0 + COL_W - 6, 13.5);
      }
    }
    ctx.textAlign = 'left';
  }

  function render(canvas, state) {
    if (!canvas) return false;
    if (canvas.width !== W) canvas.width = W;
    if (canvas.height !== H) canvas.height = H;
    const ctx = canvas.getContext('2d');
    if (!ctx) return false;
    const st = state || {};
    const mode = String(st.mode || 'pedalboard').toLowerCase();

    // Render mode body slightly compressed vertically beneath the permanent 19px top knob strip
    ctx.save();
    ctx.translate(0, 19);
    ctx.scale(1, (H - 19) / H);
    if (mode === 'looper') renderLooper(ctx, st);
    else if (mode === 'dj') renderDj(ctx, st);
    else if (mode === 'morph') renderMorph(ctx, st);
    else if (mode === 'review') renderReview(ctx, st);
    else if (mode === 'drummer') renderDrummer(ctx, st);
    else if (mode === 'mixer') renderMixer(ctx, st);
    else if (mode === 'session') renderSession(ctx, st);
    else if (mode === 'mpe') renderMpe(ctx, st);
    else if (mode === 'modular') renderPedalboard(ctx, st, 'modular');
    else if (st.pedalboard && st.pedalboard.view === 'board') renderPedalboardBoard(ctx, st);
    else renderPedalboard(ctx, st, null);
    ctx.restore();

    // Always draw crisp 1:1 top knob-name strip across y=0..19 directly beneath Push 3's 8 encoders
    drawTopEncoderStrip(ctx, st);
    return true;
  }

  /* Pack Canvas RGBA pixels -> Push 3 16-bit LE BGR565 Uint8Array (307,200 bytes) */
  function packCanvasToBgr565(canvas) {
    const ctx = canvas && canvas.getContext && canvas.getContext('2d');
    if (!ctx) return null;
    const img = ctx.getImageData(0, 0, W, H);
    const rgba = img.data;
    const out = new Uint16Array(W * H);
    for (let i = 0, p = 0; i < out.length; i++, p += 4) {
      const r = rgba[p];
      const g = rgba[p + 1];
      const b = rgba[p + 2];
      out[i] = ((b & 0xf8) << 8) | ((g & 0xfc) << 3) | (r >> 3);
    }
    return new Uint8Array(out.buffer);
  }

  /* Hit-test helper for interactive clicks on the 960x160 LCD mirror */
  function hitTest(x, y, state) {
    const mode = String((state && state.mode) || 'pedalboard').toLowerCase();
    if (y >= 0 && y < 19) {
      return { kind: 'encoder', index: clamp(Math.floor(x / COL_W), 0, 7) };
    }
    const by = ((y - 19) * H) / (H - 19);
    if (mode === 'pedalboard' && state && state.pedalboard && state.pedalboard.view === 'board' && by >= 35) {
      const idx = Math.floor((x - 18) / 238);
      if (idx >= 0 && idx < 4) {
        if (by >= 122) return { kind: 'board_bypass', index: idx };
        return { kind: 'board_select', index: idx };
      }
    }
    if (mode === 'pedalboard' || mode === 'modular') {
      if (x >= 20 && x <= 64 && by >= 10 && by <= 54) {
        return { kind: 'bypass' };
      }
      if (x >= 364 && x <= 650 && by >= 12 && by <= 50) {
        const idx = Math.floor((x - 368) / 56);
        if (idx >= 0 && idx < 5) return { kind: 'device_tab', index: idx };
      }
      if (by >= 56) {
        const col = clamp(Math.floor(x / COL_W), 0, 7);
        return { kind: 'encoder', index: col };
      }
    }
    if (mode === 'morph' && x >= 16 && x <= 420 && by >= 38 && by <= 152) {
      return {
        kind: 'morph_xy',
        x: clamp((x - 28) / 380, 0, 1),
        y: clamp((140 - by) / 90, 0, 1),
      };
    }
    if (mode === 'review' && by >= 112 && by <= 142) {
      if (x >= 28 && x <= 172) return { kind: 'review_ab' };
      if (x >= 184 && x <= 380) return { kind: 'review_approve' };
      if (x >= 392 && x <= 588) return { kind: 'review_decline' };
    }
    if (mode === 'looper' && by >= 36) {
      return { kind: 'looper_slot', slot: clamp(Math.floor(x / COL_W), 0, 7) };
    }
    return null;
  }

  HX.pushPedalboard = {
    WIDTH: W,
    HEIGHT: H,
    STOMPBOX_THEMES,
    classifyCategory,
    formatParamValue,
    paramNorm,
    render,
    packCanvasToBgr565,
    hitTest,
  };
})();
