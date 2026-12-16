/* HypnoBoard — stompbox face renderer (knobs, faders, jewel LEDs, footswitches).
 * Pure DOM builders; no event wiring (app.js owns interaction).
 */
(function () {
  'use strict';
  const HB = (window.HB = window.HB || {});

  const KNOB_MIN = -135, KNOB_MAX = 135;

  /* Silkscreen tick ring (11 ticks, -135°..+135°), drawn in currentColor. */
  const TICKS = (function () {
    let d = '';
    for (let i = 0; i <= 10; i++) {
      const a = (KNOB_MIN + (i / 10) * (KNOB_MAX - KNOB_MIN) - 90) * Math.PI / 180;
      const r0 = i % 5 === 0 ? 17.2 : 18, r1 = 19.6;
      d += 'M' + (20 + r0 * Math.cos(a)).toFixed(2) + ' ' + (20 + r0 * Math.sin(a)).toFixed(2) +
           'L' + (20 + r1 * Math.cos(a)).toFixed(2) + ' ' + (20 + r1 * Math.sin(a)).toFixed(2);
    }
    return d;
  })();

  const KNURL = 'stroke-dasharray="1.1 1.1"';

  /* Fender-style skirt numbers 1..10, printed on the skirt so they turn with it. */
  const SKIRT_NUMS = (function () {
    let t = '';
    for (let i = 1; i <= 10; i++) {
      const a = (KNOB_MIN + ((i - 1) / 9) * (KNOB_MAX - KNOB_MIN) - 90) * Math.PI / 180;
      t += '<text class="k-num" x="' + (20 + 13.1 * Math.cos(a)).toFixed(2) + '" y="' + (20 + 13.1 * Math.sin(a)).toFixed(2) + '">' + i + '</text>';
    }
    return t;
  })();

  /* Rotating group per knob style. Coordinates live in a 40×40 box. */
  const KNOB_BODY = {
    davies:
      '<circle class="k-skirt" cx="20" cy="20" r="16.4"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15.4" ' + KNURL + '/>' +
      '<circle class="k-body" cx="20" cy="20" r="12" fill="url(#hbKnobBlack)"/>' +
      '<line class="k-ptr" x1="20" y1="17" x2="20" y2="4.6"/>',
    boss:
      '<circle class="k-skirt" cx="20" cy="20" r="16.4"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15.6" ' + KNURL + '/>' +
      '<circle class="k-cap" cx="20" cy="20" r="9.6" fill="url(#hbKnobSilver)"/>' +
      '<line class="k-ptr" x1="20" y1="10.6" x2="20" y2="4.4"/>',
    machined:
      '<circle class="k-skirt" cx="20" cy="20" r="16.2" fill="url(#hbAlu)"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15.2" ' + KNURL + '/>' +
      '<circle class="k-cap" cx="20" cy="20" r="11" fill="url(#hbAluTop)"/>' +
      '<circle class="k-dot" cx="20" cy="8" r="1.7"/>',
    oxblood:
      '<circle class="k-skirt" cx="20" cy="20" r="16"/>' +
      '<circle class="k-body" cx="20" cy="20" r="14" fill="url(#hbCream)"/>' +
      '<line class="k-ptr" x1="20" y1="19" x2="20" y2="5.5"/>',
    muff:
      '<circle class="k-skirt" cx="20" cy="20" r="16.4" fill="url(#hbKnobSilver)"/>' +
      '<circle class="k-body" cx="20" cy="20" r="11.5" fill="url(#hbKnobBlack)"/>' +
      '<line class="k-ptr" x1="20" y1="15" x2="20" y2="4.5"/>',
    skirt:
      '<circle class="k-skirt" cx="20" cy="20" r="16.6"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="7.6" fill="url(#hbKnobSilver)"/>' +
      '<line class="k-ptr" x1="20" y1="12" x2="20" y2="3.8"/>',
    mxr:
      '<circle class="k-skirt" cx="20" cy="20" r="15"/>' +
      '<circle class="k-body" cx="20" cy="20" r="13.2" fill="url(#hbKnobBlack)"/>' +
      '<line class="k-ptr" x1="20" y1="15" x2="20" y2="6.4"/>',
    speed:
      '<circle class="k-skirt" cx="20" cy="20" r="16.6"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15.8" stroke-dasharray="0.9 0.9"/>' +
      '<circle class="k-body" cx="20" cy="20" r="13.6" fill="url(#hbKnobBlack)"/>' +
      '<line class="k-ptr" x1="20" y1="14" x2="20" y2="5"/>',
    dl:
      '<circle class="k-skirt" cx="20" cy="20" r="16"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15" ' + KNURL + '/>' +
      '<circle class="k-body" cx="20" cy="20" r="11.6" fill="url(#hbKnobBlack)"/>' +
      '<circle class="k-dot" cx="20" cy="7.6" r="1.6"/>',
    chrome:
      '<circle class="k-skirt" cx="20" cy="20" r="16"/>' +
      '<circle class="k-body" cx="20" cy="20" r="14.4" fill="url(#hbChrome)"/>' +
      '<line class="k-ptr" x1="20" y1="15" x2="20" y2="5.4"/>',
    gold:
      '<circle class="k-skirt" cx="20" cy="20" r="16.4"/>' +
      '<circle class="k-body" cx="20" cy="20" r="14" fill="url(#hbGold)"/>' +
      '<line class="k-ptr" x1="20" y1="16" x2="20" y2="5.2"/>',
    pastel:
      '<circle class="k-skirt" cx="20" cy="20" r="16"/>' +
      '<circle class="k-body" cx="20" cy="20" r="13.6"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="7"/>' +
      '<line class="k-ptr" x1="20" y1="13" x2="20" y2="6"/>',
    /* ---- amp-head knobs ---- */
    fender:
      '<circle class="k-skirt" cx="20" cy="20" r="16.8"/>' + SKIRT_NUMS +
      '<circle class="k-cap" cx="20" cy="20" r="8.4" fill="url(#hbKnobSilver)"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="7.6" stroke-dasharray=".7 .7"/>' +
      '<line class="k-ptr" x1="20" y1="11.2" x2="20" y2="3.6"/>',
    chicken:
      '<circle class="k-skirt" cx="20" cy="20" r="11.2"/>' +
      '<path class="k-beak" d="M15.1 14 L18.5 3.9 Q20 2.5 21.5 3.9 L24.9 14 Z" fill="url(#hbCream)"/>' +
      '<circle class="k-body" cx="20" cy="20" r="9.8" fill="url(#hbCream)"/>' +
      '<line class="k-ptr" x1="20" y1="5" x2="20" y2="14"/>',
    ampgold:
      '<circle class="k-skirt" cx="20" cy="20" r="16.4"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15.3" ' + KNURL + '/>' +
      '<circle class="k-cap" cx="20" cy="20" r="10.6" fill="url(#hbGold)"/>' +
      '<line class="k-ptr" x1="20" y1="12.4" x2="20" y2="4.2"/>',
    knurl:
      '<circle class="k-skirt" cx="20" cy="20" r="16.2" fill="url(#hbChrome)"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="14.8" stroke-dasharray=".75 .75"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="10.4" fill="url(#hbAluTop)"/>' +
      '<line class="k-ptr" x1="20" y1="16" x2="20" y2="5"/>',
    silvertop:
      '<circle class="k-skirt" cx="20" cy="20" r="16"/>' +
      '<circle class="k-body" cx="20" cy="20" r="14.2" fill="url(#hbKnobBlack)"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="9.4" fill="url(#hbAluTop)"/>' +
      '<line class="k-ptr" x1="20" y1="13" x2="20" y2="4.4"/>',
    /* ---- Iteration 3 ---- */
    nam:
      '<circle class="k-skirt" cx="20" cy="20" r="16.2" fill="url(#hbAnod)"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15.2" ' + KNURL + '/>' +
      '<circle class="k-cap" cx="20" cy="20" r="10.8" fill="url(#hbKnobBlack)"/>' +
      '<circle class="k-ring" cx="20" cy="20" r="10.8"/>' +
      '<circle class="k-dot" cx="20" cy="7.4" r="1.7"/>',
    chickblk:
      '<circle class="k-skirt" cx="20" cy="20" r="11.6"/>' +
      '<path class="k-beak" d="M15.1 14 L18.5 3.9 Q20 2.5 21.5 3.9 L24.9 14 Z" fill="url(#hbKnobBlack)"/>' +
      '<circle class="k-body" cx="20" cy="20" r="10.2" fill="url(#hbKnobBlack)"/>' +
      '<line class="k-ptr" x1="20" y1="5" x2="20" y2="13.5"/>',
    barrel:
      '<circle class="k-skirt" cx="20" cy="20" r="15.6"/>' +
      '<circle class="k-body" cx="20" cy="20" r="14.2" fill="url(#hbBarrel)"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="13.2" stroke-dasharray="1.6 1.2"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="8.6" fill="url(#hbBarrel)"/>' +
      '<line class="k-ptr" x1="20" y1="15" x2="20" y2="6.2"/>',
    /* ---- Iteration 4 ---- */
    ivory:
      '<circle class="k-skirt" cx="20" cy="20" r="14.6"/>' +
      '<path class="k-beak" d="M16.6 9.6 L19.2 3.6 Q20 2.7 20.8 3.6 L23.4 9.6 Z" fill="url(#hbIvory)"/>' +
      '<circle class="k-body" cx="20" cy="20" r="12.6" fill="url(#hbIvory)"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="6.2"/>' +
      '<line class="k-ptr" x1="20" y1="4.4" x2="20" y2="13"/>',
    micro:
      '<circle class="k-skirt" cx="20" cy="20" r="16"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15" stroke-dasharray=".8 1"/>' +
      '<circle class="k-body" cx="20" cy="20" r="12.2"/>' +
      '<line class="k-ptr" x1="20" y1="14" x2="20" y2="5.6"/>',
    arcade:
      '<circle class="k-skirt" cx="20" cy="20" r="16.2"/>' +
      '<circle class="k-ring" cx="20" cy="20" r="14.4"/>' +
      '<circle class="k-body" cx="20" cy="20" r="12.4" fill="url(#hbKnobBlack)"/>' +
      '<rect class="k-dot" x="18.4" y="5.4" width="3.2" height="3.2" rx=".4"/>',
    /* ---- Iteration 5 ---- */
    slo:
      '<circle class="k-skirt" cx="20" cy="20" r="12.2"/>' +
      '<circle class="k-body" cx="20" cy="20" r="10.6"/>' +
      '<path class="k-beak" d="M15.4 13.6 L18.6 3.8 Q20 2.4 21.4 3.8 L24.6 13.6 Z" fill="url(#hbCream)"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="5.4"/>' +
      '<line class="k-ptr" x1="20" y1="4.8" x2="20" y2="13.2"/>',
    hiwatt:
      '<circle class="k-skirt" cx="20" cy="20" r="16.4"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15.4" ' + KNURL + '/>' +
      '<circle class="k-body" cx="20" cy="20" r="11.8" fill="url(#hbKnobBlack)"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="5.6" fill="url(#hbKnobSilver)"/>' +
      '<line class="k-ptr" x1="20" y1="3.8" x2="20" y2="13.6"/>',
    moog:
      '<circle class="k-skirt" cx="20" cy="20" r="16.8"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="14.9" stroke-dasharray="2.3 1.6"/>' +
      '<circle class="k-body" cx="20" cy="20" r="12" fill="url(#hbKnobBlack)"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="5.2" fill="url(#hbAluTop)"/>' +
      '<line class="k-ptr" x1="20" y1="14.4" x2="20" y2="4.6"/>',
    trim:
      '<circle class="k-skirt" cx="20" cy="20" r="15"/>' +
      '<circle class="k-body" cx="20" cy="20" r="11"/>' +
      '<path class="k-ptr" d="M20 11v18M14.5 20h11"/>',
    /* ---- Iteration 6 ---- */
    bakelite:
      '<circle class="k-skirt" cx="20" cy="20" r="14.8"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="13.9" stroke-dasharray="1.9 1.3"/>' +
      '<circle class="k-body" cx="20" cy="20" r="11.8" fill="url(#hbBakelite)"/>' +
      '<path class="k-beak" d="M18.3 9 L20 3.2 L21.7 9 Z"/>' +
      '<line class="k-ptr" x1="20" y1="6" x2="20" y2="15.5"/>',
    whiteptr:
      '<circle class="k-skirt" cx="20" cy="20" r="16.2"/>' +
      '<circle class="k-knurl" cx="20" cy="20" r="15.2" ' + KNURL + '/>' +
      '<circle class="k-body" cx="20" cy="20" r="12.6" fill="url(#hbKnobBlack)"/>' +
      '<circle class="k-cap" cx="20" cy="20" r="5" fill="url(#hbGold)"/>' +
      '<line class="k-ptr" x1="20" y1="4" x2="20" y2="14.4"/>',
    /* ---- Iteration 7 ---- */
    brownch:
      '<circle class="k-skirt" cx="20" cy="20" r="11.2"/>' +
      '<path class="k-beak" d="M15.1 14 L18.5 3.9 Q20 2.5 21.5 3.9 L24.9 14 Z" fill="url(#hbBakelite)"/>' +
      '<circle class="k-body" cx="20" cy="20" r="9.8" fill="url(#hbBakelite)"/>' +
      '<line class="k-ptr" x1="20" y1="5" x2="20" y2="14"/>',
    redchick:
      '<circle class="k-skirt" cx="20" cy="20" r="11.2"/>' +
      '<path class="k-beak" d="M15.1 14 L18.5 3.9 Q20 2.5 21.5 3.9 L24.9 14 Z"/>' +
      '<circle class="k-body" cx="20" cy="20" r="9.8"/>' +
      '<line class="k-ptr" x1="20" y1="5" x2="20" y2="14"/>',
    zenptr:
      '<circle class="k-skirt" cx="20" cy="20" r="16"/>' +
      '<circle class="k-body" cx="20" cy="20" r="13.4" fill="url(#hbKnobBlack)"/>' +
      '<line class="k-ptr" x1="20" y1="4.6" x2="20" y2="16.2"/>',
    minitrim:
      '<circle class="k-skirt" cx="20" cy="20" r="15.2" fill="url(#hbAlu)"/>' +
      '<circle class="k-body" cx="20" cy="20" r="11.6" fill="url(#hbKnobBlack)"/>' +
      '<path class="k-ptr" d="M20 9.2v11.2"/>',
  };

  const PASTELS = ['#9fe3c9', '#ffb3c7', '#c9b6ff', '#ffe29a', '#a8d8ff'];

  function angle(v) { return KNOB_MIN + Math.max(0, Math.min(1, v)) * (KNOB_MAX - KNOB_MIN); }

  HB.knobSVG = function (style, ticks) {
    return '<svg class="hb-ksvg" width="40" height="40" viewBox="0 0 40 40" aria-hidden="true" focusable="false">' +
      (ticks === false ? '' : '<path class="k-ticks" d="' + TICKS + '"/>') +
      '<g class="kr">' + (KNOB_BODY[style] || KNOB_BODY.mxr) + '</g></svg>';
  };

  HB.setKnobVisual = function (el, v) {
    if (el.classList.contains('hb-fader')) {
      el.style.setProperty('--v', String(Math.max(0, Math.min(1, v))));
    } else {
      const g = el.querySelector('.kr');
      if (g) g.setAttribute('transform', 'rotate(' + angle(v).toFixed(1) + ' 20 20)');
    }
    if (el.hasAttribute('role')) el.setAttribute('aria-valuenow', String(Math.round(v * 100)));
  };

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  HB.esc = esc;

  function sizeFor(layout, i) {
    switch (layout) {
      case 'k1': return 'sz-xl';
      case 'k3tri': return i === 1 ? 'sz-s' : 'sz-l';
      case 'k3row': return 'sz-m';
      case 'k4row': return 'sz-s';
      case 'k5': return 'sz-m5';
      case 'k5row': return 'sz-l';
      case 'amp': return 'sz-amp';
      case 'kfuzz': return i === 1 ? 'sz-xs' : 'sz-l';
      case 'krange': return i === 0 ? 'sz-xl' : 'sz-xs';
      default: return 'sz-m';
    }
  }

  /* Minimal amp-panel pictograms (Tangerine Terror): label text is replaced by an icon;
   * the knob's aria-label and the value pill still name the control. */
  const PICTO = {
    vol: '<path d="M2 4h2.6L8 1.4v7.2L4.6 6H2z"/><path class="p-ln" d="M10 2.6q1.6 2.4 0 4.8M12 1.2q2.8 3.8 0 7.6"/>',
    treble: '<path class="p-ln" d="M1 5l1.5-3 1.5 6 1.5-6 1.5 6 1.5-6 1.5 6 1.5-6 1.5 6 1.5-3"/>',
    mid: '<path class="p-ln" d="M1 5q1.75-4.5 3.5 0t3.5 0 3.5 0 3.5 0"/>',
    bass: '<path class="p-ln" d="M1 5q3.5-5.5 7 0t7 0"/>',
    gain: '<path d="M1 8.6 15 1.4v7.2z"/>',
  };
  function pictoSVG(key) {
    return '<svg class="hb-picto" width="16" height="10" viewBox="0 0 16 10" aria-hidden="true" focusable="false">' + (PICTO[key] || '') + '</svg>';
  }

  function knobHTML(model, i, pos, v, isStatic) {
    const kn = model.knobs[i];
    const style = (model.knobOf && model.knobOf[i]) || model.knobStyle;
    const aria = isStatic ? '' :
      ' role="slider" tabindex="0" aria-label="' + esc(model.name + ' ' + kn.label) +
      '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + Math.round(v * 100) + '"';
    if (style === 'fader') {
      return '<div class="hb-fader" data-ki="' + i + '"' + aria + ' style="--v:' + v + '">' +
        '<span class="hb-ftrack"><i class="hb-fcap"></i></span>' +
        '<span class="hb-klabel">' + esc(kn.short) + '</span></div>';
    }
    const pastel = style === 'pastel' ? ' style="--kc:' + PASTELS[pos % PASTELS.length] + '"' : '';
    return '<div class="hb-knob ks-' + style + ' ' + sizeFor(model.layout, pos) + '" data-ki="' + i + '"' + aria + pastel + '>' +
      HB.knobSVG(style) + (model.picto && model.picto[pos] ?
        '<span class="hb-klabel hb-klabel-picto" title="' + esc(kn.label) + '">' + pictoSVG(model.picto[pos]) + '</span>' :
        '<span class="hb-klabel">' + esc(kn.short) + '</span>') + '</div>';
  }

  const STOMP_SVG =
    '<svg class="hb-fs-svg" width="36" height="36" viewBox="0 0 36 36" aria-hidden="true" focusable="false">' +
    '<polygon class="fs-nut" points="18,2.5 31.4,10.2 31.4,25.8 18,33.5 4.6,25.8 4.6,10.2"/>' +
    '<circle class="fs-ring" cx="18" cy="18" r="11.6"/>' +
    '<circle class="fs-cap" cx="18" cy="18" r="9.4" fill="url(#hbChrome)"/>' +
    '<circle class="fs-shine" cx="15" cy="14.6" r="3.2"/></svg>';

  function footHTML(model, isStatic) {
    const foot = model.foot || [{ label: 'ON', action: 'bypass' }];
    const n = foot.length;
    const tag = isStatic ? 'span' : 'button';
    let html = '<div class="hb-foot n-' + n + '">';
    foot.forEach(function (f, i) {
      const style = f.style || (n > 2 ? 'mini' : 'stomp');
      const attrs = isStatic ? '' :
        ' type="button" data-fs="' + i + '" data-action="' + f.action + '" aria-label="' +
        esc(model.name + ' ' + (f.action === 'bypass' ? 'on/off' : f.label)) + '"' +
        (f.action === 'bypass' ? ' aria-pressed="true"' : '');
      let inner = '';
      if (style === 'boss') inner = '<span class="fs-pad"></span><span class="fs-plate">' + esc(model.plate || model.name) + '</span>';
      else if (style === 'ts') inner = '<span class="fs-pad"></span>';
      else inner = STOMP_SVG;
      const btn = '<' + tag + ' class="hb-fs fs-' + style + '"' + attrs + '>' + inner + '</' + tag + '>';
      if (n > 1) html += '<div class="hb-fsw">' + btn + '<span class="hb-fs-label">' + esc(f.label) + '</span></div>';
      else html += btn;
    });
    return html + '</div>';
  }

  /* Small reel-to-reel spool (Reel Warmth). */
  const REEL_SVG =
    '<svg class="hb-reel" width="20" height="20" viewBox="0 0 20 20" aria-hidden="true" focusable="false">' +
    '<circle class="r-pack" cx="10" cy="10" r="9.6"/><circle class="r-flange" cx="10" cy="10" r="8.2"/>' +
    '<g class="r-spin"><circle class="r-win" cx="10" cy="5.2" r="2.3"/><circle class="r-win" cx="14.16" cy="12.4" r="2.3"/><circle class="r-win" cx="5.84" cy="12.4" r="2.3"/>' +
    '<circle class="r-hub" cx="10" cy="10" r="2"/><path class="r-key" d="M10 8.4v3.2M8.6 10.8l2.8-1.6"/></g></svg>';

  /* Rotary horn (Leslie Spin 122): twin bells on a spinning arm, seen from above. */
  const ROTOR_SVG =
    '<svg class="hb-rotor-svg" width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
    '<circle class="rt-well" cx="12" cy="12" r="11.2"/><g class="rt-spin">' +
    '<path class="rt-horn" d="M12 12 L3.2 8.6 Q2 12 3.2 15.4 Z"/><path class="rt-horn rt-dummy" d="M12 12 L20.8 8.6 Q22 12 20.8 15.4 Z"/>' +
    '<circle class="rt-hub" cx="12" cy="12" r="2.4"/></g></svg>';

  /* Guitar soundhole + three-ring rosette (Acoustic Body). */
  const ROSETTE_SVG =
    '<svg class="hb-rosette-svg" width="30" height="30" viewBox="0 0 40 40" aria-hidden="true" focusable="false">' +
    '<circle class="ro-ring ro-a" cx="20" cy="20" r="19"/><circle class="ro-ring ro-b" cx="20" cy="20" r="16.6"/>' +
    '<circle class="ro-mosaic" cx="20" cy="20" r="15.2"/><circle class="ro-ring ro-c" cx="20" cy="20" r="13.6"/>' +
    '<circle class="ro-hole" cx="20" cy="20" r="12.2"/><path class="ro-strings" d="M17 8v24M19 8v24M21 8v24M23 8v24"/></svg>';

  /* Neural waveform for the NAM Neural Rig OLED (deterministic, drawn once). */
  const NAM_WAVE = (function () {
    let d = 'M0 12';
    for (let x = 1; x <= 120; x++) {
      const t = x / 120;
      const y = 12 - Math.sin(t * 26) * 6.5 * Math.exp(-Math.pow((t - 0.5) * 2.4, 2)) - Math.sin(t * 71 + 1.3) * 2.1 - Math.sin(t * 9) * 1.6;
      d += 'L' + x + ' ' + y.toFixed(2);
    }
    return d;
  })();
  const NAM_SCREEN =
    '<div class="hb-nam-screen" aria-hidden="true">' +
      '<svg class="hb-nam-wave" width="120" height="24" viewBox="0 0 120 24" preserveAspectRatio="none" focusable="false">' +
        '<path class="nw-grid" d="M0 6h120M0 12h120M0 18h120M20 0v24M40 0v24M60 0v24M80 0v24M100 0v24"/>' +
        '<path class="nw-glow" d="' + NAM_WAVE + '"/><path class="nw-line" d="' + NAM_WAVE + '"/></svg>' +
      '<span class="hb-nam-file" data-file="nam"></span><span class="hb-nam-file hb-nam-ir" data-file="ir"></span>' +
    '</div>';

  const DECO = {
    gate: '<div class="hb-deco hb-gate-leds" aria-hidden="true"><span class="g-open"><i></i>OPEN</span><span class="g-clamp"><i></i>CLAMP</span></div>',
    reels: '<div class="hb-deco hb-reels" aria-hidden="true">' + REEL_SVG + '<span class="hb-tape"><i></i></span>' + REEL_SVG + '</div>',
    smile: '<div class="hb-deco hb-smile" aria-hidden="true"><svg width="80" height="16" viewBox="0 0 80 16" preserveAspectRatio="none" focusable="false"><path d="M4 2.5 Q40 22 76 2.5"/></svg></div>',
    lamp: '<div class="hb-deco hb-lamp" aria-hidden="true"><span class="hb-lamp-bezel"><i class="hb-lamp-cell"></i></span><span class="hb-lamp-mode"></span></div>',
    grille: '<div class="hb-deco hb-grille" aria-hidden="true"><span class="hb-grille-badge">REVERB</span></div>',
    rotor: '<div class="hb-deco hb-rotor" aria-hidden="true"><span class="hb-louvers"></span>' + ROTOR_SVG + '<span class="hb-louvers"></span><span class="hb-rotor-speed"></span></div>',
    rosette: '<div class="hb-deco hb-rosette" aria-hidden="true">' + ROSETTE_SVG + '</div>',
  };

  /* Granular micro-LED matrix (Microcosm): 3 x 11 cyan / coral cells with fixed pseudo-random phases. */
  const MATRIX = (function () {
    let h = '<div class="hb-deco hb-matrix" aria-hidden="true"><span class="hb-matrix-grid">', seed = 11;
    for (let i = 0; i < 33; i++) {
      seed = (seed * 9301 + 49297) % 233280;
      h += '<i class="' + ((i * 7 + (i / 11 | 0)) % 3 === 0 ? 'mc' : 'mx') + '" style="--d:' + (seed / 233280).toFixed(3) + '"></i>';
    }
    return h + '</span><span class="hb-matrix-mode"></span></div>';
  })();
  /* 8-bit step sequencer pixels (Arcade Crush). */
  const PIXELS = (function () {
    let h = '<div class="hb-deco hb-pixels" aria-hidden="true">';
    for (let i = 0; i < 8; i++) h += '<i style="--i:' + i + '"></i>';
    return h + '</div>';
  })();
  /* Bass DI drive LED bar (lit segments follow the Drive knob). */
  const LEDBAR = (function () {
    let h = '<div class="hb-ledbar" aria-hidden="true"><span class="hb-ledbar-lbl">DRIVE</span><span class="hb-ledbar-segs">';
    for (let i = 0; i < 12; i++) h += '<i class="' + (i < 8 ? 'lc' : 'la') + '"></i>';
    return h + '</span></div>';
  })();

  /* Chrome bat toggle (EP Tape Preamp): flips between the first two engines. */
  function toggleHTML(model, isStatic) {
    const tag = isStatic ? 'span' : 'button';
    return '<div class="hb-deco hb-tgl"><span class="hb-tgl-l" data-tgl="0"></span><' + tag + ' class="hb-tgl-sw"' + (isStatic ? '' :
      ' type="button" data-action="engine_next" title="Voicing (click to flip)"') + '><i class="hb-tgl-bat"></i></' + tag + '>' +
      '<span class="hb-tgl-l" data-tgl="1"></span></div>';
  }
  /* Illuminated mode pushbuttons (Dimension Rack): each picks an engine directly. */
  function dimButtonsHTML(model, isStatic) {
    const tag = isStatic ? 'span' : 'button';
    return '<div class="hb-deco hb-dimbtns">' + (model.buttons || []).map(function (b, i) {
      return '<' + tag + ' class="hb-dimbtn" data-mode="' + i + '"' + (isStatic ? '' :
        ' type="button" data-action="engine_set" aria-pressed="false" aria-label="' + esc(model.name + ' mode ' + b) + '"') +
        '><i></i><b>' + esc(b) + '</b></' + tag + '>';
    }).join('') + '</div>';
  }
  /* ---- Iteration 5 face parts ---- */
  /* 12AX7 in a window (Butler Tube Drive): heater + plate glow follow the Drive knob (--glow). */
  const TUBE =
    '<div class="hb-deco hb-tube" aria-hidden="true"><span class="hb-tube-win">' +
      '<svg class="hb-tube-svg" width="64" height="22" viewBox="0 0 64 22" preserveAspectRatio="xMidYMid meet" focusable="false">' +
        '<rect class="tb-sock" x="1" y="6" width="6" height="10" rx="1.2"/>' +
        '<path class="tb-glass" d="M7 4.2h46q8.6 0 8.6 6.8T53 17.8H7z"/>' +
        '<rect class="tb-plate" x="15" y="7.2" width="13" height="7.6" rx=".6"/><rect class="tb-plate" x="33" y="7.2" width="13" height="7.6" rx=".6"/>' +
        '<ellipse class="tb-glow" cx="21.5" cy="11" rx="10" ry="5.4"/><ellipse class="tb-glow" cx="39.5" cy="11" rx="10" ry="5.4"/>' +
        '<path class="tb-heater" d="M21.5 9v4M39.5 9v4"/>' +
        '<path class="tb-getter" d="M52 6.6q4.6 1 5 4.4"/>' +
        '<path class="tb-shine" d="M10 6.2h38"/>' +
      '</svg></span><span class="hb-tube-lbl">12AX7</span></div>';

  /* Waveform LEDs (Synth-9): each picks an engine directly; the lit one is the current engine. */
  const WAVE_PATHS = [
    'M1 9 L7 2 V9 L13 2 V9 L19 2 V9',              // saw
    'M1 8.5 H5 V2.5 H10 V8.5 H15 V2.5 H19',          // square
    'M1 5.5 Q4 -1 7 5.5 T13 5.5 T19 5.5',            // sine
    'M1 8.5 L5.5 2.5 L10 8.5 L14.5 2.5 L19 8.5',     // triangle
  ];
  const WAVE_WORDS = [/saw|brass/i, /square|pulse/i, /sine|sub|pad/i, /tri|acid|sweep/i];
  function waveShapes(engines) {
    const used = [], out = [];
    engines.forEach(function (e, i) {
      let w = WAVE_WORDS.findIndex(function (re, j) { return used.indexOf(j) < 0 && re.test(e); });
      if (w < 0) w = [0, 1, 2, 3].find(function (j) { return used.indexOf(j) < 0; });
      if (w == null) w = i % 4;
      used.push(w); out.push(w);
    });
    return out;
  }
  function wavesHTML(model, isStatic) {
    const tag = isStatic ? 'span' : 'button';
    const n = Math.min(4, model.engines.length), shapes = waveShapes(model.engines.slice(0, n));
    let h = '<div class="hb-deco hb-waves">';
    for (let i = 0; i < n; i++) {
      h += '<' + tag + ' class="hb-wave" data-mode="' + i + '"' + (isStatic ? '' :
        ' type="button" data-action="engine_set" aria-pressed="false" aria-label="' + esc(model.name + ' ' + model.engines[i]) + '"') + '>' +
        '<svg width="20" height="11" viewBox="0 0 20 11" aria-hidden="true" focusable="false"><path d="' + WAVE_PATHS[shapes[i]] + '"/></svg></' + tag + '>';
    }
    return h + '</div>';
  }

  /* Tape-head mode selector (Space Echo RE-200): a numbered dial; click = next mode. */
  function dialHTML(model, isStatic) {
    const tag = isStatic ? 'span' : 'button';
    const n = Math.max(1, model.engines.length);
    let nums = '';
    for (let i = 0; i < n; i++) {
      const a = (-120 + (n > 1 ? i * 240 / (n - 1) : 0) - 90) * Math.PI / 180;
      nums += '<circle class="dl-pip" cx="' + (20 + 15.6 * Math.cos(a)).toFixed(2) + '" cy="' + (20 + 15.6 * Math.sin(a)).toFixed(2) + '" r="1.25"/>';
    }
    return '<div class="hb-deco hb-dial"><' + tag + ' class="hb-dial-btn"' + (isStatic ? '' :
      ' type="button" data-action="engine_next" title="Mode selector (click for the next mode)"') + '>' +
      '<svg class="hb-dial-svg" width="40" height="40" viewBox="0 0 40 40" aria-hidden="true" focusable="false">' +
        '<circle class="dl-plate" cx="20" cy="20" r="19"/>' + nums +
        '<circle class="dl-heads" cx="20" cy="20" r="12.6"/>' +
        '<g class="dl-rot"><circle class="dl-knob" cx="20" cy="20" r="10.4" fill="url(#hbKnobBlack)"/><path class="dl-ptr" d="M20 11.2V5.4"/></g>' +
      '</svg></' + tag + '>' +
      '<span class="hb-dial-txt"><span class="hb-dial-lbl">MODE</span><span class="hb-dial-mode"></span></span></div>';
  }

  /* Backlit analog gain-reduction meter (Bus Glue 4000): needle follows the Compress knob. */
  const VU_TICKS = (function () {
    let d = '';
    for (let i = 0; i <= 8; i++) {
      const a = (-48 + i * 12 - 90) * Math.PI / 180, r0 = i % 2 ? 21.2 : 19.6;
      d += 'M' + (30 + r0 * Math.cos(a)).toFixed(2) + ' ' + (29 + r0 * Math.sin(a)).toFixed(2) +
           'L' + (30 + 23.2 * Math.cos(a)).toFixed(2) + ' ' + (29 + 23.2 * Math.sin(a)).toFixed(2);
    }
    return d;
  })();
  const VU =
    '<div class="hb-deco hb-vu" aria-hidden="true"><span class="hb-vu-face">' +
      '<svg class="hb-vu-svg" width="60" height="30" viewBox="0 0 60 30" preserveAspectRatio="xMidYMid meet" focusable="false">' +
        '<path class="vu-arc" d="M12.6 13.6 A23.2 23.2 0 0 1 47.4 13.6"/>' +
        '<path class="vu-red" d="M8.3 19.9 A23.2 23.2 0 0 1 12.6 13.6"/>' +
        '<path class="vu-ticks" d="' + VU_TICKS + '"/>' +
        '<text class="vu-txt" x="30" y="21.5">GR</text>' +
        '<g class="vu-needle"><path d="M30 29 V6.4"/></g><circle class="vu-pivot" cx="30" cy="29" r="2.4"/>' +
      '</svg></span></div>';

  /* ---- Iteration 6 face parts ---- */
  /* Twin status LEDs (King of Tone): OD follows bypass, BOOST follows the odd (boosted) engines. */
  /* Dual OD / BOOST pedals: the BOOST LED follows the mode's name (works for the DSP's modes and the
   * fallback ones), and the BOOST stomp flips between the first plain mode and the stacked/boost mode. */
  HB.isBoostEngine = function (m, e) { return /boost|stack/i.test((m.engines || [])[e] || ''); };
  HB.boostToggle = function (m, e) {
    const en = m.engines || [], isB = function (s) { return /boost|stack/i.test(s); };
    let on = en.findIndex(function (s) { return /stack|\+\s*boost/i.test(s); });
    if (on < 0) on = en.findIndex(isB);
    const off = en.findIndex(function (s) { return !isB(s); });
    return HB.isBoostEngine(m, e) ? Math.max(0, off) : (on < 0 ? (e + 1) % Math.max(1, en.length) : on);
  };
  const DUOLED = '<div class="hb-deco hb-duoled" aria-hidden="true"><span class="dl-od"><i></i>OD</span><span class="dl-bst"><i></i>BOOST</span></div>';
  /* 8 sequencer step LEDs (Seek-Wah): a lit step walks across at the Speed knob's rate (--rate). */
  const STEPS = (function () {
    let h = '<div class="hb-deco hb-steps" aria-hidden="true"><span class="hb-steps-row">';
    for (let i = 0; i < 8; i++) h += '<i style="--i:' + i + '"></i>';
    return h + '</span><span class="hb-steps-lbl">STEP</span></div>';
  })();
  /* Ice window (SuperEgo): snowflake + FREEZE text, lit while the hold footswitch is latched. */
  const FROST =
    '<div class="hb-deco hb-frost" aria-hidden="true"><span class="hb-frost-win">' +
      '<svg class="hb-frost-svg" width="14" height="14" viewBox="0 0 14 14" focusable="false"><path d="M7 1v12M1.8 4l10.4 6M1.8 10l10.4-6M5.6 1.8 7 3.2l1.4-1.4M5.6 12.2 7 10.8l1.4 1.4"/></svg>' +
      '<span class="hb-frost-txt">FREEZE</span></span></div>';
  /* Dual speaker cones (Cab Studio grille). */
  const CONE =
    '<svg class="hb-cone" width="40" height="40" viewBox="0 0 40 40" aria-hidden="true" focusable="false">' +
      '<circle class="cn-ring" cx="20" cy="20" r="19.2"/><circle class="cn-surr" cx="20" cy="20" r="17"/>' +
      '<circle class="cn-cone" cx="20" cy="20" r="14.6" fill="url(#hbCone)"/>' +
      '<path class="cn-rib" d="M20 5.6v7M20 27.4v7M5.6 20h7M27.4 20h7M9.8 9.8l5 5M25.2 25.2l5 5M30.2 9.8l-5 5M14.8 25.2l-5 5"/>' +
      '<circle class="cn-dust" cx="20" cy="20" r="5.4"/><circle class="cn-shine" cx="18.2" cy="18" r="1.8"/></svg>';

  /* ---- Iteration 7 face parts ---- */
  /* Brush-circle (Zen Drive). */
  const ENSO =
    '<div class="hb-deco hb-enso" aria-hidden="true"><svg class="hb-enso-svg" width="54" height="22" viewBox="0 0 54 22" focusable="false">' +
      '<path d="M8 13c1.5-6 12-9 22-6 7 2.2 12 7 8 11-5 5-18 4-24-1 1.6-2.4 7-4 13-3.2"/></svg></div>';
  /* Yellow envelope peak (Q-Tron). Brightness follows --glow. */
  const PEAK =
    '<div class="hb-deco hb-peak" aria-hidden="true"><span class="hb-peak-led"><i></i></span><span class="hb-peak-lbl">PEAK</span></div>';
  /* Sliding tape head (Echoplex). --slide 0..1 moves the head along the track. */
  const TAPEHD =
    '<div class="hb-deco hb-tapehd" aria-hidden="true"><span class="hb-tapehd-well"><i class="hb-tapehd-tape"></i><i class="hb-tapehd-head"></i></span></div>';
  /* Amber mechanical damper (Studio Plate). --slide moves the felt along the scale. */
  const DAMPER =
    '<div class="hb-deco hb-damper" aria-hidden="true"><span class="hb-damp-face"><i class="hb-damp-glow"></i><i class="hb-damp-ticks"></i><i class="hb-damp-needle"></i></span><span class="hb-damp-lbl">DAMPER</span></div>';
  /* Dual channel status LEDs (Uber-Gain). */
  const CHLEDS =
    '<div class="hb-chleds" aria-hidden="true"><span class="ch-red"><i></i>RED</span><span class="ch-blue"><i></i>BLUE</span></div>';
  function ampCrest(model) {
    return '<span class="hb-amp-crest" aria-hidden="true"><b>' + esc(model.crest || '') + '</b></span>';
  }

  function faceDeco(model, isStatic) {
    switch (model.deco) {
      case 'duoled': return DUOLED;
      case 'steps': return STEPS;
      case 'frost': return FROST;
      case 'tube': return TUBE;
      case 'waves': return wavesHTML(model, isStatic);
      case 'dial': return dialHTML(model, isStatic);
      case 'vu': return VU;
      case 'seg7': return seg7HTML(model, isStatic);
      case 'toggle': return toggleHTML(model, isStatic);
      case 'dimbtns': return dimButtonsHTML(model, isStatic);
      case 'matrix': return MATRIX;
      case 'pixels': return PIXELS;
      case 'enso': return ENSO;
      case 'peak': return PEAK;
      case 'tapehd': return TAPEHD;
      case 'damper': return DAMPER;
      default: return DECO[model.deco] || '';
    }
  }

  /* Whammy-style 7-segment interval readout: a button on live pedals (click = next interval). */
  function seg7HTML(model, isStatic) {
    const tag = isStatic ? 'span' : 'button';
    return '<div class="hb-deco hb-seg7-wrap"><' + tag + ' class="hb-seg7"' + (isStatic ? '' :
      ' type="button" data-action="engine_next" title="Interval (click for the next one)"') +
      '><span class="hb-seg7-ghost" aria-hidden="true">8888888</span><span class="hb-seg7-val"></span></' + tag + '></div>';
  }

  /* Short, display-safe interval text for the 7-segment badge (max 7 characters). */
  HB.segText = function (name) {
    let t = String(name || '').toUpperCase()
      .replace(/OCTAVES?/g, 'OCT').replace(/FIFTH/g, '5TH').replace(/FOURTH/g, '4TH').replace(/THIRD/g, '3RD')
      .replace(/\bUP\b|\bDOWN\b|\bHARMONY\b|\bSHIFT\b|\bINTERVAL\b/g, '').replace(/[^A-Z0-9+\- ]/g, '').replace(/\s+/g, ' ').trim();
    if (t.length > 7) t = t.replace(/ /g, '');
    return t.slice(0, 7) || '--';
  };

  /* Short tape-head mode text for the Space Echo dial (max 9 characters). */
  HB.dialText = function (name) {
    let t = String(name || '').toUpperCase().replace(/\s*\+\s*/g, '+').replace(/\bHEADS?\s*/g, 'H')
      .replace(/\bREVERB\b|\bVERB\b/g, 'RV').replace(/\bSPRING\b/g, 'SPR').replace(/\bOSCILLATE\b/g, 'OSC').replace(/\bONLY\b/g, '').replace(/\s+/g, ' ').trim();
    if (t.length > 9) t = t.replace(/ /g, '');
    return t.slice(0, 9) || '--';
  };

  /* Middle-ellipsis for file names so badges never clip (full name goes in the title). */
  HB.shortFile = function (name, max) {
    max = max || 26;
    name = String(name || '');
    if (name.length <= max) return name;
    const keep = max - 1, head = Math.ceil(keep * 0.6), tail = keep - head;
    return name.slice(0, head) + '\u2026' + name.slice(name.length - tail);
  };

  /* Live extras that follow slot state: deco animation rate, rotor speed,
   * 7-segment interval, vibe mode, NAM file names. Safe on static thumbs. */
  HB.syncPedalExtras = function (el, slot) {
    const model = HB.PEDAL_BY_ID[slot.model];
    if (!model || !el) return;
    const k = function (i) { return slot.k && slot.k[i] != null ? slot.k[i] : (model.knobs[i] ? model.knobs[i].def : 0); };
    if (model.rate) {
      const r = model.rate, v = Math.max(0, Math.min(1, k(r.ki)));
      const period = model.id === 'rotary_cab' ? (v >= 0.5 ? r.fast : r.slow) : r.slow * Math.pow(r.fast / r.slow, v);
      el.style.setProperty('--rate', period.toFixed(3) + 's');
    }
    if (model.pulse) {
      const r = model.pulse, v = Math.max(0, Math.min(1, k(r.ki)));
      el.style.setProperty('--pulse', (r.slow * Math.pow(r.fast / r.slow, v)).toFixed(3) + 's');
      el.classList.add('has-pulse');
    }
    if (model.glow != null && model.knobs[model.glow]) el.style.setProperty('--glow', Math.max(0, Math.min(1, k(model.glow))).toFixed(3));
    if (model.slide != null) el.style.setProperty('--slide', Math.max(0, Math.min(1, k(model.slide))).toFixed(3));
    const eng = model.engines[slot.engine | 0] || model.engines[0] || '';
    if (model.deco === 'waves') {
      el.querySelectorAll('.hb-wave').forEach(function (b) {
        const on = +b.dataset.mode === (slot.engine | 0);
        b.classList.toggle('is-sel', on);
        if (b.tagName === 'BUTTON') { b.setAttribute('aria-pressed', String(on)); b.title = model.engines[+b.dataset.mode] || ''; }
      });
    }
    if (model.deco === 'dial') {
      const n = Math.max(1, model.engines.length), e = Math.min(n - 1, slot.engine | 0);
      const rot = el.querySelector('.dl-rot');
      if (rot) rot.setAttribute('transform', 'rotate(' + (-120 + (n > 1 ? e * 240 / (n - 1) : 0)).toFixed(1) + ' 20 20)');
      const m = el.querySelector('.hb-dial-mode');
      if (m) { m.textContent = HB.dialText(eng); }
      const b = el.querySelector('.hb-dial-btn');
      if (b && b.tagName === 'BUTTON') b.setAttribute('aria-label', model.name + ' mode ' + eng + ' (click for the next mode)');
    }
    if (model.deco === 'vu') {
      /* Rest at 0 dB GR on the right (+48°), swing left as the squeeze goes up. Not a measurement. */
      let v = Math.max(0, Math.min(1, k(model.glow | 0)));
      if (model.vuInvert) v = 1 - v;
      el.style.setProperty('--vu', (48 - v * 88).toFixed(1) + 'deg');
    }
    if (model.deco === 'rotor') {
      const fast = k(model.rate.ki) >= 0.5;
      el.classList.toggle('is-fast', fast);
      const sp = el.querySelector('.hb-rotor-speed');
      if (sp) sp.textContent = fast ? 'FAST' : 'SLOW';
    }
    if (model.deco === 'seg7') {
      const v = el.querySelector('.hb-seg7-val'), b = el.querySelector('.hb-seg7');
      if (v) v.textContent = HB.segText(eng);
      if (b && b.tagName === 'BUTTON') b.setAttribute('aria-label', model.name + ' interval ' + eng + ' (click for the next interval)');
    }
    if (model.deco === 'lamp') {
      const m = el.querySelector('.hb-lamp-mode');
      if (m) { let t = String(eng).toUpperCase(); if (t.length > 9) t = t.split(/\s+/).pop(); m.textContent = t.slice(0, 9); }
    }
    if (model.deco === 'toggle') {
      const alt = (slot.engine | 0) % 2 === 1;
      el.classList.toggle('is-alt', alt);
      el.querySelectorAll('.hb-tgl-l').forEach(function (l) {
        const n = (model.tgl && model.tgl[+l.dataset.tgl]) || model.engines[+l.dataset.tgl] || '';
        l.textContent = model.tgl ? n : String(n).split(/\s+/).pop().toUpperCase().slice(0, 7);
        l.classList.toggle('is-sel', +l.dataset.tgl === (alt ? 1 : 0));
      });
      const b = el.querySelector('.hb-tgl-sw');
      if (b && b.tagName === 'BUTTON') b.setAttribute('aria-label', model.name + ' voicing ' + eng + ' (click to flip)');
    }
    if (model.deco === 'dimbtns') {
      el.querySelectorAll('.hb-dimbtn').forEach(function (b) {
        const on = +b.dataset.mode === (slot.engine | 0);
        b.classList.toggle('is-sel', on);
        if (b.tagName === 'BUTTON') { b.setAttribute('aria-pressed', String(on)); b.title = model.engines[+b.dataset.mode] || ''; }
      });
    }
    if (model.deco === 'matrix') {
      const m = el.querySelector('.hb-matrix-mode');
      if (m) m.textContent = String(eng).split(/\s+/)[0].toUpperCase().slice(0, 8);
    }
    if (model.deco === 'ledbar') {
      const v = Math.max(0, Math.min(1, k(model.meter | 0))), n = Math.round(v * 12);
      el.querySelectorAll('.hb-ledbar-segs i').forEach(function (s, i) { s.classList.toggle('on', i < n); });
    }
    if (model.deco === 'duoled') {
      const bst = HB.isBoostEngine(model, slot.engine | 0);
      el.classList.toggle('is-alt', bst);
      const b = el.querySelector('.hb-fs[data-action="engine_next"]');
      if (b && b.tagName === 'BUTTON') { b.setAttribute('aria-label', model.name + ' boost: ' + eng + ' (click to switch)'); b.setAttribute('aria-pressed', String(bst)); }
    }
    if (model.deco === 'cabs') {
      const f = el.querySelector('.hb-ir-badge'), name = (slot.files || {}).ir;
      if (f) {
        const base = name ? String(name).replace(/^.*[\\/]/, '').replace(/\.(wav|aiff?)$/i, '') : '';
        f.querySelector('.hb-ir-name').textContent = base ? HB.shortFile(base.toUpperCase(), 14) : 'BUILT-IN CABS';
        f.title = name || 'No IR loaded: built-in cabinet (load a .wav IR in the Mod-Shop)';
        f.classList.toggle('is-loaded', !!base);
      }
    }
    /* Odd engines are the blue channel (Ch4 Mega, Clean Glass). A "blue" engine name still counts. */
    if (model.deco === 'chleds') el.classList.toggle('is-blue', /blue/i.test(eng) || ((slot.engine | 0) % 2) === 1);
    if (model.deco === 'nam') {
      const files = slot.files || {};
      el.querySelectorAll('.hb-nam-file').forEach(function (f) {
        const kind = f.dataset.file, name = files[kind];
        const base = name ? String(name).replace(/^.*[\\/]/, '').replace(/\.(nam|wav|aiff?)$/i, '') : '';
        f.textContent = (kind === 'nam' ? 'NAM ' : 'IR ') + (base ? HB.shortFile(base.toUpperCase(), 12) : (kind === 'nam' ? 'BUILT-IN' : 'BUILT-IN CAB'));
        f.title = name || '';
        f.classList.toggle('is-loaded', !!base);
      });
    }
  };

  const WRENCH_SVG =
    '<svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">' +
    '<path d="M8.6 1.2a2.8 2.8 0 0 0-3.3 3.6L1.4 8.7a1.1 1.1 0 0 0 1.6 1.6l3.9-3.9a2.8 2.8 0 0 0 3.6-3.3L8.9 4.7 7.6 4.4 7.3 3.1z" fill="currentColor"/></svg>';

  /**
   * Build a pedal element.
   * slot: {id, model, k:[], bypass, solo, engine}; opts.static → vault preview.
   */
  HB.renderPedal = function (slot, opts) {
    opts = opts || {};
    const model = HB.PEDAL_BY_ID[slot.model];
    const isStatic = !!opts.static;
    const el = document.createElement('div');
    el.className = 'hb-pedal pd-' + model.id + (slot.bypass ? '' : ' is-on') + (isStatic ? ' is-static' : '');
    el.style.setProperty('--w', String(model.units));
    el.style.setProperty('--led', model.led);
    el.dataset.pedal = model.id;
    if (!isStatic) {
      el.dataset.slot = String(slot.id);
      el.setAttribute('aria-label', model.name + ' pedal');
    }
    let knobs = '';
    model.face.forEach(function (i, pos) {
      const v = slot.k && slot.k[i] != null ? slot.k[i] : model.knobs[i].def;
      knobs += knobHTML(model, i, pos, v, isStatic);
    });
    const wrench = isStatic ? '<span class="hb-top-spacer"></span>' :
      '<button class="hb-wrench" type="button" aria-label="Open ' + esc(model.name) + ' Mod-Shop" title="Mod-Shop (right-click)">' + WRENCH_SVG + '</button>';
    if (model.kind === 'amp') {
      el.classList.add('is-amp');
      const tag = isStatic ? 'span' : 'button';
      const tgl = '<' + tag + ' class="hb-fs fs-toggle"' + (isStatic ? '' :
        ' type="button" data-action="bypass" aria-label="' + esc(model.name) + ' power" aria-pressed="' + !slot.bypass + '" title="Power / bypass"') +
        '><i class="tg-bat"></i></' + tag + '>';
      el.innerHTML =
        '<div class="hb-enc hb-amp">' +
          '<div class="hb-amp-top"><span class="hb-top-spacer"></span><span class="hb-amp-handle" aria-hidden="true"></span>' + wrench + '</div>' +
          '<div class="hb-amp-panel">' +
            '<span class="hb-amp-jacks" aria-hidden="true"><i></i><i></i></span>' +
            '<div class="hb-knobs lay-amp">' + knobs + '</div>' +
            '<span class="hb-amp-pwr"><span class="hb-led hb-jewel"><i></i></span>' + tgl + '</span>' +
          '</div>' +
          (model.deco === 'cabs' ?
            '<div class="hb-amp-grille hb-cabs">' + CONE +
              '<div class="hb-silk"><span class="hb-name">' + esc(model.name) + '</span><span class="hb-sub">' + esc(model.sub) + '</span>' +
              '<span class="hb-ir-badge" data-file="ir"><b>.WAV</b><span class="hb-ir-name"></span></span></div>' + CONE + '</div>' :
          '<div class="hb-amp-grille' + (model.deco === 'chleds' ? ' hb-ch-grille' : '') + '"><div class="hb-silk"><span class="hb-name">' + esc(model.name) + '</span><span class="hb-sub">' + esc(model.sub) + '</span></div>' +
            (model.deco === 'nam' ? NAM_SCREEN : model.deco === 'ledbar' ? LEDBAR : model.deco === 'chleds' ? CHLEDS : model.deco === 'badge' ? ampCrest(model) : '') + '</div>') +
        '</div>';
    } else {
    el.innerHTML =
      '<div class="hb-enc">' +
        '<div class="hb-top"><span class="hb-top-spacer"></span><span class="hb-led"><i></i></span>' + wrench + '</div>' +
        '<div class="hb-knobs lay-' + model.layout + '">' + knobs + '</div>' +
        faceDeco(model, isStatic) +
        '<div class="hb-silk"><span class="hb-name">' + esc(model.name) + '</span><span class="hb-sub">' + esc(model.sub) + '</span></div>' +
        footHTML(model, isStatic) +
      '</div>';
    }
    el.querySelectorAll('.hb-knob,.hb-fader').forEach(function (kEl) {
      const i = +kEl.dataset.ki;
      HB.setKnobVisual(kEl, slot.k && slot.k[i] != null ? slot.k[i] : model.knobs[i].def);
    });
    HB.syncPedalExtras(el, slot);
    return el;
  };
})();
