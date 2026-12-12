/* HypnoMix · 22-Node Verlet Physics Braided Patch Cables & 50-Step History (window.HX.modularCables)
 * Zero external dependencies; works in browsers (Canvas 2D) and Node.js VM tests.
 * Strict CSP-safe implementation: Canvas 2D + DOM listeners only. */
(function () {
  'use strict';

  const root = typeof window !== 'undefined' ? window : globalThis;
  const HX = (root.HX = root.HX || {});

  const NODES_PER_CABLE = 22;
  const MAX_HISTORY = 50;
  const SIGNAL_COLORS = {
    audio: '#f59e0b',
    cv: '#22d3ee',
    gate: '#4ade80',
  };

  function clamp(v, lo, hi) {
    const n = Number(v);
    if (!Number.isFinite(n)) return lo;
    return n < lo ? lo : n > hi ? hi : n;
  }

  function clone(val) {
    if (val === null || val === undefined || typeof val !== 'object') return val;
    return JSON.parse(JSON.stringify(val));
  }

  function hexToRgba(hex, alpha) {
    const clean = String(hex || '#f59e0b').replace('#', '');
    const full = clean.length === 3
      ? clean[0] + clean[0] + clean[1] + clean[1] + clean[2] + clean[2]
      : clean.padEnd(6, '0').slice(0, 6);
    const r = parseInt(full.slice(0, 2), 16) || 245;
    const g = parseInt(full.slice(2, 4), 16) || 158;
    const b = parseInt(full.slice(4, 6), 16) || 11;
    return 'rgba(' + r + ',' + g + ',' + b + ',' + clamp(alpha, 0, 1).toFixed(3) + ')';
  }

  /* ── 22-Node Verlet Physics ── */
  function createVerletCable(x1, y1, x2, y2, opts) {
    const o = opts && typeof opts === 'object' ? opts : {};
    const sx = Number.isFinite(Number(x1)) ? Number(x1) : 0;
    const sy = Number.isFinite(Number(y1)) ? Number(y1) : 0;
    const ex = Number.isFinite(Number(x2)) ? Number(x2) : sx;
    const ey = Number.isFinite(Number(y2)) ? Number(y2) : sy;
    const slack = clamp(o.slack !== undefined ? o.slack : 1.16, 1.0, 2.0);
    const damping = clamp(o.damping !== undefined ? o.damping : 0.94, 0.5, 0.999);
    const dist = Math.hypot(ex - sx, ey - sy);
    const totalLen = Math.max(dist * slack, dist + 28);
    const segLen = totalLen / (NODES_PER_CABLE - 1);
    const initialSag = Math.min(72, Math.max(10, dist * 0.14 + 10));

    const nodes = new Array(NODES_PER_CABLE);
    for (let i = 0; i < NODES_PER_CABLE; i++) {
      const t = i / (NODES_PER_CABLE - 1);
      const sag = 4 * t * (1 - t) * initialSag * 0.25;
      const nx = sx + (ex - sx) * t;
      const ny = sy + (ey - sy) * t + sag;
      nodes[i] = {
        x: nx,
        y: ny,
        oldX: nx,
        oldY: ny,
        pinned: i === 0 || i === NODES_PER_CABLE - 1,
      };
    }

    const sigType = o.type === 'cv' || o.type === 'gate' ? o.type : 'audio';
    return {
      id: o.id ? String(o.id) : '',
      from: o.from ? String(o.from) : '',
      to: o.to ? String(o.to) : '',
      type: sigType,
      color: o.color || SIGNAL_COLORS[sigType],
      x1: sx,
      y1: sy,
      x2: ex,
      y2: ey,
      slack,
      damping,
      segLen,
      nodes,
    };
  }

  function updateCableEndpoints(cable, x1, y1, x2, y2, slackOverride) {
    if (!cable || !Array.isArray(cable.nodes) || cable.nodes.length !== NODES_PER_CABLE) return cable;
    cable.x1 = Number.isFinite(Number(x1)) ? Number(x1) : cable.x1;
    cable.y1 = Number.isFinite(Number(y1)) ? Number(y1) : cable.y1;
    cable.x2 = Number.isFinite(Number(x2)) ? Number(x2) : cable.x2;
    cable.y2 = Number.isFinite(Number(y2)) ? Number(y2) : cable.y2;
    if (slackOverride !== undefined) cable.slack = clamp(slackOverride, 1.0, 2.0);
    const dist = Math.hypot(cable.x2 - cable.x1, cable.y2 - cable.y1);
    const totalLen = Math.max(dist * cable.slack, dist + 28);
    cable.segLen = totalLen / (NODES_PER_CABLE - 1);

    const n0 = cable.nodes[0];
    const nLast = cable.nodes[NODES_PER_CABLE - 1];
    const jump = Math.max(
      Math.hypot(cable.x1 - n0.x, cable.y1 - n0.y),
      Math.hypot(cable.x2 - nLast.x, cable.y2 - nLast.y)
    );
    n0.x = n0.oldX = cable.x1;
    n0.y = n0.oldY = cable.y1;
    n0.pinned = true;
    nLast.x = nLast.oldX = cable.x2;
    nLast.y = nLast.oldY = cable.y2;
    nLast.pinned = true;
    if (jump > 24) {
      const sag = Math.min(140, Math.max(24, dist * (cable.slack - 1) * 1.45 + 22));
      for (let i = 1; i < NODES_PER_CABLE - 1; i++) {
        const t = i / (NODES_PER_CABLE - 1);
        const nx = cable.x1 + (cable.x2 - cable.x1) * t;
        const ny = cable.y1 + (cable.y2 - cable.y1) * t + Math.sin(Math.PI * t) * sag;
        cable.nodes[i].x = cable.nodes[i].oldX = nx;
        cable.nodes[i].y = cable.nodes[i].oldY = ny;
      }
    }
    return cable;
  }

  function stepVerletCable(cable, dt, gravity, iterations) {
    if (!cable || !Array.isArray(cable.nodes) || cable.nodes.length !== NODES_PER_CABLE) return cable;
    const nodes = cable.nodes;
    const stepDt = clamp(dt !== undefined ? dt : 1 / 60, 0.001, 0.05);
    const g = Number.isFinite(Number(gravity)) ? Number(gravity) : 980;
    const iters = Math.max(1, Math.min(32, Math.round(iterations !== undefined ? iterations : 10)));
    const damp = clamp(cable.damping !== undefined ? cable.damping : 0.94, 0.5, 0.999);
    const gTerm = g * stepDt * stepDt;

    nodes[0].x = nodes[0].oldX = cable.x1;
    nodes[0].y = nodes[0].oldY = cable.y1;
    nodes[NODES_PER_CABLE - 1].x = nodes[NODES_PER_CABLE - 1].oldX = cable.x2;
    nodes[NODES_PER_CABLE - 1].y = nodes[NODES_PER_CABLE - 1].oldY = cable.y2;

    for (let i = 1; i < NODES_PER_CABLE - 1; i++) {
      const n = nodes[i];
      if (!Number.isFinite(n.x) || !Number.isFinite(n.y) || !Number.isFinite(n.oldX) || !Number.isFinite(n.oldY)) {
        const t = i / (NODES_PER_CABLE - 1);
        n.x = n.oldX = cable.x1 + (cable.x2 - cable.x1) * t;
        n.y = n.oldY = cable.y1 + (cable.y2 - cable.y1) * t;
      }
      const vx = (n.x - n.oldX) * damp;
      const vy = (n.y - n.oldY) * damp;
      n.oldX = n.x;
      n.oldY = n.y;
      n.x += vx;
      n.y += vy + gTerm;
    }

    const segLen = Number.isFinite(cable.segLen) && cable.segLen > 0 ? cable.segLen : 12;
    for (let it = 0; it < iters; it++) {
      for (let i = 0; i < NODES_PER_CABLE - 1; i++) {
        const a = nodes[i];
        const b = nodes[i + 1];
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const dist = Math.hypot(dx, dy);
        if (dist < 1e-6) continue;
        const diff = (dist - segLen) / dist;
        const ox = dx * diff;
        const oy = dy * diff;
        const pinA = i === 0 || a.pinned;
        const pinB = i + 1 === NODES_PER_CABLE - 1 || b.pinned;
        if (!pinA && !pinB) {
          a.x += ox * 0.5;
          a.y += oy * 0.5;
          b.x -= ox * 0.5;
          b.y -= oy * 0.5;
        } else if (pinA && !pinB) {
          b.x -= ox;
          b.y -= oy;
        } else if (!pinA && pinB) {
          a.x += ox;
          a.y += oy;
        }
      }
      nodes[0].x = cable.x1;
      nodes[0].y = cable.y1;
      nodes[NODES_PER_CABLE - 1].x = cable.x2;
      nodes[NODES_PER_CABLE - 1].y = cable.y2;
    }
    return cable;
  }

  function pointToSegDist(px, py, ax, ay, bx, by) {
    const dx = bx - ax;
    const dy = by - ay;
    const lenSq = dx * dx + dy * dy;
    if (lenSq <= 1e-8) return Math.hypot(px - ax, py - ay);
    const t = clamp(((px - ax) * dx + (py - ay) * dy) / lenSq, 0, 1);
    const cx = ax + dx * t;
    const cy = ay + dy * t;
    return Math.hypot(px - cx, py - cy);
  }

  function nearestCableAt(cables, x, y, hitRadius) {
    if (!Array.isArray(cables) || cables.length === 0) return null;
    const px = Number(x);
    const py = Number(y);
    if (!Number.isFinite(px) || !Number.isFinite(py)) return null;
    const radius = Number.isFinite(Number(hitRadius)) ? Number(hitRadius) : 14;
    let bestCable = null;
    let bestDist = Infinity;

    for (let i = 0; i < cables.length; i++) {
      const c = cables[i];
      if (!c) continue;
      const nodes = Array.isArray(c.nodes) ? c.nodes : (c.physics && Array.isArray(c.physics.nodes) ? c.physics.nodes : null);
      if (!nodes || nodes.length < 2) continue;
      for (let j = 0; j < nodes.length - 1; j++) {
        const d = pointToSegDist(px, py, nodes[j].x, nodes[j].y, nodes[j + 1].x, nodes[j + 1].y);
        if (d < bestDist) {
          bestDist = d;
          bestCable = c;
        }
      }
    }
    return bestDist <= radius ? bestCable : null;
  }

  /* ── 50-Step Undo/Redo History ── */
  function createHistory(maxSteps) {
    const cap = Math.max(1, Math.min(MAX_HISTORY, Math.round(maxSteps || MAX_HISTORY)));
    let entries = [];
    let cursor = -1;

    function push(snap, label) {
      if (cursor < entries.length - 1) {
        entries = entries.slice(0, cursor + 1);
      }
      entries.push({
        snapshot: clone(snap),
        label: label ? String(label) : '',
      });
      if (entries.length > cap) {
        entries.splice(0, entries.length - cap);
      }
      cursor = entries.length - 1;
      return entries.length;
    }

    function canUndo() {
      return cursor > 0;
    }

    function canRedo() {
      return cursor >= 0 && cursor < entries.length - 1;
    }

    function undo() {
      if (!canUndo()) return null;
      cursor -= 1;
      return clone(entries[cursor].snapshot);
    }

    function redo() {
      if (!canRedo()) return null;
      cursor += 1;
      return clone(entries[cursor].snapshot);
    }

    function clear() {
      entries = [];
      cursor = -1;
    }

    function peek() {
      if (cursor < 0 || cursor >= entries.length) return null;
      return clone(entries[cursor].snapshot);
    }

    return {
      push,
      undo,
      redo,
      canUndo,
      canRedo,
      size: () => entries.length,
      index: () => cursor,
      clear,
      peek,
    };
  }

  /* ── Braided Canvas Cable Rendering ── */
  function traceSmoothSpline(ctx, nodes) {
    ctx.beginPath();
    ctx.moveTo(nodes[0].x, nodes[0].y);
    for (let i = 1; i < nodes.length - 1; i++) {
      const mx = (nodes[i].x + nodes[i + 1].x) * 0.5;
      const my = (nodes[i].y + nodes[i + 1].y) * 0.5;
      ctx.quadraticCurveTo(nodes[i].x, nodes[i].y, mx, my);
    }
    const last = nodes[nodes.length - 1];
    ctx.lineTo(last.x, last.y);
  }

  function drawPlugBoot(ctx, tip, neighbor, color) {
    const angle = Math.atan2(neighbor.y - tip.y, neighbor.x - tip.x);
    ctx.save();
    ctx.translate(tip.x, tip.y);
    ctx.rotate(angle);
    /* 3.5mm jack hex ring */
    ctx.fillStyle = '#0f172a';
    ctx.beginPath();
    ctx.arc(0, 0, 6.2, 0, Math.PI * 2);
    ctx.fill();
    /* Colored collar + knurled aluminum barrel */
    ctx.fillStyle = color;
    ctx.fillRect(2, -3.6, 5, 7.2);
    ctx.fillStyle = '#cbd5e1';
    ctx.fillRect(7, -3.1, 6, 6.2);
    ctx.fillStyle = '#475569';
    ctx.fillRect(13, -2.5, 4, 5.0);
    ctx.restore();
  }

  function drawBraidedCable(ctx, cable, opacity, signalLevel, phaseTime) {
    const nodes = cable.nodes;
    if (!nodes || nodes.length < 2) return;
    const baseColor = cable.color || SIGNAL_COLORS[cable.type] || SIGNAL_COLORS.audio;
    const alpha = clamp(opacity, 0, 1);

    ctx.save();
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';

    /* 1. Soft drop shadow */
    ctx.save();
    ctx.translate(2.5, 5.5);
    traceSmoothSpline(ctx, nodes);
    ctx.strokeStyle = 'rgba(0, 0, 0, ' + (0.42 * alpha).toFixed(3) + ')';
    ctx.lineWidth = 7.5;
    ctx.stroke();
    ctx.restore();

    /* 2. Dark outer sheath */
    traceSmoothSpline(ctx, nodes);
    ctx.strokeStyle = 'rgba(15, 23, 42, ' + (0.9 * alpha).toFixed(3) + ')';
    ctx.lineWidth = 6.8;
    ctx.stroke();

    /* 3. Main colored braided core */
    traceSmoothSpline(ctx, nodes);
    ctx.strokeStyle = hexToRgba(baseColor, alpha);
    ctx.lineWidth = 4.8;
    ctx.stroke();

    /* 4. Woven diagonal braid texture (cross-hatched strands) */
    ctx.save();
    traceSmoothSpline(ctx, nodes);
    ctx.strokeStyle = 'rgba(10, 14, 22, ' + (0.42 * alpha).toFixed(3) + ')';
    ctx.lineWidth = 4.6;
    if (typeof ctx.setLineDash === 'function') ctx.setLineDash([4, 5]);
    ctx.lineDashOffset = 0;
    ctx.stroke();

    traceSmoothSpline(ctx, nodes);
    ctx.strokeStyle = 'rgba(255, 255, 255, ' + (0.24 * alpha).toFixed(3) + ')';
    ctx.lineWidth = 2.0;
    if (typeof ctx.setLineDash === 'function') ctx.setLineDash([2, 7]);
    ctx.lineDashOffset = 3;
    ctx.stroke();
    if (typeof ctx.setLineDash === 'function') ctx.setLineDash([]);
    ctx.restore();

    /* 5. Top specular sheen */
    ctx.save();
    ctx.translate(0, -1.1);
    traceSmoothSpline(ctx, nodes);
    ctx.strokeStyle = 'rgba(255, 255, 255, ' + (0.22 * alpha).toFixed(3) + ')';
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.restore();

    /* 6. Live glowing signal-flow pulse */
    const sig = clamp(signalLevel || 0, 0, 1);
    if (sig > 0.015) {
      ctx.save();
      traceSmoothSpline(ctx, nodes);
      ctx.strokeStyle = hexToRgba(baseColor, Math.min(0.95, (0.28 + sig * 0.65) * alpha));
      ctx.lineWidth = 3.2 + sig * 2.2;
      if (typeof ctx.setLineDash === 'function') ctx.setLineDash([12, 24]);
      ctx.lineDashOffset = -(phaseTime * (50 + sig * 140));
      ctx.stroke();
      if (typeof ctx.setLineDash === 'function') ctx.setLineDash([]);
      ctx.restore();
    }

    /* 7. 3.5mm plug boots at endpoints */
    drawPlugBoot(ctx, nodes[0], nodes[1], baseColor);
    drawPlugBoot(ctx, nodes[nodes.length - 1], nodes[nodes.length - 2], baseColor);

    ctx.restore();
  }

  /* ── Interactive Rack Overlay Controller ── */
  function createOverlay(canvasEl, rackEl, opts) {
    const o = opts && typeof opts === 'object' ? opts : {};
    let opacity = clamp(o.opacity !== undefined ? o.opacity : 0.92, 0.05, 1);
    let slack = clamp(o.slack !== undefined ? o.slack : 1.16, 1.0, 2.0);
    const gravity = Number.isFinite(Number(o.gravity)) ? Number(o.gravity) : 980;
    const hitRadius = Number.isFinite(Number(o.hitRadius)) ? Number(o.hitRadius) : 14;

    const jackPositions = new Map();
    let cableList = [];
    let dragState = null;
    let rafId = 0;
    let destroyed = false;
    let lastTime = 0;
    let phaseTime = 0;

    function checkCanConnect(a, b) {
      if (typeof o.canConnect === 'function') return Boolean(o.canConnect(a, b));
      if (HX.modularAudio && typeof HX.modularAudio.canConnect === 'function') {
        return Boolean(HX.modularAudio.canConnect(a, b));
      }
      return a && b && a !== b;
    }

    function getCanvasRect() {
      if (canvasEl && typeof canvasEl.getBoundingClientRect === 'function') {
        return canvasEl.getBoundingClientRect();
      }
      if (rackEl && typeof rackEl.getBoundingClientRect === 'function') {
        return rackEl.getBoundingClientRect();
      }
      return { left: 0, top: 0, width: 800, height: 420 };
    }

    function updateJackPositions() {
      jackPositions.clear();
      if (!rackEl || typeof rackEl.querySelectorAll !== 'function') return jackPositions;
      const base = getCanvasRect();
      const els = rackEl.querySelectorAll('[data-jack]');
      for (let i = 0; i < els.length; i++) {
        const el = els[i];
        const addr = el.getAttribute ? el.getAttribute('data-jack') : (el.dataset && el.dataset.jack);
        if (!addr) continue;
        const r = el.getBoundingClientRect ? el.getBoundingClientRect() : { left: 0, top: 0, width: 16, height: 16 };
        jackPositions.set(addr, {
          addr,
          el,
          x: r.left - base.left + (r.width || 0) * 0.5,
          y: r.top - base.top + (r.height || 0) * 0.5,
          dir: el.getAttribute ? (el.getAttribute('data-jack-dir') || el.getAttribute('data-dir') || '') : '',
          type: el.getAttribute ? (el.getAttribute('data-jack-type') || el.getAttribute('data-sig') || 'audio') : 'audio',
        });
      }
      for (let i = 0; i < cableList.length; i++) {
        const c = cableList[i];
        const p1 = jackPositions.get(c.from);
        const p2 = jackPositions.get(c.to);
        if (p1 && p2) updateCableEndpoints(c, p1.x, p1.y, p2.x, p2.y, slack);
      }
      return jackPositions;
    }

    function syncCables(cables) {
      updateJackPositions();
      const nextList = [];
      const byId = new Map();
      for (let i = 0; i < cableList.length; i++) {
        if (cableList[i].id) byId.set(cableList[i].id, cableList[i]);
      }
      const incoming = Array.isArray(cables) ? cables : [];
      for (let i = 0; i < incoming.length; i++) {
        const spec = incoming[i];
        if (!spec || !spec.from || !spec.to) continue;
        const p1 = jackPositions.get(spec.from) || { x: 40, y: 40 };
        const p2 = jackPositions.get(spec.to) || { x: 140, y: 120 };
        const prev = spec.id ? byId.get(spec.id) : null;
        const sigType = spec.sig || spec.type || (p1 && p1.type) || 'audio';
        if (prev && prev.from === spec.from && prev.to === spec.to) {
          updateCableEndpoints(prev, p1.x, p1.y, p2.x, p2.y, slack);
          prev.type = sigType || prev.type;
          prev.sig = prev.type;
          prev.color = SIGNAL_COLORS[prev.type] || prev.color;
          nextList.push(prev);
        } else {
          nextList.push(
            createVerletCable(p1.x, p1.y, p2.x, p2.y, {
              id: spec.id,
              from: spec.from,
              to: spec.to,
              type: sigType,
              slack,
            })
          );
        }
      }
      cableList = nextList;
    }

    function clearCompatMarks() {
      if (!rackEl || typeof rackEl.querySelectorAll !== 'function') return;
      const marked = rackEl.querySelectorAll('[data-jack-compat],[data-jack-active]');
      for (let i = 0; i < marked.length; i++) {
        if (marked[i].removeAttribute) {
          marked[i].removeAttribute('data-jack-compat');
          marked[i].removeAttribute('data-jack-active');
        }
      }
    }

    function markCompatJacks(startAddr) {
      clearCompatMarks();
      jackPositions.forEach((info, addr) => {
        if (!info.el || !info.el.setAttribute) return;
        if (addr === startAddr) {
          info.el.setAttribute('data-jack-active', '1');
        } else if (checkCanConnect(startAddr, addr)) {
          info.el.setAttribute('data-jack-compat', '1');
        }
      });
    }

    function jackFromEventTarget(target) {
      let cur = target;
      while (cur && cur !== rackEl) {
        if (cur.getAttribute) {
          const addr = cur.getAttribute('data-jack');
          if (addr) return { el: cur, addr };
        }
        cur = cur.parentNode;
      }
      return null;
    }

    function pointerCoords(ev) {
      const base = getCanvasRect();
      return {
        x: (ev && Number.isFinite(ev.clientX) ? ev.clientX : 0) - base.left,
        y: (ev && Number.isFinite(ev.clientY) ? ev.clientY : 0) - base.top,
      };
    }

    function handleUnplugAt(ev, prevent) {
      const hitJack = jackFromEventTarget(ev.target);
      if (hitJack) {
        if (prevent && ev.preventDefault) ev.preventDefault();
        if (typeof o.onDisconnect === 'function') o.onDisconnect({ jack: hitJack.addr });
        else if (HX.modularAudio && typeof HX.modularAudio.removeCablesAtJack === 'function') {
          HX.modularAudio.removeCablesAtJack(hitJack.addr);
        }
        return true;
      }
      const pt = pointerCoords(ev);
      const hitCable = nearestCableAt(cableList, pt.x, pt.y, hitRadius);
      if (hitCable) {
        if (prevent && ev.preventDefault) ev.preventDefault();
        if (typeof o.onDisconnect === 'function') o.onDisconnect({ cable: hitCable });
        else if (HX.modularAudio && typeof HX.modularAudio.removeCable === 'function') {
          HX.modularAudio.removeCable(hitCable.id);
        }
        return true;
      }
      return false;
    }

    function onPointerDown(ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      const hit = jackFromEventTarget(ev.target);
      if (!hit) return;
      if (ev.preventDefault) ev.preventDefault();
      updateJackPositions();
      const info = jackPositions.get(hit.addr);
      if (!info) return;
      const pt = pointerCoords(ev);
      const preview = createVerletCable(info.x, info.y, pt.x, pt.y, {
        id: '__preview__',
        from: hit.addr,
        to: '',
        type: info.type || 'audio',
        slack,
      });
      dragState = { startAddr: hit.addr, startInfo: info, preview };
      markCompatJacks(hit.addr);
    }

    function onPointerMove(ev) {
      if (!dragState) return;
      const pt = pointerCoords(ev);
      updateCableEndpoints(dragState.preview, dragState.startInfo.x, dragState.startInfo.y, pt.x, pt.y, slack);
    }

    function onPointerUp(ev) {
      if (!dragState) return;
      const hit = jackFromEventTarget(ev.target);
      let targetAddr = hit ? hit.addr : null;
      if (!targetAddr) {
        const pt = pointerCoords(ev);
        let bestD = 18;
        jackPositions.forEach((info, addr) => {
          if (addr === dragState.startAddr) return;
          const d = Math.hypot(pt.x - info.x, pt.y - info.y);
          if (d < bestD && checkCanConnect(dragState.startAddr, addr)) {
            bestD = d;
            targetAddr = addr;
          }
        });
      }
      if (targetAddr && checkCanConnect(dragState.startAddr, targetAddr)) {
        const startInfo = dragState.startInfo;
        const endInfo = jackPositions.get(targetAddr);
        let fromAddr = dragState.startAddr;
        let toAddr = targetAddr;
        if (startInfo && endInfo && startInfo.dir === 'in' && endInfo.dir === 'out') {
          fromAddr = targetAddr;
          toAddr = dragState.startAddr;
        }
        if (typeof o.onConnect === 'function') {
          o.onConnect(fromAddr, toAddr);
        } else if (HX.modularAudio && typeof HX.modularAudio.addCable === 'function') {
          HX.modularAudio.addCable(fromAddr, toAddr);
        }
      }
      dragState = null;
      clearCompatMarks();
    }

    function onContextMenu(ev) {
      handleUnplugAt(ev, true);
    }

    function onDblClick(ev) {
      handleUnplugAt(ev, true);
    }

    function step(dt) {
      const stepDt = clamp(dt !== undefined ? dt : 1 / 60, 0.001, 0.05);
      phaseTime += stepDt;
      for (let i = 0; i < cableList.length; i++) {
        stepVerletCable(cableList[i], stepDt, gravity, 10);
      }
      if (dragState && dragState.preview) {
        stepVerletCable(dragState.preview, stepDt, gravity, 8);
      }
      render();
    }

    function render() {
      if (!canvasEl || typeof canvasEl.getContext !== 'function') return;
      const rect = getCanvasRect();
      const w = Math.max(1, Math.round(rect.width || canvasEl.clientWidth || (rackEl && rackEl.clientWidth) || canvasEl.width || 800));
      const h = Math.max(1, Math.round(rect.height || canvasEl.clientHeight || (rackEl && rackEl.clientHeight) || canvasEl.height || 400));
      let ctx;
      if (typeof HX.fitCanvas === 'function') {
        ctx = HX.fitCanvas(canvasEl, w, h);
        if (canvasEl.style) { canvasEl.style.width = ''; canvasEl.style.height = ''; }
      } else {
        const dpr = (typeof window !== 'undefined' && Number.isFinite(window.devicePixelRatio)) ? Math.min(2, window.devicePixelRatio || 1) : 1;
        const pw = Math.max(1, Math.round(w * dpr));
        const ph = Math.max(1, Math.round(h * dpr));
        if (canvasEl.width !== pw) canvasEl.width = pw;
        if (canvasEl.height !== ph) canvasEl.height = ph;
        ctx = canvasEl.getContext('2d');
        if (ctx && typeof ctx.setTransform === 'function') ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      }
      if (!ctx) return;
      ctx.clearRect(0, 0, w, h);

      for (let i = 0; i < cableList.length; i++) {
        const c = cableList[i];
        const lvl = typeof o.getSignalLevel === 'function' ? o.getSignalLevel(c) : 0;
        drawBraidedCable(ctx, c, opacity, lvl, phaseTime);
      }
      if (dragState && dragState.preview) {
        drawBraidedCable(ctx, dragState.preview, Math.min(1, opacity + 0.08), 0.75, phaseTime);
      }
    }

    function tick(ts) {
      if (destroyed) return;
      const t = Number.isFinite(ts) ? ts : Date.now();
      const dt = lastTime ? Math.min(0.05, Math.max(0.004, (t - lastTime) / 1000)) : 1 / 60;
      lastTime = t;
      step(dt);
      if (typeof requestAnimationFrame === 'function') {
        rafId = requestAnimationFrame(tick);
      }
    }

    /* Wire DOM listeners & observers cleanly */
    /* Observer, scroll and resize triggers fire in bursts (every mutation of a fresh mount); measure every jack once
       per frame instead of once per trigger, so the page does not re-lay-out between them. */
    let jackRaf = 0;
    const updateJackPositionsSoon = () => {
      if (typeof requestAnimationFrame !== 'function') { updateJackPositions(); return; }
      if (jackRaf) return;
      jackRaf = requestAnimationFrame(() => { jackRaf = 0; if (!destroyed) updateJackPositions(); });
    };
    const onWinResize = () => updateJackPositionsSoon();
    const onRackScroll = () => updateJackPositionsSoon();
    if (rackEl && typeof rackEl.addEventListener === 'function') {
      rackEl.addEventListener('pointerdown', onPointerDown);
      rackEl.addEventListener('contextmenu', onContextMenu);
      rackEl.addEventListener('dblclick', onDblClick);
      rackEl.addEventListener('scroll', onRackScroll, true);
    }
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('pointermove', onPointerMove);
      window.addEventListener('pointerup', onPointerUp);
      window.addEventListener('resize', onWinResize);
    }

    let resizeObs = null;
    if (typeof ResizeObserver === 'function' && rackEl) {
      try {
        resizeObs = new ResizeObserver(() => updateJackPositionsSoon());
        resizeObs.observe(rackEl);
      } catch (_) { resizeObs = null; }
    }
    let mutObs = null;
    if (typeof MutationObserver === 'function' && rackEl) {
      try {
        mutObs = new MutationObserver(() => updateJackPositionsSoon());
        mutObs.observe(rackEl, { childList: true, subtree: true });
      } catch (_) { mutObs = null; }
    }

    updateJackPositions();
    if (typeof requestAnimationFrame === 'function') {
      rafId = requestAnimationFrame(tick);
    }

    function destroy() {
      destroyed = true;
      if (rafId && typeof cancelAnimationFrame === 'function') {
        try { cancelAnimationFrame(rafId); } catch (_) {}
      }
      rafId = 0;
      clearCompatMarks();
      if (rackEl && typeof rackEl.removeEventListener === 'function') {
        rackEl.removeEventListener('pointerdown', onPointerDown);
        rackEl.removeEventListener('contextmenu', onContextMenu);
        rackEl.removeEventListener('dblclick', onDblClick);
        rackEl.removeEventListener('scroll', onRackScroll, true);
      }
      if (typeof window !== 'undefined' && typeof window.removeEventListener === 'function') {
        window.removeEventListener('pointermove', onPointerMove);
        window.removeEventListener('pointerup', onPointerUp);
        window.removeEventListener('resize', onWinResize);
      }
      if (resizeObs) { try { resizeObs.disconnect(); } catch (_) {} }
      if (mutObs) { try { mutObs.disconnect(); } catch (_) {} }
    }

    return {
      syncCables,
      setOpacity(v) { opacity = clamp(v, 0.05, 1); },
      setSlack(v) {
        slack = clamp(v, 1.0, 2.0);
        updateJackPositions();
      },
      updateJackPositions,
      step,
      getCables: () => cableList.slice(),
      destroy,
    };
  }

  HX.modularCables = {
    NODES_PER_CABLE,
    MAX_HISTORY,
    SIGNAL_COLORS,
    createVerletCable,
    stepVerletCable,
    nearestCableAt,
    createHistory,
    createOverlay,
  };
})();
