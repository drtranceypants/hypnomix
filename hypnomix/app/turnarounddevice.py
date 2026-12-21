#!/usr/bin/env python3
"""Make the HypnoMix Turnaround device: predictable drum fills, glitches, and echo throws live in Ableton Live.

  hypnomix turnarounddevice                 write "HypnoMix Turnaround.amxd" + hypnomix_turnaround.js into your Live User Library
  hypnomix turnarounddevice --out FOLDER    write them somewhere else

Drag "HypnoMix Turnaround" (User Library → Presets → Audio Effects → Max Audio Effect) onto a track or a group
that plays a loop. While Live plays (or on live audio input with Fill now), the end of every phrase gets a musical
turnaround sculpted from the track's own audio using a 100% native Max/MSP signal engine:

  Mode       Predictable (structured Stage A/B/C drum fills + climax throws), Random (seeded glitches), or Echo Throws
  Preset     16 producer presets spanning predictable fills, club builds, turntable cuts, and short-lived echo throws
  Cycle      the phrase length in bars (4, 8, 16): the fill comes in its last bar
  Where      how much of the phrase end the fill may use: 1 beat, 2 beats, 1 bar, 2 bars
  Grow       every 2nd phrase the fill doubles in length and gets busier, every 4th again (small, bigger, biggest)
  Chance     how often a phrase gets a fill at all (100% in predictable & echo-throw presets)
  Level      Gentle (one stage), Medium (up to two), Wild (up to three)
  Seed       selects deterministic voicing / tie-breaks in Predictable mode, or a new sequence in Random / Echo Throws
  Evolve     a new fill variation every N phrases (0: the exact same fill every time)
  Offset     bars before the first phrase starts (if your loop does not start on bar 1)
  Keep lows  leaves everything under 150 Hz untouched via a native crossover, so kick and sub bass keep driving
  Mix        how much of the turnaround and delay throws you hear
  Fill now   triggers one turnaround immediately (works both while playing and on live input when stopped)
  weights    one dial per effect: Repeat, Roll (1/8 -> 1/16 -> 1/32 snare build), Reverse, Tape stop, Half-time,
             Drop, Filter sweep, Gate, Crush, Echo (dotted 3/16 throw), Rearrange
  delays/DJ  panel on the right: Tape echo (wobbly, saturating), Ping-pong (stereo bounce), Dub (band-passed regen
             throw), Spiral (pitch-gliding delay), Backspin, Scratch (turntable baby scratch), Jet (flanger sweep)

The first downbeat of each new phrase is never chopped, while delay/echo throws ring cleanly across Bar 1.
"""
import argparse, json, os, sys
from pathlib import Path

from hypnomix.app import device as D
from hypnomix.session import turnaround_fx as TFX

DEVICE_NAME = "HypnoMix Turnaround"
OLD_DEVICE_NAME = "Hypnomix Turnaround"
DEVICE_NAMES = (DEVICE_NAME, OLD_DEVICE_NAME)
DEVICE_FILE = f"{DEVICE_NAME}.amxd"
OLD_DEVICE_FILE = f"{OLD_DEVICE_NAME}.amxd"

PRESET_NAMES = (
    "subtle_groove",
    "club_build",
    "dub_throw",
    "glitch_hop",
    "trance_lift",
    "vinyl_dj",
    "wild_break",
    "classic_snare_roll",
    "reverse_suck_back",
    "tape_stop_drop",
    "echo_throw_randomizer",
    "ping_pong_scatter",
    "tape_echo_throws",
    "spiral_echo_riser",
    "gate_jet_turn",
    "four_bar_pocket_fill",
)
PRESET_LABELS = (
    "Subtle Groove",
    "Club Build",
    "Dub Throw",
    "Glitch Hop",
    "Trance Lift",
    "Vinyl DJ",
    "Wild Break",
    "Classic Snare Roll",
    "Reverse Suck-Back",
    "Tape Stop & Drop",
    "Echo Throw Randomizer",
    "Ping-Pong Scatter",
    "Tape Echo Throws",
    "Spiral Echo Riser",
    "Gate & Jet Turn",
    "Four-Bar Pocket Fill",
)
PRESET_MENU_ITEMS = ("Custom",) + PRESET_LABELS
MODE_MENU_ITEMS = ("Predictable", "Random", "Echo Throws")
JS_FILE = "hypnomix_turnaround.js"

W, H = 876, 169
STRIP_Y, STRIP_H = 128, 38

EFFECTS = [  # id, parameter name, short label, default weight
    (1, "w_repeat", "Repeat", 3), (2, "w_roll", "Roll", 2), (3, "w_reverse", "Reverse", 2), (4, "w_tapestop", "Tape", 1),
    (5, "w_halftime", "Half", 1), (6, "w_drop", "Drop", 2), (7, "w_filter", "Filter", 2), (8, "w_gate", "Gate", 1),
    (9, "w_crush", "Crush", 0), (10, "w_echo", "Echo", 1), (11, "w_rearrange", "Rearr", 2),
    # delays and DJ moves: right-hand 4x2 performance panel
    (12, "w_tape", "Tape echo", 0), (13, "w_pingpong", "Ping-pong", 0), (14, "w_dub", "Dub", 0), (15, "w_spiral", "Spiral", 0),
    (16, "w_backspin", "Backspin", 0), (17, "w_scratch", "Scratch", 0), (18, "w_jet", "Jet", 0),
]
NE = len(EFFECTS) + 1
NAMES_LONG = {"w_tapestop": "Tape stop", "w_halftime": "Half-time", "w_rearrange": "Rearrange"}
MAIN = 11

_CYCLE_TO_INDEX = {4: 0, 8: 1, 16: 2}
_WHERE_TO_INDEX = {4: 0, 8: 1, 16: 2, 32: 3}
_MODE_TO_INDEX = {"predictable": 0, "random": 1, "echo_throws": 2}
PRESET_TARGET_PARAMS = ("phrase", "where", "grow", "level", "chance", "wet", "evolve", "mode") + tuple(
    name for _, name, _, _ in EFFECTS
)
PRESET_FLOAT_PARAMS = frozenset({"chance", "wet"})

INS_ROUTES = (
    "kl", "klinv", "dl", "sgain", "smix", "sdry", "lfohz", "lfoph", "lfodep",
    "ffreq", "lpmix", "hpmix", "fdry", "csr", "cmix", "cdry", "ggain", "amt", "dry",
)
DLY_ROUTES = ("tgate", "edl", "wowdep", "elc", "ehc", "efb", "ppst", "ppx", "ewet")


def preset_control_values(name):
    """Map a preset from turnaround_fx.PRESETS to Live UI control values for every preset-controlled dial/menu."""
    spec = TFX.PRESETS[name]
    vals = {
        "phrase": _CYCLE_TO_INDEX[int(spec["cycle"])],
        "where": _WHERE_TO_INDEX[int(spec["where"])],
        "grow": 1 if spec["grow"] else 0,
        "level": int(spec["level"]) - 1,
        "chance": round(float(spec["chance"]) * 100.0, 2),
        "wet": round(float(spec["mix"]) * 100.0, 2),
        "evolve": int(spec["evolve"]),
        "mode": _MODE_TO_INDEX[str(spec.get("mode", "predictable"))],
    }
    weights = spec["weights"]
    for _, param_name, _, _ in EFFECTS:
        fx_key = param_name[2:]  # strip "w_"
        vals[param_name] = int(weights.get(fx_key, 0))
    return vals


def _fmt_max_val(param, value):
    if param in PRESET_FLOAT_PARAMS:
        s = f"{float(value):.2f}".rstrip("0")
        return s if "." in s else s + "."
    return str(int(value))


PRESET_TABLE = {name: preset_control_values(name) for name in PRESET_NAMES}

# ------------------------------------------------------------------------------------------------ jsui controller + strip
JS = r"""// HypnoMix Turnaround (jsui): real-time native MSP envelope controller & phrase turnaround visualizer.
// Shares deterministic Predictable, Random, and Echo Throws choreography with turnaround_fx.py & Studio Lua.
autowatch = 1;
inlets = 1;
outlets = 1;
mgraphics.init();
mgraphics.relative_coords = 0;
mgraphics.autofill = 0;

var W = __W__, H = __H__;
var NAMES = __NAMES__;
var MODE_NAMES = ["Predictable", "Random", "Echo Throws"];
var P = {
    phrase: 4, where: 16, grow: 1, chance: 0.75, level: 2,
    seed: 1, evolve: 1, offset: 0, keeplows: 1, wet: 1.0, mode: 0
};
var Wt = __WT__;
var WN = __WN__;

var INS_ORDER = [11, 7, 5, 1, 8, 17, 9, 2, 18, 3, 16, 4, 6];
var STAGE_PRI = {
    2: 0, 8: 1, 17: 2, 18: 3, 9: 4,
    6: 10, 3: 11, 4: 12, 16: 13,
    11: 20, 7: 21, 5: 22, 1: 23
};
var TIMELINE_POS = {};
for (var _ti = 0; _ti < INS_ORDER.length; _ti++) TIMELINE_POS[INS_ORDER[_ti]] = _ti;
var DELAY_ORDER = [14, 13, 12, 15, 10];

var bpm = 120.0;
var playing = 0;
var curBeat = 0.0;
var lastTickMs = 0;
var fillInited = false;
var lastFill = 0;
var mstart = -1.0;
var mlen = 0;
var inwinPrev = false;
var curSegs = [];
var activeInsKey = "";
var activeDlyKey = "";
var insActive = false;
var dlyActive = false;
var uiPos = 0.0, uiFx = 0, uiDlyFx = 0, uiCidx = 0;
var dirtyParams = false;
var dead = false;

var bgTask = new Task(tick, this);

function nowMs() { return new Date().getTime(); }
function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
function nxt(s) { return (s * 16807) % 2147483647; }
function isDelayFx(e) { return e == 10 || e == 12 || e == 13 || e == 14 || e == 15; }

function sendLine(tag, pairs) {
    outlet(0, [tag].concat(pairs));
}

function sendVal(tag, val) {
    outlet(0, [tag, val]);
}

function syncStaticDsp() {
    var kl = P.keeplows ? 1.0 : 0.0;
    sendLine("kl", [kl, 5.0]);
    sendLine("klinv", [1.0 - kl, 5.0]);
    sendLine("ewet", [clamp(P.wet, 0.0, 1.0), 8.0]);
    if (insActive) {
        var w = clamp(P.wet, 0.0, 1.0);
        sendLine("amt", [w, 6.0]);
        sendLine("dry", [1.0 - w, 6.0]);
    }
}

function resetInsertNeutral() {
    sendLine("amt", [0.0, 3.0]);
    sendLine("dry", [1.0, 3.0]);
    sendLine("smix", [0.0, 3.0]);
    sendLine("sdry", [1.0, 3.0]);
    sendLine("sgain", [1.0, 3.0]);
    sendLine("dl", [0.0, 3.0]);
    sendVal("lfohz", 0.0);
    sendLine("lfodep", [0.0, 3.0]);
    sendLine("lpmix", [0.0, 3.0]);
    sendLine("hpmix", [0.0, 3.0]);
    sendLine("fdry", [1.0, 3.0]);
    sendLine("cmix", [0.0, 3.0]);
    sendLine("cdry", [1.0, 3.0]);
    sendLine("ggain", [1.0, 3.0]);
    insActive = false;
    activeInsKey = "";
}

function closeThrowGate() {
    sendLine("tgate", [0.0, 3.0]);
    dlyActive = false;
    activeDlyKey = "";
}

function predictableParam(eff, ln, seed, rot) {
    var parity = Math.abs(Math.floor(seed) + Math.floor(rot)) % 2;
    if (eff == 1) return ln >= 4 ? 0.15 : 0.50;
    if (eff == 2) return 0.50;
    if (eff == 6) return ln <= 2 ? 0.75 : 0.25;
    if (eff == 7) return parity == 1 ? 0.75 : 0.25;
    if (eff == 8) return parity == 1 ? 0.25 : 0.75;
    if (eff == 9) return 0.25;
    if (eff == 11) return (Math.abs(Math.floor(rot)) % 2 == 0) ? 0.15 : 0.50;
    if (eff == 12 || eff == 13 || eff == 14) return parity == 1 ? 0.25 : 0.75;
    if (eff == 15) return parity == 1 ? 0.75 : 0.25;
    if (eff == 16) return 0.75;
    if (eff == 17) return ln <= 2 ? 0.75 : 0.25;
    if (eff == 18) return parity == 1 ? 0.25 : 0.75;
    return 0.50;
}

function predictablePattern(seed, fidx, win, lvl, wts, chance, evolve, force) {
    win = Math.floor(win);
    if (win <= 0) return [];
    if (!force) {
        if (chance <= 0.0) return [];
        if (chance < 0.999) {
            var u = (fidx * 0.61803398875) % 1.0;
            if (u < 0.0) u += 1.0;
            if (u >= chance) return [];
        }
    }
    var rot = evolve >= 1 ? Math.max(0, Math.floor(fidx / Math.floor(evolve))) : 0;
    var seedOff = Math.max(0, Math.floor(seed) - 1);

    var insPool = [], dlyPool = [], i, e;
    for (i = 0; i < INS_ORDER.length; i++) {
        e = INS_ORDER[i];
        if (wts[e] > 0) insPool.push(e);
    }
    for (i = 0; i < DELAY_ORDER.length; i++) {
        e = DELAY_ORDER[i];
        if (wts[e] > 0) dlyPool.push(e);
    }
    if (!insPool.length && !dlyPool.length) return [];

    var out = [];
    var maxIns = Math.min(clamp(Math.floor(lvl), 1, 3), win < 2 ? 1 : (win < 4 ? 2 : 3));
    if (insPool.length) {
        var ranked = insPool.slice().sort(function (a, b) {
            if (wts[b] != wts[a]) return wts[b] - wts[a];
            var pa = ((STAGE_PRI[a] !== undefined ? STAGE_PRI[a] : 30) + rot + seedOff) % 32;
            var pb = ((STAGE_PRI[b] !== undefined ? STAGE_PRI[b] : 30) + rot + seedOff) % 32;
            if (pa != pb) return pa - pb;
            return TIMELINE_POS[a] - TIMELINE_POS[b];
        });
        var chosen = ranked.slice(0, maxIns).sort(function (a, b) {
            return TIMELINE_POS[a] - TIMELINE_POS[b];
        });
        var lens = [], m = chosen.length;
        if (m == 1) {
            lens = [win];
        } else if (m == 2) {
            if (chosen[1] == 6 && win >= 4) {
                var l1 = win <= 4 ? 1 : 2;
                lens = [win - l1, l1];
            } else {
                var l0 = Math.floor(win / 2);
                lens = [l0, win - l0];
            }
        } else {
            if (chosen[2] == 6) {
                var l2 = win <= 8 ? 1 : 2;
                var rem = win - l2;
                var la = Math.max(1, Math.floor(rem / 3));
                lens = [la, rem - la, l2];
            } else {
                var c0 = Math.max(1, Math.floor(win / 4));
                var c1 = Math.max(1, Math.floor(win / 2));
                var c2 = Math.max(1, win - c0 - c1);
                if (c0 + c1 + c2 > win) c1 = Math.max(1, win - c0 - c2);
                lens = [c0, c1, c2];
            }
        }
        var pos = 0;
        for (i = 0; i < m; i++) {
            if (lens[i] > 0) {
                out.push({
                    start: pos, length: lens[i], effect: chosen[i],
                    p: predictableParam(chosen[i], lens[i], seed, rot), parallel: false
                });
                pos += lens[i];
            }
        }
    }

    if (dlyPool.length) {
        var dMax = 0;
        for (i = 0; i < dlyPool.length; i++) if (wts[dlyPool[i]] > dMax) dMax = wts[dlyPool[i]];
        var dTied = [];
        for (i = 0; i < dlyPool.length; i++) if (wts[dlyPool[i]] == dMax) dTied.push(dlyPool[i]);
        var dEff = dTied[(rot + seedOff) % dTied.length];
        if (!out.length) {
            var tl = Math.min(win, win <= 8 ? 4 : 8);
            out.push({
                start: win - tl, length: tl, effect: dEff,
                p: predictableParam(dEff, tl, seed, rot), parallel: false
            });
        } else {
            var last = out[out.length - 1];
            var audEnd = win;
            if (last.effect == 6) {
                audEnd = last.p >= 0.5 ? last.start : (last.start + Math.max(1, Math.floor(last.length / 2)));
            }
            if (audEnd > 0) {
                var pl = Math.min(4, audEnd);
                out.push({
                    start: Math.max(0, audEnd - pl), length: pl, effect: dEff,
                    p: predictableParam(dEff, pl, seed, rot), parallel: true
                });
            } else {
                var fl = Math.min(4, win);
                out.push({
                    start: win - fl, length: fl, effect: dEff,
                    p: predictableParam(dEff, fl, seed, rot), parallel: false
                });
            }
        }
    }
    return out;
}

function echoThrowsPattern(seed, fidx, win, lvl, wts, chance, evolve, force) {
    win = Math.floor(win);
    if (win <= 0) return [];
    var dw = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
    var dSum = wts[10] + wts[12] + wts[13] + wts[14] + wts[15];
    if (dSum > 0) {
        dw[10] = wts[10]; dw[12] = wts[12]; dw[13] = wts[13]; dw[14] = wts[14]; dw[15] = wts[15];
    } else {
        dw[10] = 2; dw[12] = 3; dw[13] = 3; dw[14] = 3; dw[15] = 2;
    }
    var cands = [], e;
    for (e = 10; e <= 15; e++) if (e != 11 && dw[e] > 0) cands.push(e);

    var ep = evolve >= 1 ? Math.floor(fidx / Math.floor(evolve)) : 0;
    var s = 1 + ((Math.floor(seed) * 7919 + ep * 104729) % 2147483646);
    if (s < 1) s += 2147483646;
    s = nxt(s); s = nxt(s); s = nxt(s);
    s = nxt(s); var r = s / 2147483647;
    if (!(r < chance || force)) return [];

    var maxThrows = 1;
    if (lvl > 1 && win >= 6) {
        s = nxt(s); r = s / 2147483647;
        if (r < 0.65) maxThrows = 2;
    }
    var out = [], pos = win, prev = 0;
    for (var j = 0; j < maxThrows; j++) {
        if (pos <= 0) break;
        s = nxt(s); r = s / 2147483647;
        var ln = 4;
        if (win <= 4) ln = Math.min(pos, r < 0.45 ? 2 : 4);
        else if (win <= 8) ln = Math.min(pos, r < 0.40 ? 2 : 4);
        else ln = Math.min(pos, r < 0.25 ? 2 : (r < 0.80 ? 4 : 8));
        if (j == 0 && pos >= 4) {
            s = nxt(s); r = s / 2147483647;
            if (r < 0.25) pos -= Math.min(2, pos - ln);
        }
        var pool = [], k;
        for (k = 0; k < cands.length; k++) if (cands[k] != prev) pool.push(cands[k]);
        if (!pool.length) pool = cands;
        var tot = 0;
        for (k = 0; k < pool.length; k++) tot += dw[pool[k]];
        s = nxt(s); r = s / 2147483647;
        var tgt = r * tot, acc = 0, pick = pool[pool.length - 1];
        for (k = 0; k < pool.length; k++) {
            acc += dw[pool[k]];
            if (tgt < acc) { pick = pool[k]; break; }
        }
        s = nxt(s); var p = s / 2147483647;
        out.push({start: pos - ln, length: ln, effect: pick, p: p, parallel: false});
        prev = pick;
        pos -= ln;
        if (pos > 0) {
            s = nxt(s); r = s / 2147483647;
            pos = Math.max(0, pos - (r < 0.6 ? 2 : 4));
        }
    }
    out.sort(function (a, b) { return a.start - b.start; });
    return out;
}

function randomPattern(seed, fidx, win, lvl, wts, chance, evolve, force) {
    var ep = evolve >= 1 ? Math.floor(fidx / Math.floor(evolve)) : 0;
    var s = 1 + ((Math.floor(seed) * 7919 + ep * 104729) % 2147483646);
    if (s < 1) s += 2147483646;
    s = nxt(s); s = nxt(s); s = nxt(s);
    s = nxt(s); var r = s / 2147483647;
    var out = [];
    if (!(r < chance || force)) return out;
    s = nxt(s); r = s / 2147483647;
    var k = 1 + Math.floor(r * lvl), pos = win, prev = 0;
    for (var j = 0; j < k; j++) {
        if (pos <= 0) continue;
        s = nxt(s); r = s / 2147483647;
        var ln = 8;
        if (r < 0.125) ln = 1; else if (r < 0.5) ln = 2; else if (r < 0.875) ln = 4;
        if (j == 0 && win >= 8) ln = Math.max(ln, 2);
        ln = Math.min(ln, pos);
        var tot = 0, e, ex = prev;
        for (e = 1; e < __NE__; e++) if (e != prev) tot += wts[e];
        if (tot <= 0) { tot = 0; for (e = 1; e < __NE__; e++) tot += wts[e]; ex = -1; }
        s = nxt(s); r = s / 2147483647;
        var pick = 0, acc = 0, tgt = r * tot;
        for (e = 1; e < __NE__; e++) {
            var we = (e == ex) ? 0 : wts[e];
            if (pick == 0 && we > 0) { acc += we; if (tgt < acc) pick = e; }
        }
        if (pick == 0) for (e = 1; e < __NE__; e++) if (wts[e] > 0 && e != ex) pick = e;
        s = nxt(s); var p = s / 2147483647;
        if (pick > 0) out.push({start: pos - ln, length: ln, effect: pick, p: p, parallel: false});
        prev = pick;
        pos -= ln;
        s = nxt(s); r = s / 2147483647;
        if (r < 0.5 - 0.15 * lvl) { s = nxt(s); r = s / 2147483647; pos = Math.max(0, pos - (r < 0.5 ? 2 : 4)); }
    }
    out.sort(function (a, b) { return a.start - b.start; });
    return out;
}

function shiftStartForForce(segs, force) {
    if (!force || !segs.length) return segs;
    var minSt = segs[0].start;
    for (var i = 1; i < segs.length; i++) if (segs[i].start < minSt) minSt = segs[i].start;
    if (minSt > 0) {
        for (i = 0; i < segs.length; i++) segs[i].start -= minSt;
    }
    return segs;
}

function pattern(mode, seed, fidx, win, lvl, wts, chance, evolve, force) {
    var m = Math.round(mode || 0);
    var res;
    if (m == 0) res = predictablePattern(seed, fidx, win, lvl, wts, chance, evolve, force);
    else if (m == 2) res = echoThrowsPattern(seed, fidx, win, lvl, wts, chance, evolve, force);
    else res = randomPattern(seed, fidx, win, lvl, wts, chance, evolve, force);
    return shiftStartForForce(res, force);
}

function windowFor(k) {
    var cyc = Math.max(1, Math.floor(P.phrase)) * 16, w = Math.max(1, Math.floor(P.where));
    var lvl = clamp(Math.floor(P.level), 1, 3), k1 = k + 1;
    if (P.grow && k1 % 4 == 0) { w *= 4; lvl += 2; } else if (P.grow && k1 % 2 == 0) { w *= 2; lvl += 1; }
    return [Math.min(w, 32, cyc), Math.min(lvl, 3)];
}

// Program audio-rate native MSP line~ envelopes for an insert segment
function programInsertSegment(seg, remMs, stepMs, barMs) {
    var fx = seg.effect, sp = seg.p;
    var L = Math.max(10.0, remMs);
    var wet = clamp(P.wet, 0.0, 1.0);

    // Reset unused stages cleanly first
    sendVal("lfohz", 0.0);
    sendLine("lfodep", [0.0, 2.0]);
    sendLine("lpmix", [0.0, 2.0]);
    sendLine("hpmix", [0.0, 2.0]);
    sendLine("fdry", [1.0, 2.0]);
    sendLine("cmix", [0.0, 2.0]);
    sendLine("cdry", [1.0, 2.0]);
    sendLine("ggain", [1.0, 2.0]);

    var i, N = 12, dt = L / N, x;

    if (fx == 1 || fx == 2) {
        // 1: Repeat, 2: Accelerating Snare Roll (1/8 -> 1/16 -> 1/32)
        var dlPairs = [], sgPairs = [];
        var elapsed = 0.0, k = 0;
        while (elapsed < L - 1.0 && k < 40) {
            var sl = 2.0 * stepMs;
            if (fx == 1) {
                sl = (sp < 0.3333333) ? (2.0 * stepMs) : ((sp < 0.6666667) ? stepMs : (0.5 * stepMs));
            } else {
                if (elapsed >= 0.75 * L) sl = 0.5 * stepMs;
                else if (elapsed >= 0.50 * L) sl = stepMs;
            }
            var dur = Math.min(sl, L - elapsed);
            var g = (fx == 1) ? Math.pow(0.92, k) : (0.80 + 0.20 * (elapsed / L));
            var fade = Math.min(2.5, dur * 0.25);
            var isLast = (elapsed + dur >= L - 1.0) || (k == 39);
            dlPairs.push(elapsed, 0.0, elapsed, dur);
            if (k == 0) {
                if (isLast) {
                    sgPairs.push(g, 0.0, g, dur);
                } else {
                    sgPairs.push(g, 0.0, g, dur - fade, 0.0, fade);
                }
            } else if (isLast) {
                sgPairs.push(g, fade, g, dur - fade);
            } else {
                var hold = dur - fade - fade;
                sgPairs.push(g, fade, g, hold, 0.0, fade);
            }
            elapsed += dur;
            k++;
        }
        sendLine("smix", [1.0, 2.0]);
        sendLine("sdry", [0.0, 2.0]);
        sendLine("dl", dlPairs);
        sendLine("sgain", sgPairs);
    } else if (fx == 3) {
        // 3: Reverse suck-back (dl ramps from bar - L to bar + L -> -1.0x reverse playback)
        var d0 = Math.max(0.0, barMs - L);
        var d1 = Math.min(11800.0, barMs + L);
        sendLine("smix", [1.0, 2.5]);
        sendLine("sdry", [0.0, 2.5]);
        sendLine("sgain", [1.0, 2.0]);
        sendLine("dl", [d0, 0.0, d1, L]);
    } else if (fx == 4) {
        // 4: Tape stop (curved vinyl deceleration to 0x)
        var tsPairs = [0.0, 0.0];
        for (i = 1; i <= N; i++) {
            x = i / N;
            var d = L * (x - (1.0 - Math.pow(1.0 - x, 2.5)) / 2.5);
            tsPairs.push(Math.max(0.0, d), dt);
        }
        sendLine("smix", [1.0, 2.0]);
        sendLine("sdry", [0.0, 2.0]);
        sendLine("sgain", [1.0, 2.0]);
        sendLine("dl", tsPairs);
    } else if (fx == 5) {
        // 5: Half-time (0.5x playback)
        sendLine("smix", [1.0, 2.0]);
        sendLine("sdry", [0.0, 2.0]);
        sendLine("sgain", [1.0, 2.0]);
        sendLine("dl", [0.0, 0.0, 0.5 * L, L]);
    } else if (fx == 6) {
        // 6: Pre-downbeat Drop
        sendLine("smix", [0.0, 2.0]);
        sendLine("sdry", [1.0, 2.0]);
        if (sp < 0.5 && L > 12.0) {
            var half = 0.5 * L;
            sendLine("ggain", [1.0, 0.0, 1.0, Math.max(1.0, half - 3.0), 0.0, 3.0]);
        } else {
            sendLine("ggain", [0.0, 3.0]);
        }
    } else if (fx == 7) {
        // 7: SVF Filter Sweep (LP dive 18k->380 Hz or HP riser 35->1600 Hz)
        sendLine("smix", [0.0, 2.0]);
        sendLine("sdry", [1.0, 2.0]);
        var f0 = (sp < 0.5) ? 18000.0 : 35.0;
        var f1 = (sp < 0.5) ? 380.0 : 1600.0;
        var fPairs = [f0, 0.0];
        for (i = 1; i <= N; i++) {
            x = i / N;
            fPairs.push(f0 * Math.pow(f1 / f0, x), dt);
        }
        sendLine("fdry", [0.0, 2.5]);
        sendLine("lpmix", [sp < 0.5 ? 1.0 : 0.0, 2.5]);
        sendLine("hpmix", [sp >= 0.5 ? 1.0 : 0.0, 2.5]);
        sendLine("ffreq", fPairs);
    } else if (fx == 8) {
        // 8: Rhythmic Chopper Gate (1/16 or 1/32)
        sendLine("smix", [0.0, 2.0]);
        sendLine("sdry", [1.0, 2.0]);
        var gs = (sp < 0.5) ? stepMs : (0.5 * stepMs);
        var gPairs = [1.0, 0.0], gt = 0.0, gc = 0;
        while (gt < L - 1.0 && gc < 40) {
            var cycMs = Math.min(gs, L - gt);
            var onMs = Math.max(2.0, 0.5 * cycMs - 2.0);
            var offMs = Math.max(2.0, cycMs - onMs - 4.0);
            gPairs.push(1.0, onMs, 0.0, 2.0, 0.0, offMs, 1.0, 2.0);
            gt += cycMs;
            gc++;
        }
        sendLine("ggain", gPairs);
    } else if (fx == 9) {
        // 9: Sampler Crush (degrade~)
        sendLine("smix", [0.0, 2.0]);
        sendLine("sdry", [1.0, 2.0]);
        sendVal("csr", sp < 0.5 ? 0.125 : 0.0625);
        sendLine("cmix", [0.5, 2.5]);
        sendLine("cdry", [0.5, 2.5]);
    } else if (fx == 11) {
        // 11: Drum Pocket Step Rearrange
        var off = (sp < 0.3333333) ? -4.0 : ((sp < 0.6666667) ? -8.0 : 4.0);
        var rdl = clamp(barMs - off * stepMs, 0.0, 11800.0);
        sendLine("smix", [1.0, 2.5]);
        sendLine("sdry", [0.0, 2.5]);
        sendLine("sgain", [1.0, 2.0]);
        sendLine("dl", [rdl, 0.0, rdl, L]);
    } else if (fx == 16) {
        // 16: Turntable Backspin (whip-back + quadratic fade out)
        var amtMs = (sp >= 0.5 ? 2.0 : 1.0) * L;
        var bsDl = [0.0, 0.0], bsGain = [1.0, 0.0];
        for (i = 1; i <= N; i++) {
            x = i / N;
            var bsd = x * L + amtMs * (1.0 - Math.pow(1.0 - x, 3.0));
            bsDl.push(clamp(bsd, 0.0, 11800.0), dt);
            bsGain.push(Math.max(0.0, 1.0 - x * x), dt);
        }
        sendLine("smix", [1.0, 2.0]);
        sendLine("sdry", [0.0, 2.0]);
        sendLine("dl", bsDl);
        sendLine("sgain", bsGain);
    } else if (fx == 17) {
        // 17: Turntable Baby Scratch (linear hold + sinusoidal cycle~ scrub)
        var prMs = Math.max(20.0, (sp >= 0.5 ? 1.0 : 2.0) * stepMs);
        sendVal("lfoph", 0.5);
        sendVal("lfohz", 1000.0 / prMs);
        sendLine("lfodep", [0.35 * prMs, 2.0]);
        sendLine("smix", [1.0, 2.0]);
        sendLine("sdry", [0.0, 2.0]);
        sendLine("sgain", [1.0, 2.0]);
        sendLine("dl", [0.0, 0.0, L, L]);
    } else if (fx == 18) {
        // 18: Sweeping Jet Flanger (0.5 ms <-> 8.0 ms comb)
        var jPairs = [];
        for (i = 0; i <= N; i++) {
            x = i / N;
            var xx = sp >= 0.5 ? (1.0 - x) : x;
            var jd = 0.5 * Math.pow(16.0, xx);
            jPairs.push(jd, i == 0 ? 0.0 : dt);
        }
        sendLine("sgain", [1.0, 2.0]);
        sendLine("smix", [0.5, 2.5]);
        sendLine("sdry", [0.5, 2.5]);
        sendLine("dl", jPairs);
    }

    // Smooth 3 ms wet crossfade into the segment
    sendLine("amt", [wet, 3.0]);
    sendLine("dry", [1.0 - wet, 3.0]);
    insActive = true;
}

// Program audio-rate native MSP stereo delay/echo throw engine (tails ring freely after tgate closes!)
function programDelayThrow(seg, remMs, stepMs) {
    var fx = seg.effect, sp = seg.p;
    var L = Math.max(12.0, remMs);
    var gatePeak = seg.parallel ? 0.65 : 0.90;

    if (fx == 10) {
        // Dotted 3/16 Echo Throw
        sendLine("edl", [3.0 * stepMs, 6.0]);
        sendLine("wowdep", [0.0, 5.0]);
        sendLine("elc", [4000.0, 5.0]);
        sendLine("ehc", [25.0, 5.0]);
        sendLine("efb", [0.48, 5.0]);
        sendLine("ppst", [1.0, 4.0]);
        sendLine("ppx", [0.0, 4.0]);
    } else if (fx == 12) {
        // Warm Saturating Tape Echo Throw (with 0.7 Hz wow)
        var tdt = (sp >= 0.5 ? 4.0 : 3.0) * stepMs;
        sendLine("edl", [tdt, 8.0]);
        sendLine("wowdep", [0.004 * tdt, 8.0]);
        sendLine("elc", [3000.0, 5.0]);
        sendLine("ehc", [35.0, 5.0]);
        sendLine("efb", [0.62, 5.0]);
        sendLine("ppst", [1.0, 4.0]);
        sendLine("ppx", [0.0, 4.0]);
    } else if (fx == 13) {
        // Stereo Ping-Pong Bounce Throw (1/8 or dotted 3/16)
        var pdt = (sp >= 0.5 ? 3.0 : 2.0) * stepMs;
        sendLine("edl", [pdt, 6.0]);
        sendLine("wowdep", [0.0, 5.0]);
        sendLine("elc", [5000.0, 5.0]);
        sendLine("ehc", [35.0, 5.0]);
        sendLine("efb", [0.58, 5.0]);
        sendLine("ppst", [0.0, 4.0]);
        sendLine("ppx", [1.0, 4.0]);
    } else if (fx == 14) {
        // Resonant Dub Regen Throw (band-passed 300..2500 Hz, swelling feedback)
        var ddt = (sp >= 0.5 ? 6.0 : 3.0) * stepMs;
        sendLine("edl", [ddt, 8.0]);
        sendLine("wowdep", [0.0015 * ddt, 8.0]);
        sendLine("elc", [2500.0, 5.0]);
        sendLine("ehc", [300.0, 5.0]);
        sendLine("efb", [0.52, 0.0, 0.86, L, 0.68, 40.0]);
        sendLine("ppst", [1.0, 4.0]);
        sendLine("ppx", [0.0, 4.0]);
    } else if (fx == 15) {
        // Pitch-Gliding Spiral Delay Throw (exponential delay sweep)
        var s0 = (sp >= 0.5 ? 3.0 : 0.5) * stepMs;
        var s1 = (sp >= 0.5 ? 0.5 : 3.0) * stepMs;
        var sPairs = [s0, 0.0], N = 10, sdt = L / N;
        for (var i = 1; i <= N; i++) {
            sPairs.push(s0 * Math.pow(s1 / s0, i / N), sdt);
        }
        sendLine("edl", sPairs);
        sendLine("wowdep", [0.0, 4.0]);
        sendLine("elc", [6000.0, 5.0]);
        sendLine("ehc", [40.0, 5.0]);
        sendLine("efb", [0.70, 5.0]);
        sendLine("ppst", [1.0, 4.0]);
        sendLine("ppx", [0.0, 4.0]);
    }

    // Self-closing short-lived throw envelope: opens in 3 ms, holds for throw duration, closes cleanly in 3 ms!
    var holdMs = Math.max(4.0, L - 6.0);
    sendLine("tgate", [0.0, 0.0, gatePeak, 3.0, gatePeak, holdMs, 0.0, 3.0]);
    sendLine("ewet", [clamp(P.wet, 0.0, 1.0), 4.0]);
    dlyActive = true;
}

function stepEngine(forceRedraw) {
    if (dead) return;
    var tNow = nowMs();
    var dtSec = lastTickMs > 0 ? clamp((tNow - lastTickMs) / 1000.0, 0.0, 0.1) : 0.008;
    lastTickMs = tNow;

    // Advance internal beat clock when Live transport is stopped so Fill now & live input always work
    if (!playing && dtSec > 0.0) {
        curBeat += dtSec * (bpm / 60.0);
    }

    var stepMs = (60000.0 / clamp(bpm, 40.0, 240.0)) / 4.0;
    var barMs = stepMs * 16.0;
    var posst = curBeat * 4.0;

    var cyc = Math.max(1, Math.floor(P.phrase)) * 16;
    var rel = posst - Math.floor(P.offset) * 16;
    var cidx = Math.floor(rel / cyc);
    var pin = rel - cidx * cyc;
    var wk = windowFor(cidx);
    var wwin = wk[0], lvl = wk[1];
    var tst = pin - (cyc - wwin);
    var inwin = (playing ? true : false) && rel >= 0.0 && tst >= 0.0;
    var fidx = cidx;
    var force = false;

    if (mstart >= 0.0 && posst >= mstart && posst < mstart + mlen) {
        inwin = true;
        tst = posst - mstart;
        wwin = mlen;
        lvl = clamp(Math.floor(P.level), 1, 3);
        fidx = 100000 + lastFill;
        force = true;
    } else if (mstart >= 0.0 && posst >= mstart + mlen) {
        mstart = -1.0;
        inwinPrev = false;
    }

    if (inwin && (!inwinPrev || dirtyParams)) {
        curSegs = pattern(P.mode, P.seed, fidx, wwin, lvl, Wt, P.chance, P.evolve, force);
        dirtyParams = false;
    }
    if (!inwin && inwinPrev) {
        if (insActive) resetInsertNeutral();
        if (dlyActive) closeThrowGate();
    }
    inwinPrev = inwin;

    var insSeg = null, dlySeg = null;
    if (inwin) {
        for (var i = 0; i < curSegs.length; i++) {
            var s = curSegs[i];
            if (tst >= s.start && tst < s.start + s.length) {
                if (isDelayFx(s.effect)) dlySeg = s;
                else insSeg = s;
            }
        }
    }

    if (insSeg) {
        var ikey = fidx + ":" + insSeg.start + ":" + insSeg.length + ":" + insSeg.effect + ":" + Math.round(insSeg.p * 100);
        if (ikey != activeInsKey) {
            activeInsKey = ikey;
            var remInsMs = (insSeg.start + insSeg.length - tst) * stepMs;
            programInsertSegment(insSeg, remInsMs, stepMs, barMs);
        }
    } else if (insActive) {
        resetInsertNeutral();
    }

    if (dlySeg) {
        var dkey = fidx + ":" + dlySeg.start + ":" + dlySeg.length + ":" + dlySeg.effect + ":" + Math.round(dlySeg.p * 100);
        if (dkey != activeDlyKey) {
            activeDlyKey = dkey;
            var remDlyMs = (dlySeg.start + dlySeg.length - tst) * stepMs;
            programDelayThrow(dlySeg, remDlyMs, stepMs);
        }
    } else if (dlyActive) {
        dlyActive = false;
        activeDlyKey = "";
    }

    uiPos = clamp(pin / cyc, 0.0, 1.0);
    uiFx = insSeg ? insSeg.effect : (dlySeg ? dlySeg.effect : 0);
    uiDlyFx = (insSeg && dlySeg) ? dlySeg.effect : 0;
    uiCidx = Math.max(0, cidx);
    if (forceRedraw || playing || mstart >= 0.0) mgraphics.redraw();
}

function tick() {
    if (dead) return;
    stepEngine(false);
}

function bang() {
    syncStaticDsp();
    bgTask.interval = 16;
    bgTask.repeat();
    stepEngine(true);
}

function loadbang() {
    syncStaticDsp();
    mgraphics.redraw();
}

function notifydeleted() {
    dead = true;
    bgTask.cancel();
}

function triggerFillNow(v) {
    lastFill = v;
    mstart = curBeat * 4.0;
    mlen = Math.max(4, Math.floor(P.where));
    inwinPrev = false;
    activeInsKey = "";
    activeDlyKey = "";
    stepEngine(true);
}

function onclick(x, y) {
    // Clicking the bottom strip also triggers an immediate Fill now for fast auditioning
    if (x >= W - 180 && y >= 18) {
        triggerFillNow(lastFill + 1);
    }
}

function anything() {
    var a = arrayfromargs(arguments);
    var m = messagename;
    if (m == "tick") {
        stepEngine(false);
        return;
    }
    if (m == "songbeat") {
        if (playing) curBeat = parseFloat(a[0]) || 0.0;
        return;
    }
    if (m == "playing") {
        playing = a[0] ? 1 : 0;
        mgraphics.redraw();
        return;
    }
    if (m == "tempo") {
        var tb = parseFloat(a[0]);
        if (tb >= 40.0 && tb <= 240.0) bpm = tb;
        return;
    }
    if (m == "fillnow") {
        var fv = Math.floor(a[0] || 0);
        if (!fillInited) {
            fillInited = true;
            lastFill = fv;
        } else if (fv != lastFill) {
            triggerFillNow(fv);
        }
        return;
    }
    if (m.indexOf("w_") == 0) {
        var i = WN.indexOf(m);
        if (i > 0) {
            Wt[i] = a[0];
            dirtyParams = true;
        }
    } else if (P.hasOwnProperty(m)) {
        P[m] = a[0];
        dirtyParams = true;
        if (m == "keeplows" || m == "wet") syncStaticDsp();
    }
    stepEngine(true);
    mgraphics.redraw();
}

function paint() {
    var g = mgraphics;
    g.set_source_rgba(0.12, 0.11, 0.10, 1); g.rectangle(0, 0, W, H); g.fill();
    var bars = Math.max(1, Math.floor(P.phrase)), x0 = 4, w = W - 8, y = 4, h = 12;
    var wk = windowFor(uiCidx), win = wk[0], cyc = bars * 16;
    g.set_source_rgba(0.25, 0.23, 0.20, 1); g.rectangle(x0, y, w, h); g.fill();
    var wx = x0 + w * (cyc - win) / cyc;
    g.set_source_rgba(0.55, 0.38, 0.12, 1); g.rectangle(wx, y, x0 + w - wx, h); g.fill();
    var segs = (mstart >= 0.0) ? curSegs : pattern(P.mode, P.seed, uiCidx, win, wk[1], Wt, P.chance, P.evolve, false);
    for (var i = 0; i < segs.length; i++) {
        var s = segs[i], sx = wx + (x0 + w - wx) * s.start / win, sw = (x0 + w - wx) * s.length / win;
        if (isDelayFx(s.effect)) g.set_source_rgba(0.38, 0.80, 0.95, 0.92);
        else g.set_source_rgba(1.0, 0.72, 0.25, 1);
        var sy = s.parallel ? (y + h - 4) : (y + 2);
        var sh = s.parallel ? 3 : (h - 4);
        g.rectangle(sx + 1, sy, Math.max(1, sw - 2), sh); g.fill();
    }
    g.set_source_rgba(0.6, 0.6, 0.6, 1);
    for (var b = 1; b < bars; b++) { var bx = x0 + w * b / bars; g.move_to(bx, y); g.line_to(bx, y + h); g.stroke(); }
    g.set_source_rgba(1, 1, 1, 1); var px = x0 + w * uiPos; g.move_to(px, y - 2); g.line_to(px, y + h + 2); g.stroke();
    g.select_font_face("Arial"); g.set_font_size(10);
    var mName = MODE_NAMES[clamp(Math.round(P.mode || 0), 0, 2)];
    var txt;
    if (uiFx > 0) {
        txt = "now [" + mName + "]: " + NAMES[uiFx] + (uiDlyFx > 0 ? (" + " + NAMES[uiDlyFx]) : "");
    } else if (segs.length) {
        txt = "next [" + mName + "]: " + segs.map(function (s) { return NAMES[s.effect]; }).join(" + ");
    } else {
        txt = "next [" + mName + "]: no fill";
    }
    g.set_source_rgba(0.90, 0.85, 0.75, 1); g.move_to(x0, y + h + 13); g.show_text(txt);
    g.set_source_rgba(0.65, 0.60, 0.52, 1); g.move_to(W - 116, y + h + 13); g.show_text("HypnoMix Turnaround");
}
"""

SEL = "live.thisdevice"


def _p(name, short, typ, lo, hi, init, enum=None, unit=None):
    v = {"parameter_longname": name, "parameter_shortname": short, "parameter_type": typ, "parameter_mmin": lo,
         "parameter_mmax": hi, "parameter_initial_enable": 1, "parameter_initial": [init]}
    if enum:
        v["parameter_enum"] = enum
    if unit is not None:
        v["parameter_unitstyle"] = unit
    return {"valueof": v}


def controls():
    """(controller param, live.* box fields, value map to send) for every control, in presentation order."""
    c = []
    def add(param, cls, label, rect, sat, mapping=None, label_rect=None, **kw):
        c.append(dict(param=param, cls=cls, label=label, rect=rect, sat=sat, mapping=mapping, label_rect=label_rect, kw=kw))
    y1, y2 = 4.0, 66.0
    add("phrase", "live.menu", "Cycle", [4, y1 + 14, 52, 15], _p("Cycle", "Cycle", 2, 0, 2, 0, ["4 bars", "8 bars", "16 bars"]), "4 8 16")
    add("where", "live.menu", "Where", [60, y1 + 14, 58, 15], _p("Where", "Where", 2, 0, 3, 2, ["1 beat", "2 beats", "1 bar", "2 bars"]), "4 8 16 32")
    add("grow", "live.text", "Grow", [122, y1 + 14, 40, 15], _p("Grow", "Grow", 2, 0, 1, 1, ["off", "on"]), None, mode=1, text="Grow", texton="Grow")
    add("level", "live.tab", "Level", [166, y1 + 14, 132, 15], _p("Level", "Level", 2, 0, 2, 1, ["Gentle", "Medium", "Wild"]), "1 2 3", num_lines_presentation=1)
    add("chance", "live.dial", "Chance", [302, y1, 44, 48], _p("Chance", "Chance", 0, 0.0, 100.0, 75.0, unit=5), "pct")
    add("wet", "live.dial", "Mix", [348, y1, 44, 48], _p("Mix", "Mix", 0, 0.0, 100.0, 100.0, unit=5), "pct")
    add("seed", "live.numbox", "Seed", [398, y1 + 14, 44, 15], _p("Seed", "Seed", 1, 0, 9999, 1, unit=0), None)
    add("evolve", "live.numbox", "Evolve", [446, y1 + 14, 40, 15], _p("Evolve", "Evolve", 1, 0, 64, 1, unit=0), None)
    add("offset", "live.numbox", "Offset", [490, y1 + 14, 40, 15], _p("Offset", "Offset", 1, 0, 64, 0, unit=0), None)
    add("keeplows", "live.text", "Keep lows", [534, y1 + 14, 52, 15], _p("Keep lows", "Lows", 2, 0, 1, 1, ["off", "on"]), None, mode=1, text="Lows", texton="Keep lows")
    add("fillnow", "live.text", "Fill now", [590, y1 + 14, 46, 15], _p("Fill now", "Fill", 2, 0, 1, 0, ["off", "on"]), "count", mode=0, text="Fill now", texton="Fill now")
    add("preset", "live.menu", "Preset", [42, y1 + 38, 130, 15],
        _p("Preset", "Preset", 2, 0, len(PRESET_MENU_ITEMS) - 1, 0, list(PRESET_MENU_ITEMS)),
        "preset", label_rect=[4, y1 + 38, 36, 15])
    add("mode", "live.menu", "Mode", [210, y1 + 38, 88, 15],
        _p("Mode", "Mode", 2, 0, len(MODE_MENU_ITEMS) - 1, 0, list(MODE_MENU_ITEMS)),
        None, label_rect=[176, y1 + 38, 32, 15])
    for i, (_, name, label, w) in enumerate(EFFECTS):
        if i < MAIN:
            rect = [4 + i * 57.5, y2, 50, 48]
        else:
            j = i - MAIN
            # 50 px wide: Live 12 writes "Tape echo" and "Ping-pong" about 46 px wide above the knob
            rect = [644 + (j % 4) * 57.5, y1 if j < 4 else y2, 50, 48]
        add(name, "live.dial", label, rect, _p(label + " weight", label, 1, 0, 10, w, unit=0), None)
    return c


def build_patch(patch):
    """Build the 100% Native Max/MSP Turnaround patcher (ZERO gen~)."""
    p = patch["patcher"]
    keep = [b for b in p["boxes"] if b["box"].get("text") in ("plugin~", "plugout~") or b["box"].get("text") == "Device vertical limit"]
    ids = {b["box"]["text"]: b["box"]["id"] for b in keep if b["box"].get("text") in ("plugin~", "plugout~")}
    plugin, plugout = ids["plugin~"], ids["plugout~"]
    lines = []

    def box(i, text, rect, nin, outs, **kw):
        return {"box": dict({"id": i, "maxclass": "newobj", "numinlets": nin, "numoutlets": len(outs), "outlettype": outs,
                             "patching_rect": [float(v) for v in rect], "text": text}, **kw)}

    def msgbox(i, text, rect):
        return {"box": {"id": i, "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""],
                        "patching_rect": [float(v) for v in rect], "text": text}}

    def line(a, ao, b, bi=0):
        lines.append({"patchline": {"source": [a, ao], "destination": [b, bi]}})

    boxes = list(keep)

    # --- 1. Transport, wall-clock qmetro, and jsui pattern/envelope controller ---
    boxes.append(box("t-dev", SEL, [260, 20, 86, 22], 1, ["bang", "int", "int"]))
    boxes.append(box("t-metro", "qmetro 8 @active 1", [260, 52, 118, 22], 2, ["bang"]))
    boxes.append(msgbox("t-tick", "tick", [390, 84, 34, 22]))
    boxes.append(box("t-sync", "plugsync~", [260, 84, 120, 22], 1,
                     ["int", "int", "int", "float", "list", "float", "float", "int", "int"]))
    boxes.append(box("t-pp", "prepend playing", [260, 116, 98, 22], 1, [""]))
    boxes.append(box("t-pt", "prepend tempo", [366, 116, 92, 22], 1, [""]))
    boxes.append(box("t-pb", "prepend songbeat", [466, 116, 106, 22], 1, [""]))
    boxes.append({"box": {"id": "t-ui", "maxclass": "jsui", "filename": JS_FILE, "border": 0, "numinlets": 1,
                          "numoutlets": 1, "outlettype": [""], "parameter_enable": 0,
                          "patching_rect": [260.0, 156.0, float(W), float(STRIP_H)], "presentation": 1,
                          "presentation_rect": [0.0, float(STRIP_Y), float(W), float(STRIP_H)]}})

    boxes.append(box("r-ins", "route " + " ".join(INS_ROUTES), [260, 210, 620, 22], 1, [""] * (len(INS_ROUTES) + 1)))
    boxes.append(box("r-dly", "route " + " ".join(DLY_ROUTES), [260, 240, 380, 22], 1, [""] * (len(DLY_ROUTES) + 1)))

    line("t-dev", 0, "t-metro", 0)
    line("t-dev", 0, "t-ui", 0)
    line("t-metro", 0, "t-sync", 0)
    line("t-metro", 0, "t-tick", 0)
    line("t-tick", 0, "t-ui", 0)
    line("t-sync", 0, "t-pp", 0); line("t-pp", 0, "t-ui", 0)
    line("t-sync", 5, "t-pt", 0); line("t-pt", 0, "t-ui", 0)
    line("t-sync", 6, "t-pb", 0); line("t-pb", 0, "t-ui", 0)
    line("t-ui", 0, "r-ins", 0)
    line("t-ui", 0, "r-dly", 0)

    r_ins_idx = {k: idx for idx, k in enumerate(INS_ROUTES)}
    r_dly_idx = {k: idx for idx, k in enumerate(DLY_ROUTES)}

    # --- 2. Native MSP Keep-Lows Crossover (150 Hz) ---
    boxes.append(box("dsp-xover-l", "cross~ 150.", [20, 280, 74, 22], 2, ["signal", "signal"]))
    boxes.append(box("dsp-xover-r", "cross~ 150.", [110, 280, 74, 22], 2, ["signal", "signal"]))
    boxes.append(box("dsp-kl", "line~ 1.", [200, 280, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-klinv", "line~ 0.", [264, 280, 56, 22], 2, ["signal", "bang"]))

    boxes.append(box("dsp-lo-l", "*~ 1.", [20, 312, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-lo-r", "*~ 1.", [70, 312, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-hp-l", "*~ 1.", [120, 312, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-hp-r", "*~ 1.", [170, 312, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fl-l", "*~ 0.", [220, 312, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fl-r", "*~ 0.", [270, 312, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-band-l", "+~", [120, 344, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-band-r", "+~", [170, 344, 34, 22], 2, ["signal"]))

    line("r-ins", r_ins_idx["kl"], "dsp-kl", 0)
    line("r-ins", r_ins_idx["klinv"], "dsp-klinv", 0)
    line(plugin, 0, "dsp-xover-l", 0); line(plugin, 1, "dsp-xover-r", 0)
    line("dsp-xover-l", 0, "dsp-lo-l", 0); line("dsp-kl", 0, "dsp-lo-l", 1)
    line("dsp-xover-r", 0, "dsp-lo-r", 0); line("dsp-kl", 0, "dsp-lo-r", 1)
    line("dsp-xover-l", 1, "dsp-hp-l", 0); line("dsp-kl", 0, "dsp-hp-l", 1)
    line("dsp-xover-r", 1, "dsp-hp-r", 0); line("dsp-kl", 0, "dsp-hp-r", 1)
    line(plugin, 0, "dsp-fl-l", 0); line("dsp-klinv", 0, "dsp-fl-l", 1)
    line(plugin, 1, "dsp-fl-r", 0); line("dsp-klinv", 0, "dsp-fl-r", 1)
    line("dsp-hp-l", 0, "dsp-band-l", 0); line("dsp-fl-l", 0, "dsp-band-l", 1)
    line("dsp-hp-r", 0, "dsp-band-r", 0); line("dsp-fl-r", 0, "dsp-band-r", 1)

    # --- 3. Native MSP Lookback Slicer / Time-Warp / Scratch / Jet Engine ---
    boxes.append(box("dsp-tapin-l", "tapin~ 12000", [120, 376, 82, 22], 1, ["tapconnect"]))
    boxes.append(box("dsp-tapin-r", "tapin~ 12000", [210, 376, 82, 22], 1, ["tapconnect"]))
    boxes.append(box("dsp-dl", "line~ 0.", [300, 376, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-lfo", "cycle~ 0.", [364, 376, 62, 22], 2, ["signal"]))
    boxes.append(box("dsp-lfobias", "+~ 1.", [364, 408, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-lfodep", "line~ 0.", [434, 376, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-lfomod", "*~ 0.", [414, 408, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-dltot", "+~", [300, 408, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-tapout-l", "tapout~ 0.", [120, 440, 68, 22], 1, ["signal"]))
    boxes.append(box("dsp-tapout-r", "tapout~ 0.", [210, 440, 68, 22], 1, ["signal"]))
    boxes.append(box("dsp-sgain", "line~ 1.", [300, 440, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-sliced-l", "*~ 1.", [120, 472, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-sliced-r", "*~ 1.", [210, 472, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-smix", "line~ 0.", [300, 472, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-sdry", "line~ 1.", [364, 472, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-sw-l", "*~ 0.", [120, 504, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-sw-r", "*~ 0.", [210, 504, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-sd-l", "*~ 1.", [68, 504, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-sd-r", "*~ 1.", [262, 504, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-sout-l", "+~", [120, 536, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-sout-r", "+~", [210, 536, 34, 22], 2, ["signal"]))

    line("dsp-band-l", 0, "dsp-tapin-l", 0); line("dsp-band-r", 0, "dsp-tapin-r", 0)
    line("r-ins", r_ins_idx["dl"], "dsp-dl", 0)
    line("r-ins", r_ins_idx["lfohz"], "dsp-lfo", 0)
    line("r-ins", r_ins_idx["lfoph"], "dsp-lfo", 1)
    line("r-ins", r_ins_idx["lfodep"], "dsp-lfodep", 0)
    line("r-ins", r_ins_idx["sgain"], "dsp-sgain", 0)
    line("r-ins", r_ins_idx["smix"], "dsp-smix", 0)
    line("r-ins", r_ins_idx["sdry"], "dsp-sdry", 0)
    line("dsp-lfo", 0, "dsp-lfobias", 0)
    line("dsp-lfobias", 0, "dsp-lfomod", 0); line("dsp-lfodep", 0, "dsp-lfomod", 1)
    line("dsp-dl", 0, "dsp-dltot", 0); line("dsp-lfomod", 0, "dsp-dltot", 1)
    line("dsp-tapin-l", 0, "dsp-tapout-l", 0); line("dsp-dltot", 0, "dsp-tapout-l", 0)
    line("dsp-tapin-r", 0, "dsp-tapout-r", 0); line("dsp-dltot", 0, "dsp-tapout-r", 0)
    line("dsp-tapout-l", 0, "dsp-sliced-l", 0); line("dsp-sgain", 0, "dsp-sliced-l", 1)
    line("dsp-tapout-r", 0, "dsp-sliced-r", 0); line("dsp-sgain", 0, "dsp-sliced-r", 1)
    line("dsp-sliced-l", 0, "dsp-sw-l", 0); line("dsp-smix", 0, "dsp-sw-l", 1)
    line("dsp-sliced-r", 0, "dsp-sw-r", 0); line("dsp-smix", 0, "dsp-sw-r", 1)
    line("dsp-band-l", 0, "dsp-sd-l", 0); line("dsp-sdry", 0, "dsp-sd-l", 1)
    line("dsp-band-r", 0, "dsp-sd-r", 0); line("dsp-sdry", 0, "dsp-sd-r", 1)
    line("dsp-sd-l", 0, "dsp-sout-l", 0); line("dsp-sw-l", 0, "dsp-sout-l", 1)
    line("dsp-sd-r", 0, "dsp-sout-r", 0); line("dsp-sw-r", 0, "dsp-sout-r", 1)

    # --- 4. Native MSP SVF Filter Sweep, Degrade Crush, and Gate/Drop ---
    boxes.append(box("dsp-ffreq", "line~ 18000.", [330, 536, 78, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-svf-l", "svf~ 18000. 0.42 Hz", [120, 568, 118, 22], 3, ["signal", "signal", "signal", "signal"]))
    boxes.append(box("dsp-svf-r", "svf~ 18000. 0.42 Hz", [250, 568, 118, 22], 3, ["signal", "signal", "signal", "signal"]))
    boxes.append(box("dsp-lpmix", "line~ 0.", [380, 568, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-hpmix", "line~ 0.", [444, 568, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-fdry", "line~ 1.", [508, 568, 56, 22], 2, ["signal", "bang"]))

    boxes.append(box("dsp-flp-l", "*~ 0.", [120, 600, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-flp-r", "*~ 0.", [250, 600, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fhp-l", "*~ 0.", [168, 600, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fhp-r", "*~ 0.", [298, 600, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fdr-l", "*~ 1.", [72, 600, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fdr-r", "*~ 1.", [346, 600, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fsum1-l", "+~", [140, 632, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-fsum1-r", "+~", [270, 632, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-fout-l", "+~", [120, 664, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-fout-r", "+~", [250, 664, 34, 22], 2, ["signal"]))

    line("r-ins", r_ins_idx["ffreq"], "dsp-ffreq", 0)
    line("r-ins", r_ins_idx["lpmix"], "dsp-lpmix", 0)
    line("r-ins", r_ins_idx["hpmix"], "dsp-hpmix", 0)
    line("r-ins", r_ins_idx["fdry"], "dsp-fdry", 0)
    line("dsp-sout-l", 0, "dsp-svf-l", 0); line("dsp-ffreq", 0, "dsp-svf-l", 1)
    line("dsp-sout-r", 0, "dsp-svf-r", 0); line("dsp-ffreq", 0, "dsp-svf-r", 1)
    line("dsp-svf-l", 0, "dsp-flp-l", 0); line("dsp-lpmix", 0, "dsp-flp-l", 1)
    line("dsp-svf-r", 0, "dsp-flp-r", 0); line("dsp-lpmix", 0, "dsp-flp-r", 1)
    line("dsp-svf-l", 1, "dsp-fhp-l", 0); line("dsp-hpmix", 0, "dsp-fhp-l", 1)
    line("dsp-svf-r", 1, "dsp-fhp-r", 0); line("dsp-hpmix", 0, "dsp-fhp-r", 1)
    line("dsp-sout-l", 0, "dsp-fdr-l", 0); line("dsp-fdry", 0, "dsp-fdr-l", 1)
    line("dsp-sout-r", 0, "dsp-fdr-r", 0); line("dsp-fdry", 0, "dsp-fdr-r", 1)
    line("dsp-flp-l", 0, "dsp-fsum1-l", 0); line("dsp-fhp-l", 0, "dsp-fsum1-l", 1)
    line("dsp-flp-r", 0, "dsp-fsum1-r", 0); line("dsp-fhp-r", 0, "dsp-fsum1-r", 1)
    line("dsp-fdr-l", 0, "dsp-fout-l", 0); line("dsp-fsum1-l", 0, "dsp-fout-l", 1)
    line("dsp-fdr-r", 0, "dsp-fout-r", 0); line("dsp-fsum1-r", 0, "dsp-fout-r", 1)

    boxes.append(box("dsp-deg-l", "degrade~ 0.125 7", [120, 696, 102, 22], 3, ["signal"]))
    boxes.append(box("dsp-deg-r", "degrade~ 0.125 7", [250, 696, 102, 22], 3, ["signal"]))
    boxes.append(box("dsp-cmix", "line~ 0.", [364, 696, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-cdry", "line~ 1.", [428, 696, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-cw-l", "*~ 0.", [120, 728, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-cw-r", "*~ 0.", [250, 728, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-cd-l", "*~ 1.", [72, 728, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-cd-r", "*~ 1.", [300, 728, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-cout-l", "+~", [120, 760, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-cout-r", "+~", [250, 760, 34, 22], 2, ["signal"]))

    boxes.append(box("dsp-ggain", "line~ 1.", [364, 760, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-fxhi-l", "*~ 1.", [120, 792, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fxhi-r", "*~ 1.", [250, 792, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-wetfull-l", "+~", [120, 824, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-wetfull-r", "+~", [250, 824, 34, 22], 2, ["signal"]))

    boxes.append(box("dsp-amt", "line~ 0.", [364, 824, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-dry", "line~ 1.", [428, 824, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-mwet-l", "*~ 0.", [120, 856, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-mwet-r", "*~ 0.", [250, 856, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-mdry-l", "*~ 1.", [68, 856, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-mdry-r", "*~ 1.", [300, 856, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-main-l", "+~", [120, 888, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-main-r", "+~", [250, 888, 34, 22], 2, ["signal"]))

    line("r-ins", r_ins_idx["csr"], "dsp-deg-l", 1); line("r-ins", r_ins_idx["csr"], "dsp-deg-r", 1)
    line("r-ins", r_ins_idx["cmix"], "dsp-cmix", 0)
    line("r-ins", r_ins_idx["cdry"], "dsp-cdry", 0)
    line("r-ins", r_ins_idx["ggain"], "dsp-ggain", 0)
    line("r-ins", r_ins_idx["amt"], "dsp-amt", 0)
    line("r-ins", r_ins_idx["dry"], "dsp-dry", 0)

    line("dsp-fout-l", 0, "dsp-deg-l", 0); line("dsp-fout-r", 0, "dsp-deg-r", 0)
    line("dsp-deg-l", 0, "dsp-cw-l", 0); line("dsp-cmix", 0, "dsp-cw-l", 1)
    line("dsp-deg-r", 0, "dsp-cw-r", 0); line("dsp-cmix", 0, "dsp-cw-r", 1)
    line("dsp-fout-l", 0, "dsp-cd-l", 0); line("dsp-cdry", 0, "dsp-cd-l", 1)
    line("dsp-fout-r", 0, "dsp-cd-r", 0); line("dsp-cdry", 0, "dsp-cd-r", 1)
    line("dsp-cd-l", 0, "dsp-cout-l", 0); line("dsp-cw-l", 0, "dsp-cout-l", 1)
    line("dsp-cd-r", 0, "dsp-cout-r", 0); line("dsp-cw-r", 0, "dsp-cout-r", 1)
    line("dsp-cout-l", 0, "dsp-fxhi-l", 0); line("dsp-ggain", 0, "dsp-fxhi-l", 1)
    line("dsp-cout-r", 0, "dsp-fxhi-r", 0); line("dsp-ggain", 0, "dsp-fxhi-r", 1)
    line("dsp-lo-l", 0, "dsp-wetfull-l", 0); line("dsp-fxhi-l", 0, "dsp-wetfull-l", 1)
    line("dsp-lo-r", 0, "dsp-wetfull-r", 0); line("dsp-fxhi-r", 0, "dsp-wetfull-r", 1)
    line("dsp-wetfull-l", 0, "dsp-mwet-l", 0); line("dsp-amt", 0, "dsp-mwet-l", 1)
    line("dsp-wetfull-r", 0, "dsp-mwet-r", 0); line("dsp-amt", 0, "dsp-mwet-r", 1)
    line(plugin, 0, "dsp-mdry-l", 0); line("dsp-dry", 0, "dsp-mdry-l", 1)
    line(plugin, 1, "dsp-mdry-r", 0); line("dsp-dry", 0, "dsp-mdry-r", 1)
    line("dsp-mdry-l", 0, "dsp-main-l", 0); line("dsp-mwet-l", 0, "dsp-main-l", 1)
    line("dsp-mdry-r", 0, "dsp-main-r", 0); line("dsp-mwet-r", 0, "dsp-main-r", 1)

    # --- 5. Dedicated Stereo Multi-Mode Delay / Echo Throw Engine ---
    boxes.append(box("dsp-tgate", "line~ 0.", [600, 280, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-edl", "line~ 375.", [664, 280, 64, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-wow", "cycle~ 0.7", [736, 280, 68, 22], 2, ["signal"]))
    boxes.append(box("dsp-wowdep", "line~ 0.", [812, 280, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-elc", "line~ 4000.", [600, 312, 70, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-ehc", "line~ 20.", [678, 312, 62, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-efb", "line~ 0.45", [748, 312, 64, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-ppst", "line~ 1.", [820, 312, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-ppx", "line~ 0.", [884, 312, 56, 22], 2, ["signal", "bang"]))
    boxes.append(box("dsp-ewet", "line~ 1.", [948, 312, 56, 22], 2, ["signal", "bang"]))

    boxes.append(box("dsp-ein-l", "*~ 0.", [600, 352, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-ein-r", "*~ 0.", [652, 352, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-esum", "+~", [704, 352, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-emono", "*~ 0.5", [746, 352, 46, 22], 2, ["signal"]))

    boxes.append(box("dsp-in-stl", "*~ 1.", [600, 388, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-in-ppl", "*~ 0.", [650, 388, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-in-str", "*~ 1.", [700, 388, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fbl-st", "*~ 1.", [750, 388, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fbr-pp", "*~ 0.", [800, 388, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fbr-st", "*~ 1.", [850, 388, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-fbl-pp", "*~ 0.", [900, 388, 42, 22], 2, ["signal"]))

    boxes.append(box("dsp-esrc-l", "+~", [600, 424, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-efb-l", "+~", [750, 424, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-etap-in-l", "+~", [600, 456, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-efb-r", "+~", [850, 424, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-etap-in-r", "+~", [700, 456, 34, 22], 2, ["signal"]))

    boxes.append(box("dsp-etapin-l", "tapin~ 5000", [600, 488, 76, 22], 1, ["tapconnect"]))
    boxes.append(box("dsp-etapin-r", "tapin~ 5000", [700, 488, 76, 22], 1, ["tapconnect"]))
    boxes.append(box("dsp-wowmod", "*~ 0.", [800, 488, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-edltot", "+~", [850, 488, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-etapout-l", "tapout~ 375.", [600, 524, 78, 22], 1, ["signal"]))
    boxes.append(box("dsp-etapout-r", "tapout~ 375.", [700, 524, 78, 22], 1, ["signal"]))

    boxes.append(box("dsp-elp-l", "svf~ 4000. 0.22 Hz", [600, 560, 114, 22], 3, ["signal", "signal", "signal", "signal"]))
    boxes.append(box("dsp-elp-r", "svf~ 4000. 0.22 Hz", [724, 560, 114, 22], 3, ["signal", "signal", "signal", "signal"]))
    boxes.append(box("dsp-ehp-l", "svf~ 20. 0.22 Hz", [600, 596, 106, 22], 3, ["signal", "signal", "signal", "signal"]))
    boxes.append(box("dsp-ehp-r", "svf~ 20. 0.22 Hz", [724, 596, 106, 22], 3, ["signal", "signal", "signal", "signal"]))
    boxes.append(box("dsp-efbg-l", "*~ 0.45", [600, 632, 52, 22], 2, ["signal"]))
    boxes.append(box("dsp-efbg-r", "*~ 0.45", [724, 632, 52, 22], 2, ["signal"]))
    boxes.append(box("dsp-esat-l", "tanh~", [600, 668, 42, 22], 1, ["signal"]))
    boxes.append(box("dsp-esat-r", "tanh~", [724, 668, 42, 22], 1, ["signal"]))

    boxes.append(box("dsp-eret-l", "*~ 1.", [600, 720, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-eret-r", "*~ 1.", [724, 720, 42, 22], 2, ["signal"]))
    boxes.append(box("dsp-sum-l", "+~", [120, 924, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-sum-r", "+~", [250, 924, 34, 22], 2, ["signal"]))
    boxes.append(box("dsp-clip-l", "clip~ -1.25 1.25", [120, 956, 98, 22], 3, ["signal"]))
    boxes.append(box("dsp-clip-r", "clip~ -1.25 1.25", [250, 956, 98, 22], 3, ["signal"]))

    line("r-dly", r_dly_idx["tgate"], "dsp-tgate", 0)
    line("r-dly", r_dly_idx["edl"], "dsp-edl", 0)
    line("r-dly", r_dly_idx["wowdep"], "dsp-wowdep", 0)
    line("r-dly", r_dly_idx["elc"], "dsp-elc", 0)
    line("r-dly", r_dly_idx["ehc"], "dsp-ehc", 0)
    line("r-dly", r_dly_idx["efb"], "dsp-efb", 0)
    line("r-dly", r_dly_idx["ppst"], "dsp-ppst", 0)
    line("r-dly", r_dly_idx["ppx"], "dsp-ppx", 0)
    line("r-dly", r_dly_idx["ewet"], "dsp-ewet", 0)

    line("dsp-fxhi-l", 0, "dsp-ein-l", 0); line("dsp-tgate", 0, "dsp-ein-l", 1)
    line("dsp-fxhi-r", 0, "dsp-ein-r", 0); line("dsp-tgate", 0, "dsp-ein-r", 1)
    line("dsp-ein-l", 0, "dsp-esum", 0); line("dsp-ein-r", 0, "dsp-esum", 1)
    line("dsp-esum", 0, "dsp-emono", 0)

    line("dsp-ein-l", 0, "dsp-in-stl", 0); line("dsp-ppst", 0, "dsp-in-stl", 1)
    line("dsp-emono", 0, "dsp-in-ppl", 0); line("dsp-ppx", 0, "dsp-in-ppl", 1)
    line("dsp-ein-r", 0, "dsp-in-str", 0); line("dsp-ppst", 0, "dsp-in-str", 1)
    line("dsp-esat-l", 0, "dsp-fbl-st", 0); line("dsp-ppst", 0, "dsp-fbl-st", 1)
    line("dsp-esat-r", 0, "dsp-fbr-pp", 0); line("dsp-ppx", 0, "dsp-fbr-pp", 1)
    line("dsp-esat-r", 0, "dsp-fbr-st", 0); line("dsp-ppst", 0, "dsp-fbr-st", 1)
    line("dsp-esat-l", 0, "dsp-fbl-pp", 0); line("dsp-ppx", 0, "dsp-fbl-pp", 1)

    line("dsp-in-stl", 0, "dsp-esrc-l", 0); line("dsp-in-ppl", 0, "dsp-esrc-l", 1)
    line("dsp-fbl-st", 0, "dsp-efb-l", 0); line("dsp-fbr-pp", 0, "dsp-efb-l", 1)
    line("dsp-esrc-l", 0, "dsp-etap-in-l", 0); line("dsp-efb-l", 0, "dsp-etap-in-l", 1)
    line("dsp-fbr-st", 0, "dsp-efb-r", 0); line("dsp-fbl-pp", 0, "dsp-efb-r", 1)
    line("dsp-in-str", 0, "dsp-etap-in-r", 0); line("dsp-efb-r", 0, "dsp-etap-in-r", 1)

    line("dsp-etap-in-l", 0, "dsp-etapin-l", 0); line("dsp-etap-in-r", 0, "dsp-etapin-r", 0)
    line("dsp-wow", 0, "dsp-wowmod", 0); line("dsp-wowdep", 0, "dsp-wowmod", 1)
    line("dsp-edl", 0, "dsp-edltot", 0); line("dsp-wowmod", 0, "dsp-edltot", 1)
    line("dsp-etapin-l", 0, "dsp-etapout-l", 0); line("dsp-edltot", 0, "dsp-etapout-l", 0)
    line("dsp-etapin-r", 0, "dsp-etapout-r", 0); line("dsp-edltot", 0, "dsp-etapout-r", 0)

    line("dsp-etapout-l", 0, "dsp-elp-l", 0); line("dsp-elc", 0, "dsp-elp-l", 1)
    line("dsp-etapout-r", 0, "dsp-elp-r", 0); line("dsp-elc", 0, "dsp-elp-r", 1)
    line("dsp-elp-l", 0, "dsp-ehp-l", 0); line("dsp-ehc", 0, "dsp-ehp-l", 1)
    line("dsp-elp-r", 0, "dsp-ehp-r", 0); line("dsp-ehc", 0, "dsp-ehp-r", 1)
    line("dsp-ehp-l", 1, "dsp-efbg-l", 0); line("dsp-efb", 0, "dsp-efbg-l", 1)
    line("dsp-ehp-r", 1, "dsp-efbg-r", 0); line("dsp-efb", 0, "dsp-efbg-r", 1)
    line("dsp-efbg-l", 0, "dsp-esat-l", 0); line("dsp-efbg-r", 0, "dsp-esat-r", 0)

    line("dsp-ehp-l", 1, "dsp-eret-l", 0); line("dsp-ewet", 0, "dsp-eret-l", 1)
    line("dsp-ehp-r", 1, "dsp-eret-r", 0); line("dsp-ewet", 0, "dsp-eret-r", 1)

    line("dsp-main-l", 0, "dsp-sum-l", 0); line("dsp-eret-l", 0, "dsp-sum-l", 1)
    line("dsp-main-r", 0, "dsp-sum-r", 0); line("dsp-eret-r", 0, "dsp-sum-r", 1)
    line("dsp-sum-l", 0, "dsp-clip-l", 0); line("dsp-sum-r", 0, "dsp-clip-r", 0)
    line("dsp-clip-l", 0, plugout, 0); line("dsp-clip-r", 0, plugout, 1)

    # --- 6. Live UI controls -> value map -> prepend <param> -> jsui controller ---
    for n, c in enumerate(controls()):
        bid, x = f"c-{c['param']}", 1080.0 + (n % 6) * 150
        yy = 20.0 + (n // 6) * 120
        b = {"id": bid, "maxclass": c["cls"], "numinlets": 1, "numoutlets": 2, "outlettype": ["", ""], "parameter_enable": 1,
             "patching_rect": [x, yy, float(c["rect"][2]), float(c["rect"][3])], "presentation": 1,
             "presentation_rect": [float(v) for v in c["rect"]],
             "saved_attribute_attributes": c["sat"], "varname": c["sat"]["valueof"]["parameter_longname"]}
        if c["cls"] == "live.dial":
            b.update(numoutlets=2, outlettype=["", "float"])
        if c["cls"] in ("live.menu", "live.tab"):
            b.update(numoutlets=3, outlettype=["", "", "float"])
        if c["cls"] == "live.numbox":
            b.update(numoutlets=2, outlettype=["", "float"])
        b.update(c["kw"])
        boxes.append({"box": b})
        m = c["mapping"]
        if m != "preset":
            src = bid
            if m == "pct":
                boxes.append(box(bid + "-m", "/ 100.", [x, yy + 60, 40.0, 22.0], 2, ["float"]))
                line(src, 0, bid + "-m", 0)
                src = bid + "-m"
            elif m == "count":
                boxes.append(box(bid + "-m", "counter", [x, yy + 60, 60.0, 22.0], 5, ["int", "", "", "int"]))
                boxes.append(box(bid + "-s", "sel 1", [x, yy + 30, 36.0, 22.0], 2, ["bang", ""]))
                line(src, 0, bid + "-s", 0)
                line(bid + "-s", 0, bid + "-m", 0)
                src = bid + "-m"
            elif m:
                boxes.append(box(bid + "-m", f"sel {' '.join(str(i) for i in range(len(m.split())))}",
                                 [x, yy + 30, 80.0, 22.0], 1, ["bang"] * len(m.split()) + [""]))
                for i, val in enumerate(m.split()):
                    boxes.append(msgbox(f"{bid}-v{i}", val, [x + 30 * i, yy + 60, 28.0, 22.0]))
                    line(bid + "-m", i, f"{bid}-v{i}", 0)
                src = None
            boxes.append(box(bid + "-p", f"prepend {c['param']}", [x, yy + 90, 110.0, 22.0], 1, [""]))
            if src:
                line(src, 0, bid + "-p", 0)
            else:
                for i in range(len(m.split())):
                    line(f"{bid}-v{i}", 0, bid + "-p", 0)
            line(bid + "-p", 0, "t-ui", 0)
        if c["cls"] != "live.dial":
            lrect = [float(v) for v in c["label_rect"]] if c["label_rect"] else [
                float(c["rect"][0]), float(c["rect"][1]) - 13.0, float(c["rect"][2]), 13.0
            ]
            boxes.append({"box": {"id": bid + "-lab", "maxclass": "live.comment", "text": c["label"], "numinlets": 1, "numoutlets": 0,
                                  "fontsize": 9.0, "patching_rect": [x, yy - 16, lrect[2], 15.0], "presentation": 1,
                                  "presentation_rect": lrect}})

    # --- 7. Preset recall (indices 1..16 from turnaround_fx.PRESETS) + revert to Custom (0) on manual edits ---
    px, py = 1080.0, 780.0
    boxes.append(box("p-in-gate", "gate 1 0", [px, py - 24.0, 60.0, 22.0], 2, [""]))
    boxes.append(box("p-trig", "t 1 i 0", [px, py, 60.0, 22.0], 1, ["int", "int", "int"]))
    boxes.append(box("p-sel", f"sel {' '.join(str(i) for i in range(1, len(PRESET_NAMES) + 1))}",
                     [px + 80.0, py, 260.0, 22.0], 1, ["bang"] * len(PRESET_NAMES) + [""]))
    unpack_args = " ".join("0." if nm in PRESET_FLOAT_PARAMS else "0" for nm in PRESET_TARGET_PARAMS)
    unpack_outs = ["float" if nm in PRESET_FLOAT_PARAMS else "int" for nm in PRESET_TARGET_PARAMS]
    boxes.append(box("p-unpack", f"unpack {unpack_args}", [px + 80.0, py + 210.0, 560.0, 22.0], 1, unpack_outs))
    boxes.append(box("p-gate", "gate 1 0", [px, py + 60.0, 60.0, 22.0], 2, [""]))
    boxes.append(box("p-init-defer", "deferlow", [px, py - 52.0, 60.0, 22.0], 1, [""]))
    boxes.append(msgbox("p-init-open", "1", [px + 70.0, py - 52.0, 28.0, 22.0]))
    boxes.append(msgbox("p-custom", "set 0", [px, py + 95.0, 42.0, 22.0]))

    line("t-dev", 0, "p-init-defer", 0)
    line("p-init-defer", 0, "p-init-open", 0)
    line("p-init-open", 0, "p-in-gate", 0)
    line("p-init-open", 0, "p-gate", 0)
    line("c-preset", 0, "p-in-gate", 1)
    line("p-in-gate", 0, "p-trig", 0)
    line("p-trig", 2, "p-gate", 0)
    line("p-trig", 1, "p-sel", 0)
    line("p-trig", 0, "p-gate", 0)
    for k, pname in enumerate(PRESET_NAMES, 1):
        vals = preset_control_values(pname)
        msg = " ".join(_fmt_max_val(nm, vals[nm]) for nm in PRESET_TARGET_PARAMS)
        mid = f"p-msg-{k}"
        boxes.append(msgbox(mid, msg, [px + 80.0, py + 26.0 + (k - 1) * 11.0, 380.0, 22.0]))
        line("p-sel", k - 1, mid, 0)
        line(mid, 0, "p-unpack", 0)
    for j, nm in enumerate(PRESET_TARGET_PARAMS):
        line("p-unpack", j, f"c-{nm}", 0)
        line(f"c-{nm}", 0, "p-gate", 1)
    line("p-gate", 0, "p-custom", 0)
    line("p-custom", 0, "c-preset", 0)

    p["boxes"] = boxes
    p["lines"] = lines
    p["openinpresentation"] = 1
    p["devicewidth"] = float(W)
    p["description"] = "HypnoMix Turnaround: predictable drum fills, glitches, and echo throws at the end of every phrase"
    return patch


def is_turnaround_device(name):
    """Return True if *name* refers to the Turnaround device under either its current or legacy name."""
    s = str(name).strip()
    if s.lower().endswith(".amxd"):
        s = s[:-5]
    return s in DEVICE_NAMES


def find_turnaround_device(base):
    """Find the Turnaround .amxd under *base* (a Max Audio Effect folder, User Library, or direct folder).

    Accepts both the current name ("HypnoMix Turnaround") and the legacy name ("Hypnomix Turnaround").
    Returns the Path to the .amxd file, or None if not found.
    """
    base = Path(base).expanduser()
    roots = [base, base / "Presets" / "Audio Effects" / "Max Audio Effect"]
    for root in roots:
        for dname in DEVICE_NAMES:
            for fname in (f"{dname}.amxd", DEVICE_FILE, OLD_DEVICE_FILE):
                cand = root / dname / fname
                if cand.is_file():
                    return cand
        for fname in (DEVICE_FILE, OLD_DEVICE_FILE):
            cand = root / fname
            if cand.is_file():
                return cand
    return None


def _same_path(a, b):
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def _rename_case_in_place(old_path, new_path):
    """Update the on-disk casing of *old_path* to *new_path* on a case-insensitive filesystem."""
    try:
        entries = os.listdir(old_path.parent)
    except OSError:
        return
    if old_path.name in entries and new_path.name not in entries:
        os.rename(old_path, new_path)


def _legacy_copy(out):
    """Check for an existing legacy copy beside *out* without deleting it."""
    if out.name == DEVICE_NAME:
        old_dir = out.parent / OLD_DEVICE_NAME
        if old_dir.exists():
            if _same_path(old_dir, out):
                _rename_case_in_place(old_dir, out)
                old_file = out / OLD_DEVICE_FILE
                new_file = out / DEVICE_FILE
                if _same_path(old_file, new_file):
                    _rename_case_in_place(old_file, new_file)
                return None
            return old_dir
    old_file = out / OLD_DEVICE_FILE
    new_file = out / DEVICE_FILE
    if old_file.exists():
        if _same_path(old_file, new_file):
            _rename_case_in_place(old_file, new_file)
            return None
        return old_file
    return None


def build(out, tpl=None):
    tpl = Path(tpl) if tpl else D.template()
    if not tpl or not tpl.exists():
        raise FileNotFoundError("could not find Live's blank Max Audio Effect (is Ableton Live with Max for Live installed?); "
                                "pass --template PATH to a 'Max Audio Effect.amxd'")
    head, patch = D.read_amxd(tpl)
    out = Path(out).expanduser()
    _legacy_copy(out)
    out.mkdir(parents=True, exist_ok=True)
    js = (JS.replace("__W__", str(W)).replace("__H__", str(STRIP_H)).replace("__NE__", str(NE))
          .replace("__NAMES__", json.dumps([""] + [NAMES_LONG.get(n, l) for _, n, l, _ in EFFECTS]))
          .replace("__WT__", json.dumps([0] + [w for _, _, _, w in EFFECTS]))
          .replace("__WN__", json.dumps([""] + [n for _, n, _, _ in EFFECTS])))
    (out / JS_FILE).write_text(js, encoding="utf-8")
    D.write_amxd(out / DEVICE_FILE, head, build_patch(patch))
    return out


def main():
    ap = argparse.ArgumentParser(prog="hypnomix turnarounddevice", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="folder to write into (default: your Live User Library)")
    ap.add_argument("--template", help="a blank 'Max Audio Effect.amxd' (default: the one inside your Live)")
    a = ap.parse_args()
    from hypnomix.install import user_library, user_library_words
    lib = user_library()
    out = Path(a.out).expanduser() if a.out else (lib / "Presets" / "Audio Effects" / "Max Audio Effect" / DEVICE_NAME)
    if not a.out and not lib.is_dir():
        sys.exit(f"no Live User Library at {user_library_words()}: say where to write with --out FOLDER")
    try:
        od = build(out, a.template)
    except (FileNotFoundError, ValueError) as e:   # ValueError: the template is not a blank Max device (read_amxd)
        sys.exit(str(e))
    old_left = _legacy_copy(out)
    print(f"wrote {od / DEVICE_FILE}\n      {od / JS_FILE}   (keep the two together)")
    if old_left is not None:
        print(f"left existing {old_left} in place so saved Live sets still open.")
    print(f"In Live: drag {DEVICE_NAME} onto a track or group that plays a loop, and press play.")


if __name__ == "__main__":
    main()
