#!/usr/bin/env python3
"""Make the HypnoMix Groove Drummer Max for Live MIDI device: real-time session drummer, seed groove
extractor, and 1-click full-song arrangement builder inside Ableton Live.

  python -m hypnomix.app.groovedrummerdevice                 write into your Live User Library
  python -m hypnomix.app.groovedrummerdevice --out FOLDER    write into a custom folder

Drag "HypnoMix Groove Drummer" (User Library -> Presets -> MIDI Effects -> Max MIDI Effect ->
HypnoMix Groove Drummer) onto any MIDI track in Live ahead of a Drum Rack (or onto an empty MIDI track):

  1. Live Session Drummer: press Play in Live and it plays humanized studio grooves, ghost notes,
     laid-back pocket micro-timing, and automatic 4/8-bar phrase turnarounds in real time.
  2. Seed From Clip: capture any selected MIDI clip (100% standalone) or recorded Audio drum clip
     (extracting 3-band Groove DNA and optionally slicing one-shot drum samples from the audio).
  3. Build Full Song: one click lays out named, colored section MIDI clips (Intro, Verse, Pre-Chorus,
     Chorus, Bridge, Outro) with section-transition fills onto the Arrangement timeline using safe
     Task-stepped LiveAPI calls.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from pathlib import Path

from hypnomix.app import device as D
from hypnomix.session import groove_drummer as GD

DEVICE_NAME = "HypnoMix Groove Drummer"
AMXD_FILE = f"{DEVICE_NAME}.amxd"
JS_FILE = "hypnomix_groove_drummer.js"

W, H = 740, 169
DEFAULT_PORT = D.DEFAULT_PORT

STYLE_ITEMS = [GD.STYLES[k]["label"] for k in GD.STYLE_ORDER]
STYLE_SHORT = [
    "Indie Pocket", "Neo-Soul", "Boom Bap", "70s Funk", "Deep House", "Psych Motorik",
    "Lo-Fi Tape", "Modern Pop", "Breakbeat", "Half-Time", "60s Soul", "Slow Ballad",
]
ARR_KEYS = list(GD.ARRANGEMENT_ORDER)
ARR_ITEMS = ["Full Song (64b)", "Jam Sketch (48b)", "Short Hook (24b)", "Endless (32b)"]
SEED_SOURCE_ITEMS = ["None / Fresh", "Selected MIDI Clip", "Selected Audio Clip"]
KIT_MODE_ITEMS = ["Keep Track Kit", "Pull Samples From Audio", "New Kit (Groove Only)"]
KIT_PRESET_KEYS = list(GD.KIT_PRESET_ORDER)
KIT_PRESET_ITEMS = [GD.BUILTIN_KIT_PRESETS[k]["label"] for k in KIT_PRESET_KEYS]

# Pure-JSON Max MIDI Effect header ('mmmm' = 1835887981) used if Live is not installed on a test runner
FALLBACK_MIDI_HEAD = b"ampf\x04\x00\x00\x00mmmmmeta\x04\x00\x00\x00\x00\x00\x00\x00"


def app_port() -> int:
    return D.app_port()


def midi_template() -> Path | None:
    hits = (
        sorted(glob.glob("/Applications/Ableton Live*.app/Contents/App-Resources/Misc/Max Devices/Max MIDI Effect.amxd"))
        + sorted(glob.glob("C:/ProgramData/Ableton/Live*/Resources/Misc/Max Devices/Max MIDI Effect.amxd"))
    )
    return Path(hits[-1]) if hits else None


def _fallback_midi_patch() -> dict:
    return {
        "patcher": {
            "fileversion": 1,
            "appversion": {"major": 8, "minor": 5, "revision": 0, "architecture": "x64", "modernui": 1},
            "classnamespace": "box",
            "rect": [65.0, 399.0, float(W), 260.0],
            "openrect": [0.0, 0.0, 0.0, float(H)],
            "bglocked": 0,
            "openinpresentation": 1,
            "default_fontsize": 10.0,
            "default_fontface": 0,
            "default_fontname": "Arial Bold",
            "gridonopen": 1,
            "gridsize": [8.0, 8.0],
            "gridsnaponopen": 1,
            "objectsnaponopen": 1,
            "statusbarvisible": 2,
            "toolbarvisible": 1,
            "devicewidth": float(W),
            "description": "",
            "title": "Max MIDI Effect",
            "boxes": [
                {
                    "box": {
                        "fontname": "Arial",
                        "fontsize": 11.0,
                        "hidden": 1,
                        "id": "obj-9",
                        "maxclass": "comment",
                        "numinlets": 1,
                        "numoutlets": 0,
                        "patching_rect": [0.0, 170.0, 133.0, 20.0],
                        "text": "Device vertical limit",
                    }
                },
                {
                    "box": {
                        "fontname": "Arial Bold",
                        "fontsize": 10.0,
                        "id": "obj-1",
                        "maxclass": "newobj",
                        "numinlets": 1,
                        "numoutlets": 1,
                        "outlettype": ["int"],
                        "patching_rect": [48.0, 34.0, 40.0, 20.0],
                        "text": "midiin",
                    }
                },
                {
                    "box": {
                        "fontname": "Arial Bold",
                        "fontsize": 10.0,
                        "id": "obj-2",
                        "maxclass": "newobj",
                        "numinlets": 1,
                        "numoutlets": 0,
                        "patching_rect": [48.0, 114.0, 47.0, 20.0],
                        "text": "midiout",
                    }
                },
            ],
            "lines": [{"patchline": {"source": ["obj-1", 0], "destination": ["obj-2", 0]}}],
            "dependency_cache": [],
            "latency": 0,
            "project": {
                "version": 1,
                "amxdtype": 1835887981,
                "readonly": 0,
                "devpathtype": 0,
                "devpath": ".",
            },
            "autosave": 0,
        }
    }


def _param_spec(longname: str, shortname: str, ptype: int, mmin: float, mmax: float, init: float, enum=None, unit: int = 0) -> dict:
    v: dict = {
        "parameter_longname": longname,
        "parameter_shortname": shortname,
        "parameter_type": ptype,
        "parameter_mmin": float(mmin),
        "parameter_mmax": float(mmax),
        "parameter_initial_enable": 1,
        "parameter_initial": [init],
        "parameter_unitstyle": unit,
    }
    if enum is not None:
        v["parameter_enum"] = list(enum)
        v.pop("parameter_mmin", None)
    return {"valueof": v}


# ---------------------------------------------------------------------------
# Self-Contained ES5 Max for Live jsui Engine + UI + Safe LiveAPI Song Builder
# ---------------------------------------------------------------------------
JS = r"""// HypnoMix Groove Drummer (jsui, ES5): standalone real-time session drummer, seed groove analyzer,
// and safe Task-stepped Arrangement song builder for Live.
autowatch = 1;
inlets = 1;
outlets = 2;

if (typeof mgraphics != "undefined") {
    mgraphics.init();
    mgraphics.relative_coords = 0;
    mgraphics.autofill = 0;
}

var BASE = "http://127.0.0.1:__PORT__";
var W = __W__, H = __H__;
var STYLES_DATA = __STYLES_JSON__;
var STYLE_KEYS = __STYLE_KEYS_JSON__;
var ARR_DATA = __ARR_JSON__;
var ARR_KEYS = __ARR_KEYS_JSON__;
var KIT_PRESETS = __KIT_PRESETS_JSON__;

var KICK = 36, RIM = 37, SNARE = 38, CLAP = 39, TOM_LOW = 41, HAT_CLOSED = 42,
    HAT_PEDAL = 44, TOM_MID = 45, HAT_OPEN = 46, TOM_HIGH = 48, CRASH = 49, RIDE = 51, TAMB = 54;

var HAND_PRIORITY = {49: 100, 38: 92, 37: 88, 39: 86, 41: 82, 45: 80, 48: 78, 46: 72, 51: 70, 42: 60, 54: 52};
var HAT_CURVE = [1.00, 0.58, 0.79, 0.64];

var XY_RECT = {x: 8, y: 24, w: 152, h: 112};

var st = {
    ready: false,
    playing: false,
    livePlay: true,
    bpm: 98.0,
    songBeat: 0.0,
    lastTriggeredStep: -1,
    lastBarCached: -1,
    cachedBarNotes: [],
    activeGrid: [[], [], [], []],
    fillArmed: false,
    styleIdx: 0,
    arrIdx: 0,
    seedSourceIdx: 0,
    kitModeIdx: 0,
    kitPresetIdx: 0,
    complexity: 0.50,
    energy: 0.58,
    swing: 0.12,
    pocketMs: 6.0,
    humanize: 0.55,
    fillAmount: 0.55,
    variation: 0.45,
    seed: 42,
    seedDna: null,
    slicedKit: null,
    draggingXY: false,
    building: false,
    buildStep: 0,
    buildTotal: 0,
    flashMsg: "Ready · Press Play or click Build Full Song",
    flashUntil: 0
};

var dead = false;
var pending = [];
var buildTask = null;
var buildCtx = null;
var uiButtons = [];

function nowMs() { return new Date().getTime(); }
function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
function redraw() { if (!dead && typeof mgraphics != "undefined") mgraphics.redraw(); }

function flash(msg, durMs) {
    st.flashMsg = String(msg || "");
    st.flashUntil = nowMs() + (durMs || 4500);
    redraw();
}

function bang() {
    st.ready = true;
    invalidateBarCache();
    redraw();
}

function loadbang() {
    invalidateBarCache();
    redraw();
}

function notifydeleted() {
    dead = true;
    if (buildTask) { try { buildTask.cancel(); } catch (e) {} }
    for (var i = 0; i < pending.length; i++) {
        try { pending[i].onreadystatechange = null; pending[i].abort(); } catch (e2) {}
    }
    pending = [];
}

// ---------------------------------------------------------------- deterministic PRNG & Euclidean rhythm
function makeRng(seedInt) {
    var s = Math.abs(Math.floor(seedInt || 42)) % 2147483646;
    if (s <= 0) s = 42;
    return {
        next: function () {
            s = (s * 16807) % 2147483647;
            return (s - 1) / 2147483646;
        },
        gauss: function () {
            var u = Math.max(1e-6, this.next());
            var v = Math.max(1e-6, this.next());
            return Math.sqrt(-2.0 * Math.log(u)) * Math.cos(2.0 * Math.PI * v);
        }
    };
}

function bjorklund(pulses, steps, rot) {
    steps = Math.max(1, Math.floor(steps));
    pulses = clamp(Math.floor(pulses), 0, steps);
    var out = [], i;
    if (pulses === 0) { for (i = 0; i < steps; i++) out.push(0); return out; }
    if (pulses === steps) { for (i = 0; i < steps; i++) out.push(1); return out; }
    var bucket = 0;
    for (i = 0; i < steps; i++) {
        bucket += pulses;
        if (bucket >= steps) { bucket -= steps; out.push(1); }
        else { out.push(0); }
    }
    if (rot) {
        var r = ((Math.floor(rot) % steps) + steps) % steps;
        var rotated = [];
        for (i = 0; i < steps; i++) rotated.push(out[(i - r + steps) % steps]);
        return rotated;
    }
    return out;
}

// ---------------------------------------------------------------- Parameter inlets from live.* controls
function invalidateBarCache() { st.lastBarCached = -1; }

function style(v) {
    var idx = clamp(Math.round(v), 0, STYLE_KEYS.length - 1);
    st.styleIdx = idx;
    invalidateBarCache();
    redraw();
}
function arrangement(v) { st.arrIdx = clamp(Math.round(v), 0, ARR_KEYS.length - 1); invalidateBarCache(); redraw(); }
function seed_source(v) { st.seedSourceIdx = clamp(Math.round(v), 0, 2); redraw(); }
function kit_mode(v) { st.kitModeIdx = clamp(Math.round(v), 0, 2); redraw(); }
function kit_preset(v) { st.kitPresetIdx = clamp(Math.round(v), 0, KIT_PRESETS.length - 1); redraw(); }
function complexity(v) { st.complexity = clamp(parseFloat(v), 0.0, 1.0); invalidateBarCache(); redraw(); }
function energy(v) { st.energy = clamp(parseFloat(v), 0.0, 1.0); invalidateBarCache(); redraw(); }
function swing(v) { st.swing = clamp(parseFloat(v), 0.0, 0.65); invalidateBarCache(); redraw(); }
function pocket_ms(v) { st.pocketMs = clamp(parseFloat(v), -10.0, 25.0); invalidateBarCache(); redraw(); }
function humanize(v) { st.humanize = clamp(parseFloat(v), 0.0, 1.0); invalidateBarCache(); redraw(); }
function fill_amount(v) { st.fillAmount = clamp(parseFloat(v), 0.0, 1.0); invalidateBarCache(); redraw(); }
function variation(v) { st.variation = clamp(parseFloat(v), 0.0, 1.0); invalidateBarCache(); redraw(); }
function seed(v) { st.seed = Math.max(1, Math.round(v)); invalidateBarCache(); redraw(); }
function liveplay(v) {
    var on = parseInt(v, 10) ? true : false;
    if (st.livePlay && !on) outlet(1, "flush");
    st.livePlay = on;
    redraw();
}
function fillnow() {
    st.fillArmed = true;
    invalidateBarCache();
    flash("Fill armed for this bar!", 1800);
}

// ---------------------------------------------------------------- Transport sync & Real-time MIDI playback
function playing(v) {
    var on = parseInt(v, 10) ? true : false;
    if (st.playing && !on) {
        st.lastTriggeredStep = -1;
        st.lastBarCached = -1;
        outlet(1, "flush");
    }
    st.playing = on;
    redraw();
}

function bpm(v) {
    var b = parseFloat(v);
    if (!isNaN(b) && b >= 30 && b <= 300) st.bpm = b;
}

function currentSectionAtBar(barIdx) {
    var arr = ARR_DATA[ARR_KEYS[st.arrIdx]] || ARR_DATA.full_song;
    var secs = arr.sections;
    var totalBars = arr.bars || 64;
    var wrappedBar = ((barIdx % totalBars) + totalBars) % totalBars;
    var cur = 0;
    for (var i = 0; i < secs.length; i++) {
        var sb = secs[i].bars;
        if (wrappedBar >= cur && wrappedBar < cur + sb) {
            var nextRole = (i + 1 < secs.length) ? secs[i + 1].role : secs[0].role;
            return {
                name: secs[i].name,
                role: secs[i].role,
                barInSec: wrappedBar - cur,
                secBars: sb,
                nextRole: nextRole,
                energyOff: secs[i].energy_offset || 0,
                compOff: secs[i].complexity_offset || 0
            };
        }
        cur += sb;
    }
    return {name: "Groove", role: "verse", barInSec: wrappedBar % 8, secBars: 8, nextRole: "chorus", energyOff: 0, compOff: 0};
}

function songbeat(v) {
    var beat = parseFloat(v);
    if (isNaN(beat) || beat < 0) return;
    var prevBeat = st.songBeat;
    st.songBeat = beat;
    if (!st.playing || !st.livePlay || st.building) return;

    var barIdx = Math.floor(beat / 4.0);
    var beatInBar = beat - barIdx * 4.0;

    // Recompute humanized bar notes whenever transport enters a new bar (or jumps backward)
    if (barIdx !== st.lastBarCached || beat < prevBeat - 0.5) {
        var secInfo = currentSectionAtBar(barIdx);
        var forceFill = st.fillArmed;
        st.fillArmed = false;
        st.cachedBarNotes = generateRealtimeBarNotes(barIdx, secInfo, forceFill);
        st.lastBarCached = barIdx;
        updateGridDisplay(st.cachedBarNotes);
        for (var k = 0; k < st.cachedBarNotes.length; k++) {
            // Mark notes strictly prior to mid-bar playback start as already passed
            st.cachedBarNotes[k].fired = (beatInBar > 0.18 && st.cachedBarNotes[k].start_time < beatInBar - 0.04);
        }
    }

    var msPerBeat = 60000.0 / Math.max(40.0, st.bpm);
    for (var i = 0; i < st.cachedBarNotes.length; i++) {
        var n = st.cachedBarNotes[i];
        if (!n.fired && beatInBar >= n.start_time && (beatInBar - n.start_time) < 0.35) {
            n.fired = true;
            var durMs = Math.max(35, Math.round(n.duration * msPerBeat));
            outlet(0, n.pitch, n.velocity, durMs);
        }
    }

    var curStep = Math.floor(beatInBar * 4.0);
    if (curStep !== st.lastTriggeredStep) {
        st.lastTriggeredStep = curStep;
        redraw();
    }
}

// ---------------------------------------------------------------- Embedded Groove, Seed & Turnaround Engine
var ROLE_MOD = {
    intro:      {e: -0.24, c: -0.22},
    verse:      {e: -0.06, c: -0.04},
    pre_chorus: {e:  0.08, c:  0.10},
    chorus:     {e:  0.24, c:  0.14},
    bridge:     {e: -0.16, c: -0.08},
    outro:      {e: -0.20, c: -0.18}
};

function enforceLimbAndChoke(notes, clipBeats) {
    notes.sort(function (a, b) {
        if (a.start_time !== b.start_time) return a.start_time - b.start_time;
        return (HAND_PRIORITY[b.pitch] || 50) - (HAND_PRIORITY[a.pitch] || 50);
    });
    var dedup = [], lastByP = {}, i;
    for (i = 0; i < notes.length; i++) {
        var n = notes[i];
        var prev = lastByP[n.pitch];
        if (prev && Math.abs(n.start_time - prev.start_time) < 0.025) {
            if (n.velocity > prev.velocity) prev.velocity = n.velocity;
            continue;
        }
        var cp = {pitch: n.pitch, start_time: n.start_time, duration: n.duration, velocity: n.velocity};
        dedup.push(cp);
        lastByP[n.pitch] = cp;
    }

    var out = [];
    i = 0;
    while (i < dedup.length) {
        var j = i + 1, t0 = dedup[i].start_time;
        while (j < dedup.length && (dedup[j].start_time - t0) < 0.030) j++;
        var feet = [], hands = [];
        var hasOH = false;
        for (var k = i; k < j; k++) {
            var c = dedup[k];
            if (c.pitch === HAT_OPEN) hasOH = true;
            if (c.pitch === KICK || c.pitch === HAT_PEDAL) feet.push(c);
            else hands.push(c);
        }
        if (hasOH) {
            var f2 = [], h2 = [];
            for (k = 0; k < feet.length; k++) if (feet[k].pitch !== HAT_PEDAL) f2.push(feet[k]);
            for (k = 0; k < hands.length; k++) if (hands[k].pitch !== HAT_CLOSED) h2.push(hands[k]);
            feet = f2; hands = h2;
        }
        if (hands.length > 2) {
            hands.sort(function (a, b) {
                return ((HAND_PRIORITY[b.pitch] || 50) - (HAND_PRIORITY[a.pitch] || 50)) || (b.velocity - a.velocity);
            });
            hands = hands.slice(0, 2);
        }
        for (k = 0; k < feet.length; k++) out.push(feet[k]);
        for (k = 0; k < hands.length; k++) out.push(hands[k]);
        i = j;
    }

    out.sort(function (a, b) { return (a.start_time - b.start_time) || (a.pitch - b.pitch); });
    var openHats = [];
    for (i = 0; i < out.length; i++) {
        var m = out[i];
        if ((m.pitch === HAT_CLOSED || m.pitch === HAT_PEDAL) && openHats.length) {
            for (var oi = 0; oi < openHats.length; oi++) {
                var gap = m.start_time - openHats[oi].start_time;
                if (gap >= 0.02 && gap < openHats[oi].duration) {
                    openHats[oi].duration = Math.max(0.05, Math.round((gap - 0.01) * 10000) / 10000);
                }
            }
            openHats = [];
        } else if (m.pitch === HAT_OPEN) {
            openHats.push(m);
        }
        if (clipBeats && m.start_time + m.duration > clipBeats) {
            m.duration = Math.max(0.04, Math.round((clipBeats - m.start_time) * 10000) / 10000);
        }
    }
    return out;
}

function buildTurnaroundFill(barOff, fillBeats, flavor, effE, effC, nextRole, rng) {
    fillBeats = clamp(fillBeats, 1.0, 4.0);
    var startB = barOff + (4.0 - fillBeats);
    var notes = [];
    var velTop = 82.0 + 38.0 * effE;
    var intoBig = (nextRole === "chorus" || nextRole === "pre_chorus");

    function fAdd(p, rb, d, v) {
        if (rb >= 0.0 && rb < fillBeats) {
            notes.push({pitch: p, start_time: startB + rb, duration: d, velocity: clamp(v, 28, 126), fill: true});
        }
    }

    if (fillBeats <= 1.2) {
        fAdd(SNARE, 0.0, 0.16, velTop * 0.56);
        fAdd(effE < 0.6 ? HAT_OPEN : TOM_MID, 0.5, 0.22, velTop * 0.84);
        fAdd(intoBig ? TOM_LOW : SNARE, 0.75, 0.20, velTop * 0.94);
        return {cutoff: startB, notes: notes};
    }
    if (fillBeats <= 2.2) {
        if (flavor === "ghost_flam" || flavor === "chop_break") {
            fAdd(KICK, 0.0, 0.22, velTop * 0.82);
            fAdd(SNARE, 0.38, 0.12, velTop * 0.45);
            fAdd(SNARE, 0.50, 0.20, velTop * 0.88);
            fAdd(KICK, 1.00, 0.20, velTop * 0.85);
            fAdd(HAT_OPEN, 1.50, 0.40, velTop * 0.82);
            if (effC > 0.52) fAdd(SNARE, 1.75, 0.18, velTop * 0.92);
        } else {
            fAdd(SNARE, 0.0, 0.20, velTop * 0.78);
            fAdd(TOM_HIGH, 0.50, 0.20, velTop * 0.84);
            if (effC > 0.45) fAdd(TOM_HIGH, 0.75, 0.18, velTop * 0.76);
            fAdd(TOM_MID, 1.00, 0.22, velTop * 0.90);
            fAdd(TOM_LOW, 1.50, 0.24, velTop * 0.98);
            fAdd(KICK, 1.50, 0.24, velTop * 0.92);
        }
        return {cutoff: startB, notes: notes};
    }

    if (flavor === "snare_build" || (nextRole === "chorus" && flavor === "motorik_tom")) {
        var nSteps = intoBig ? 14 : 16;
        for (var s = 0; s < nSteps; s++) {
            var prog = s / Math.max(1, nSteps - 1);
            var v = velTop * (0.42 + 0.58 * Math.pow(prog, 1.4));
            if (s % 4 === 0 && s < 12) fAdd(KICK, s * 0.25, 0.20, v * 0.95);
            if (s % 2 === 0 || effC > 0.42 || s >= 8) {
                fAdd((flavor === "motorik_tom" && s % 4 === 2) ? TOM_LOW : SNARE, s * 0.25, 0.18, v);
            }
        }
        if (intoBig) {
            fAdd(SNARE, 3.0, 0.25, velTop * 1.04);
            fAdd(TOM_LOW, 3.0, 0.25, velTop * 0.98);
        }
        return {cutoff: startB, notes: notes};
    }

    var pulses = clamp(Math.round(5 + 5 * effC), 5, 11);
    var euc = bjorklund(pulses, 16, Math.floor(rng.next() * 2));
    for (var s2 = 0; s2 < 16; s2++) {
        var pos = s2 * 0.25;
        if (s2 === 0) {
            fAdd(KICK, 0.0, 0.24, velTop * 0.88);
            fAdd(SNARE, 0.5, 0.20, velTop * 0.82);
        } else if (s2 >= 4 && (euc[s2] || s2 === 4 || s2 === 8 || s2 === 12 || s2 === 14)) {
            var drum = s2 < 8 ? (s2 === 4 ? SNARE : TOM_HIGH) : (s2 < 12 ? TOM_MID : TOM_LOW);
            fAdd(drum, pos, 0.20, velTop * (0.70 + 0.32 * (s2 / 15.0)));
            if (s2 === 8 || s2 === 14) fAdd(KICK, pos, 0.20, velTop * 0.86);
        } else if (effC > 0.58 && s2 >= 4 && s2 < 14 && s2 % 2 === 1) {
            fAdd(SNARE, pos, 0.12, velTop * 0.38);
        }
    }
    return {cutoff: startB, notes: notes};
}

function buildRawBar(barInSec, secBars, role, spec, effC, effE, rng, seedDna, variationAmt) {
    var notes = [];
    var o = barInSec * 4.0;
    var velScale = 0.66 + 0.40 * effE;

    function add(p, step, d, v) {
        notes.push({pitch: p, start_time: o + step * 0.25, duration: d, velocity: v * velScale});
    }

    var hasCrash = false;
    if (barInSec === 0 && (role === "chorus" || role === "outro") && effE >= 0.45) {
        add(CRASH, 0, 1.2, 108);
        hasCrash = true;
    } else if (barInSec > 0 && barInSec % 8 === 0 && role === "chorus" && effE >= 0.68) {
        add(CRASH, 0, 1.2, 102);
        hasCrash = true;
    }

    if (seedDna && seedDna.kick_grid && seedDna.snare_grid) {
        var lb = Math.max(1, seedDna.loop_bars || 1);
        var base = (barInSec % lb) * 16;
        var kg = seedDna.kick_grid, sg = seedDna.snare_grid, hg = seedDna.hat_grid || [];
        var ohList = seedDna.open_hat_steps || [];
        var ohMap = {};
        for (var oi = 0; oi < ohList.length; oi++) ohMap[ohList[oi]] = 1;
        var useRimSeed = (role === "intro" || role === "bridge") && effE < 0.52;
        var hasSeedHats = false;
        for (var hi = 0; hi < hg.length; hi++) if (hg[hi] > 0) { hasSeedHats = true; break; }

        for (var s = 0; s < 16; s++) {
            var kv = kg[(base + s) % kg.length] || 0;
            var sv = sg[(base + s) % sg.length] || 0;
            var hv = hg.length ? (hg[(base + s) % hg.length] || 0) : 0;

            if (kv > 0) {
                var anchorK = (s === 0 || kv >= 72);
                if (role === "intro") {
                    if (s === 0 || (barInSec === secBars - 1 && anchorK)) add(KICK, s, 0.28, kv * 0.88 / velScale);
                } else if (role === "bridge") {
                    if (s === 0 || ((s === 8 || s === 10) && anchorK && effE > 0.35)) add(KICK, s, 0.28, kv * 0.86 / velScale);
                } else if (anchorK || rng.next() > variationAmt * 0.35) {
                    add(KICK, s, 0.28, (kv * (role === "chorus" ? 1.08 : 1.0)) / velScale);
                }
            } else if (variationAmt > 0.35 && (role === "chorus" || role === "verse") && barInSec % 2 === 1 && (s === 6 || s === 10 || s === 14)) {
                if (sv < 65 && rng.next() < variationAmt * 0.28 * effC) add(KICK, s, 0.26, 86);
            }

            if (sv >= 65) {
                if (!(role === "intro" && barInSec < secBars - 1 && effE < 0.32)) {
                    add(useRimSeed ? RIM : SNARE, s, 0.24, (sv * (useRimSeed ? 0.82 : 1.04)) / velScale);
                }
            } else if (sv > 0) {
                if (!useRimSeed && rng.next() > variationAmt * 0.30) add(SNARE, s, 0.14, sv / velScale);
            } else if (variationAmt > 0.20 && effC > 0.42 && !useRimSeed && (role === "verse" || role === "chorus")) {
                if ((s === 7 || s === 9 || s === 15) && kv === 0 && rng.next() < variationAmt * 0.25 * effC) {
                    add(SNARE, s, 0.14, 38 / velScale);
                }
            }

            if (!(hasCrash && s === 0)) {
                if (role === "pre_chorus") {
                    if (s % 2 === 0) add((s % 4 === 2 && effE > 0.55) ? TOM_LOW : (s === 14 ? HAT_OPEN : HAT_CLOSED), s, 0.22, 78);
                } else if (hasSeedHats && hv > 0) {
                    if (!((role === "intro" || role === "bridge") && s % 2 === 1 && effC < 0.60)) {
                        var isOH = ohMap[(base + s) % hg.length] ? true : false;
                        if (role === "chorus" && effE >= 0.58) {
                            add((isOH || (s === 14 && barInSec % 2 === 1)) ? HAT_OPEN : RIDE, s, 0.28, Math.max(76, hv) / velScale);
                        } else {
                            add(isOH ? HAT_OPEN : HAT_CLOSED, s, isOH ? 0.30 : 0.16, hv / velScale);
                        }
                    }
                } else if (!hasSeedHats && s % 2 === 0 && !(role === "intro" && s % 4 !== 0)) {
                    add((role === "chorus" && effE >= 0.58) ? RIDE : HAT_CLOSED, s, 0.22, s % 4 === 0 ? 74 : 58);
                }
            }
        }
        return notes;
    }

    // Style-driven bar generation
    var kicks, ki;
    if (role === "intro" && barInSec < secBars - 1 && effE < 0.42) kicks = effC > 0.35 ? [0, 8] : [0];
    else if (role === "bridge" && effE < 0.45) kicks = (barInSec % 2 === 1) ? [0, 10] : [0];
    else if (effC < 0.34) kicks = spec.kick_base;
    else if (effC < 0.70) kicks = (barInSec % 2 === 1) ? spec.kick_alt : spec.kick_base;
    else kicks = (barInSec % 2 === 1) ? spec.kick_busy : spec.kick_alt;

    for (ki = 0; ki < kicks.length; ki++) {
        var ks = kicks[ki];
        add(KICK, ks, 0.28, (ks === 0 || ks === 8) ? 110 : 94);
    }

    var useRim = ((role === "intro" || role === "bridge") && effE < 0.48) || (role === "verse" && spec.verse_rim && effE < 0.56);
    var snPitch = useRim ? RIM : SNARE;
    var snSteps = (role === "pre_chorus" && spec.id === "pop_modern") ? [8] : spec.snare_steps;
    if (!(role === "intro" && effE < 0.26 && barInSec < secBars - 1)) {
        for (ki = 0; ki < snSteps.length; ki++) {
            add(snPitch, snSteps[ki], 0.24, useRim ? 82 : 106);
            if ((spec.clap_layer && effE > 0.50) || (spec.clap_chorus && role === "chorus" && effE > 0.58)) {
                add(CLAP, snSteps[ki], 0.22, 92);
            }
        }
    }

    if (effC > 0.28 && snPitch === SNARE && spec.ghost_steps) {
        var gProb = clamp((effC - 0.22) * 1.15, 0.0, 0.95);
        for (ki = 0; ki < spec.ghost_steps.length; ki++) {
            if (rng.next() < gProb) add(SNARE, spec.ghost_steps[ki], 0.14, (32 + rng.next() * 14) / Math.max(0.65, velScale));
        }
    }

    var isLifted = (role === "chorus" && effE >= 0.52) || effE >= 0.78;
    var hMode = spec.hat_mode;
    if (isLifted && spec.chorus_top === "ride") {
        var stp = effC < 0.72 ? 2 : 1;
        for (var rs = 0; rs < 16; rs += stp) {
            if (stp === 1 && rs % 2 === 1 && rng.next() > 0.45) continue;
            if (!(hasCrash && rs === 0)) add(RIDE, rs, 0.30, rs % 4 === 0 ? 86 : 68);
            if ((rs === 4 || rs === 12) && effC > 0.40) add(HAT_PEDAL, rs, 0.18, 62);
        }
    } else if (hMode === "house_offbeat") {
        for (var hb = 0; hb < 4; hb++) {
            add((isLifted && spec.chorus_top === "ride_offbeat") ? RIDE : HAT_OPEN, hb * 4 + 2, 0.26, 88);
            if (effC > 0.38) add(HAT_CLOSED, hb * 4, 0.14, 58);
            if (effC > 0.56) { add(HAT_CLOSED, hb * 4 + 1, 0.12, 48); add(HAT_CLOSED, hb * 4 + 3, 0.12, 54); }
        }
    } else if (hMode === "trap_rolls") {
        for (var ts = 0; ts < 16; ts += 2) {
            if (!(hasCrash && ts === 0)) add(HAT_CLOSED, ts, 0.15, ts % 4 === 0 ? 82 : 66);
            if (effC > 0.35 && (ts === 6 || ts === 14) && (barInSec % 2 === 1 || effC > 0.65)) {
                add(HAT_CLOSED, ts + 0.66, 0.10, 62);
                add(HAT_CLOSED, ts + 1.33, 0.10, 64);
            }
        }
    } else {
        var inc = (hMode === "16th" || (hMode === "16th_light" && effC > 0.48) || effC > 0.76) ? 1 : 2;
        if (role === "intro" && effE < 0.35) inc = 4;
        for (var hs = 0; hs < 16; hs += inc) {
            if (hasCrash && hs === 0) continue;
            var openH = (isLifted && spec.chorus_top === "open_8th" && hs % 4 === 2) ||
                        (spec.chorus_top === "open_bark" && hs === 14 && (isLifted || (barInSec % 2 === 1 && effC > 0.42)));
            add(openH ? HAT_OPEN : HAT_CLOSED, hs, openH ? 0.32 : 0.16, openH ? 84 : 76);
        }
    }

    if (spec.tamb_quarter && (role === "chorus" || role === "pre_chorus") && effE > 0.50) {
        add(TAMB, 4, 0.20, 70);
        add(TAMB, 12, 0.20, 72);
    }

    if (role === "outro" && barInSec === secBars - 1) {
        var trimmed = [];
        for (ki = 0; ki < notes.length; ki++) if ((notes[ki].start_time - o) <= 2.05) trimmed.push(notes[ki]);
        trimmed.push({pitch: KICK, start_time: o + 2.0, duration: 0.5, velocity: 106 * velScale});
        trimmed.push({pitch: CRASH, start_time: o + 2.0, duration: 1.4, velocity: 98 * velScale});
        return trimmed;
    }
    return notes;
}

function humanizeNotes(rawNotes, clipBeats, bpmVal, swingVal, pocketMsVal, humVal, rng, seedOffsets) {
    var beatsPerMs = bpmVal / 60000.0;
    var pocketBeats = pocketMsVal * beatsPerMs;
    var nBeats = Math.max(1, Math.ceil(clipBeats) + 1);
    var drift = [0.0], curD = 0.0, maxD = 4.5 * beatsPerMs * humVal;
    for (var bi = 1; bi < nBeats; bi++) {
        curD = clamp(0.68 * curD + rng.gauss() * maxD * 0.45, -maxD, maxD);
        drift.push(curD);
    }

    var out = [];
    for (var i = 0; i < rawNotes.length; i++) {
        var n = rawNotes[i];
        var p = n.pitch;
        var gb = n.start_time;
        var vel = n.velocity;
        var step16 = Math.round(gb * 4.0) % 16;
        var isOdd16 = Math.abs((gb % 0.5) - 0.25) < 0.03;
        var dt = isOdd16 ? (swingVal * 0.135) : 0.0;

        if (seedOffsets && seedOffsets.length === 16 && !n.fill) {
            dt += (seedOffsets[step16] || 0.0) * 0.85;
        }
        var isDown1 = gb < 0.05;
        if (!isDown1) {
            if ((p === SNARE || p === RIM || p === CLAP) && (step16 === 4 || step16 === 8 || step16 === 12)) dt += pocketBeats;
            else if ((p === HAT_CLOSED || p === HAT_OPEN || p === RIDE || p === TAMB) && (step16 % 4 !== 0)) dt += pocketBeats * 0.52;
            else if (p === KICK && step16 === 0) dt += pocketBeats * 0.10;
        }
        if (humVal > 0.001 && !isDown1) {
            var bIdx = clamp(Math.floor(gb), 0, drift.length - 1);
            var sig = ((p === KICK || p === SNARE || p === RIM) ? 2.5 : 3.6) * beatsPerMs * humVal;
            dt += drift[bIdx] + rng.gauss() * sig;
        }
        if ((p === HAT_CLOSED || p === RIDE || p === TAMB) && !n.fill) {
            vel *= (1.0 - (1.0 - HAT_CURVE[step16 % 4]) * (0.45 + 0.45 * humVal));
        }
        if (humVal > 0.001) {
            vel += rng.gauss() * (p === KICK ? 3.5 : 5.0) * humVal;
        }
        var ft = clamp(gb + dt, 0.0, Math.max(0.0, clipBeats - 0.03));
        var fd = clamp(n.duration, 0.05, Math.max(0.05, clipBeats - ft));
        out.push({
            pitch: p,
            start_time: Math.round(ft * 10000) / 10000,
            duration: Math.round(fd * 10000) / 10000,
            velocity: Math.round(clamp(vel, 16, 127))
        });
    }
    return enforceLimbAndChoke(out, clipBeats);
}

function activeSeedDna() {
    if (st.seedSourceIdx === 0) return null;
    return st.seedDna;
}

function generateRealtimeBarNotes(absBarIdx, secInfo, forceFill) {
    var sKey = STYLE_KEYS[st.styleIdx] || "indie_pocket";
    var spec = STYLES_DATA[sKey];
    var mod = ROLE_MOD[secInfo.role] || ROLE_MOD.verse;
    var effE = clamp(st.energy + mod.e + secInfo.energyOff, 0.08, 1.0);
    var effC = clamp(st.complexity + mod.c + secInfo.compOff, 0.05, 1.0);
    var rng = makeRng(st.seed * 7919 + absBarIdx * 104729 + 31);
    var dna = activeSeedDna();

    var raw = buildRawBar(0, secInfo.secBars, secInfo.role, spec, effC, effE, rng, dna, st.variation);
    var isLast = (secInfo.barInSec === secInfo.secBars - 1) && (secInfo.role !== "outro");
    var isMid = (!isLast) && (secInfo.secBars >= 8) && ((secInfo.barInSec + 1) % 4 === 0);

    if (forceFill || (isLast && st.fillAmount > 0.04) || (isMid && st.fillAmount > 0.32)) {
        var fb = forceFill ? 4.0 : (isLast ? (st.fillAmount >= 0.48 ? 4.0 : 2.0) : 2.0);
        var flv = (secInfo.role === "pre_chorus" && secInfo.nextRole === "chorus") ? "snare_build" : spec.fill_flavor;
        var res = buildTurnaroundFill(0.0, fb, flv, effE, effC, secInfo.nextRole, rng);
        var kept = [];
        for (var i = 0; i < raw.length; i++) if (raw[i].start_time < res.cutoff - 0.01) kept.push(raw[i]);
        for (i = 0; i < res.notes.length; i++) kept.push(res.notes[i]);
        raw = kept;
    }

    var effSw = dna ? dna.swing : st.swing;
    var effPk = dna ? dna.pocket_ms : st.pocketMs;
    return humanizeNotes(raw, 4.0, st.bpm, effSw, effPk, st.humanize, rng, dna ? dna.timing_offsets : null);
}

function generateFullSongClips() {
    var sKey = STYLE_KEYS[st.styleIdx] || "indie_pocket";
    var spec = STYLES_DATA[sKey];
    var arr = ARR_DATA[ARR_KEYS[st.arrIdx]] || ARR_DATA.full_song;
    var secs = arr.sections;
    var dna = activeSeedDna();
    var effSw = (dna && st.seedSourceIdx !== 0) ? dna.swing : st.swing;
    var effPk = (dna && st.seedSourceIdx !== 0) ? dna.pocket_ms : st.pocketMs;

    var clips = [], cursorBeat = 0.0;
    var LIVE_COLORS = {intro: 42, verse: 26, pre_chorus: 13, chorus: 9, bridge: 48, outro: 56};

    for (var si = 0; si < secs.length; si++) {
        var sec = secs[si];
        var role = sec.role;
        var bars = sec.bars;
        var clipBeats = bars * 4.0;
        var nextRole = (si + 1 < secs.length) ? secs[si + 1].role : null;
        var mod = ROLE_MOD[role] || ROLE_MOD.verse;
        var secE = clamp(st.energy + mod.e + (sec.energy_offset || 0), 0.08, 1.0);
        var secC = clamp(st.complexity + mod.c + (sec.complexity_offset || 0), 0.05, 1.0);
        var rng = makeRng(st.seed * 104729 + si * 7919 + 17);
        var rawClip = [];

        for (var b = 0; b < bars; b++) {
            var barN = buildRawBar(b, bars, role, spec, secC, secE, rng, dna, st.variation);
            var isLast = (b === bars - 1) && (role !== "outro");
            var isMid = (!isLast) && (bars >= 8) && ((b + 1) % 4 === 0);
            var flv = (role === "pre_chorus" && nextRole === "chorus") ? "snare_build" : spec.fill_flavor;

            if (isLast && st.fillAmount > 0.04) {
                var fb = (st.fillAmount >= 0.48 || nextRole === "chorus") ? 4.0 : (st.fillAmount >= 0.22 ? 2.0 : 1.0);
                var tr = buildTurnaroundFill(b * 4.0, fb, flv, secE, secC, nextRole, rng);
                var k1 = [];
                for (var u = 0; u < barN.length; u++) if (barN[u].start_time < tr.cutoff - 0.01) k1.push(barN[u]);
                for (u = 0; u < tr.notes.length; u++) k1.push(tr.notes[u]);
                barN = k1;
            } else if (isMid && st.fillAmount > 0.30) {
                var tr2 = buildTurnaroundFill(b * 4.0, st.fillAmount >= 0.55 ? 2.0 : 1.0, flv, secE * 0.92, secC, role, rng);
                var k2 = [];
                for (var u2 = 0; u2 < barN.length; u2++) if (barN[u2].start_time < tr2.cutoff - 0.01) k2.push(barN[u2]);
                for (u2 = 0; u2 < tr2.notes.length; u2++) k2.push(tr2.notes[u2]);
                barN = k2;
            }
            for (var m = 0; m < barN.length; m++) rawClip.push(barN[m]);
        }

        var humNotes = humanizeNotes(rawClip, clipBeats, st.bpm, effSw, effPk, st.humanize, rng, dna ? dna.timing_offsets : null);
        clips.push({
            index: si,
            name: sec.name,
            role: role,
            bars: bars,
            start_beat: cursorBeat,
            length_beats: clipBeats,
            live_color: LIVE_COLORS[role] || 26,
            notes: humNotes
        });
        cursorBeat += clipBeats;
    }
    return {clips: clips, total_beats: cursorBeat};
}

// ---------------------------------------------------------------- Standalone MIDI Seed & HTTP Audio Seed Capture
function analyzeMidiSeedJS(notes, lenBeats, bpmVal, clipName) {
    var rawBars = Math.max(1, Math.round((lenBeats || 4.0) / 4.0));
    var loopBars = rawBars <= 1 ? 1 : (rawBars <= 2 ? 2 : (rawBars <= 4 ? 4 : 8));
    var totalSteps = loopBars * 16;
    var loopBeats = loopBars * 4.0;
    var kg = [], sg = [], hg = [], ohSteps = [], stepOffs = [];
    var i;
    for (i = 0; i < totalSteps; i++) { kg.push(0); sg.push(0); hg.push(0); }
    for (i = 0; i < 16; i++) stepOffs.push([]);
    var oddOffs = [], snOffs = [], kdOffs = [];

    for (i = 0; i < notes.length; i++) {
        var n = notes[i];
        if (n.mute) continue;
        var p = parseInt(n.pitch, 10);
        var b = ((parseFloat(n.start_time) % loopBeats) + loopBeats) % loopBeats;
        var vel = clamp(Math.round(n.velocity || 96), 1, 127);
        var sf = b * 4.0;
        var near = Math.round(sf);
        var offB = (sf - near) * 0.25;
        var sIdx = ((near % totalSteps) + totalSteps) % totalSteps;
        var s16 = sIdx % 16;
        if (Math.abs(offB) <= 0.11) stepOffs[s16].push(offB);

        if (p === 35 || p === 36) {
            if (vel > kg[sIdx]) kg[sIdx] = vel;
            if ((s16 === 0 || s16 === 8) && Math.abs(offB) <= 0.08) kdOffs.push(offB);
        } else if (p >= 37 && p <= 40) {
            if (vel > sg[sIdx]) sg[sIdx] = vel;
            if ((s16 === 4 || s16 === 8 || s16 === 12) && vel >= 55 && Math.abs(offB) <= 0.10) snOffs.push(offB);
        } else if (p === 42 || p === 44 || p === 46 || p === 51) {
            if (vel > hg[sIdx]) hg[sIdx] = vel;
            if (p === 46 && ohSteps.indexOf(sIdx) < 0) ohSteps.push(sIdx);
            if (s16 % 2 === 1 && offB >= -0.02 && offB <= 0.11) oddOffs.push(offB);
        }
    }

    function avg(arr) {
        if (!arr.length) return 0.0;
        var sum = 0.0;
        for (var k = 0; k < arr.length; k++) sum += arr[k];
        return sum / arr.length;
    }

    var measSwing = oddOffs.length ? clamp(avg(oddOffs) / 0.135, 0.0, 0.65) : st.swing;
    var anchor = avg(kdOffs);
    var measPocket = snOffs.length ? clamp((avg(snOffs) - anchor) * (60000.0 / Math.max(40, bpmVal)), -10.0, 25.0) : st.pocketMs;
    var tOff = [];
    for (i = 0; i < 16; i++) {
        var m = stepOffs[i].length ? (avg(stepOffs[i]) - anchor) : 0.0;
        if (i % 2 === 1) m -= measSwing * 0.135;
        tOff.push(clamp(m, -0.045, 0.045));
    }
    return {
        name: clipName || "MIDI Clip",
        source_kind: "midi",
        loop_bars: loopBars,
        kick_grid: kg,
        snare_grid: sg,
        hat_grid: hg,
        open_hat_steps: ohSteps,
        swing: measSwing,
        pocket_ms: measPocket,
        timing_offsets: tOff
    };
}

function httpPost(path, body, done) {
    if (dead) return;
    try {
        var r = new XMLHttpRequest();
        pending.push(r);
        r.open("POST", BASE + path);
        r.setRequestHeader("Content-Type", "application/json");
        r.onreadystatechange = function () {
            if (this.readyState !== 4) return;
            var k = pending.indexOf(this);
            if (k >= 0) pending.splice(k, 1);
            if (dead) return;
            var d = null;
            try { d = JSON.parse(this.responseText); } catch (e) { d = null; }
            if (done) done(d, this.status);
        };
        r.send(JSON.stringify(body));
    } catch (e2) {
        if (done) done(null, 0);
    }
}

function apiStr(api, prop) {
    try {
        var v = api.get(prop);
        return (v instanceof Array) ? v.join(" ") : String(v || "");
    } catch (e) { return ""; }
}

function findSelectedClipApi() {
    if (!st.ready) return null;
    try {
        var dc = new LiveAPI("live_set view detail_clip");
        if (dc && dc.id && String(dc.id) !== "0") return dc;
    } catch (e0) {}
    try {
        var hs = new LiveAPI("live_set view highlighted_clip_slot");
        if (hs && hs.id && String(hs.id) !== "0" && parseInt(hs.get("has_clip"), 10) === 1) {
            return new LiveAPI(hs.unquotedpath + " clip");
        }
    } catch (e1) {}
    try {
        var tr = new LiveAPI("live_set view selected_track");
        if (tr && tr.id && String(tr.id) !== "0") {
            var ac = tr.get("arrangement_clips");
            if (ac && ac.length >= 2) return new LiveAPI("id " + ac[1]);
        }
    } catch (e2) {}
    return null;
}

function captureSelectedClip() {
    if (!st.ready) { flash("Live API not ready yet"); return; }
    var clip = findSelectedClipApi();
    if (!clip) { flash("Select a MIDI or Audio clip in Live first"); return; }

    var cname = apiStr(clip, "name") || "Clip";
    var isMidi = parseInt(clip.get("is_midi_clip"), 10) === 1;
    var isAudio = parseInt(clip.get("is_audio_clip"), 10) === 1;
    var loopStart = parseFloat(clip.get("loop_start")) || 0.0;
    var loopEnd = parseFloat(clip.get("loop_end")) || 4.0;
    var lenBeats = Math.max(1.0, loopEnd - loopStart);

    if (isMidi) {
        var parsedNotes = [];
        try {
            var rawJson = clip.call("get_notes_extended", 0, 128, loopStart, lenBeats);
            var strJson = (rawJson instanceof Array) ? rawJson.join(" ") : String(rawJson || "");
            var obj = (typeof rawJson === "object" && rawJson !== null && rawJson.notes) ? rawJson : JSON.parse(strJson);
            if (obj && obj.notes) {
                for (var i = 0; i < obj.notes.length; i++) {
                    var mn = obj.notes[i];
                    parsedNotes.push({
                        pitch: mn.pitch,
                        start_time: mn.start_time - loopStart,
                        duration: mn.duration,
                        velocity: mn.velocity,
                        mute: mn.mute
                    });
                }
            }
        } catch (eMidi) {}
        if (!parsedNotes.length) {
            flash("No MIDI notes found in '" + cname + "'");
            return;
        }
        st.seedDna = analyzeMidiSeedJS(parsedNotes, lenBeats, st.bpm, cname);
        st.seedSourceIdx = 1;
        invalidateBarCache();
        flash("Captured MIDI Groove DNA from '" + cname + "' (" + parsedNotes.length + " notes)");
        return;
    }

    if (isAudio) {
        var fp = apiStr(clip, "file_path");
        var wantSlice = (st.kitModeIdx === 1);
        flash("Analyzing audio loop '" + cname + "'...");
        httpPost("/api/m4l/groove_drummer/analyze_seed", {
            audio_path: fp,
            bpm: st.bpm,
            name: cname,
            slice_kit: wantSlice,
            kit_preset: KIT_PRESETS[st.kitPresetIdx].id
        }, function (res) {
            if (res && res.ok && res.seed_dna) {
                st.seedDna = res.seed_dna;
                st.slicedKit = res.sliced_kit || null;
                st.seedSourceIdx = 2;
                invalidateBarCache();
                var extra = (st.slicedKit && st.slicedKit.sliced_roles)
                    ? (" + sliced " + st.slicedKit.sliced_roles.length + " kit hits")
                    : "";
                flash("Captured Audio DNA '" + cname + "'" + extra);
            } else {
                // Offline fallback: build basic anchor DNA at clip loop length so Build Full Song still works offline
                st.seedDna = {
                    name: cname,
                    source_kind: "audio",
                    loop_bars: clamp(Math.round(lenBeats / 4.0), 1, 8),
                    kick_grid: [112, 0, 0, 0, 0, 0, 0, 0, 0, 0, 102, 0, 0, 0, 0, 0],
                    snare_grid: [0, 0, 0, 0, 108, 0, 0, 0, 0, 0, 0, 0, 110, 0, 0, 0],
                    hat_grid: [82, 0, 68, 0, 80, 0, 66, 0, 82, 0, 68, 0, 80, 0, 72, 0],
                    open_hat_steps: [14],
                    swing: st.swing,
                    pocket_ms: st.pocketMs,
                    timing_offsets: [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]
                };
                st.seedSourceIdx = 2;
                invalidateBarCache();
                flash("Captured loop '" + cname + "' (start hypnomix app for deep 3-band slicing)");
            }
        });
    }
}

// ---------------------------------------------------------------- Safe Task-Stepped LiveAPI Song Builder
function findHostMidiTrack(song) {
    try {
        var p = new LiveAPI("this_device canonical_parent");
        for (var guard = 0; guard < 6 && p && p.id && String(p.id) !== "0"; guard++) {
            var tp = String(p.type || "");
            if (tp === "Track") {
                if (parseInt(p.get("has_midi_input"), 10) === 1) return p;
                break;
            }
            p = new LiveAPI(p.unquotedpath + " canonical_parent");
        }
    } catch (e0) {}
    try {
        var sel = new LiveAPI("live_set view selected_track");
        if (sel && sel.id && String(sel.id) !== "0" && parseInt(sel.get("has_midi_input"), 10) === 1) return sel;
    } catch (e1) {}
    song.call("create_midi_track", -1);
    var n = song.getcount("tracks");
    return new LiveAPI("live_set tracks " + (n - 1));
}

function tryInsertDrumInstrument(trackApi) {
    try {
        if (parseInt(trackApi.get("has_audio_output"), 10) === 1) return true;
    } catch (e0) {}
    try {
        trackApi.call("insert_device", "Drum Rack");
        return true;
    } catch (e1) {}
    try {
        trackApi.call("insert_device", "Impulse");
        return true;
    } catch (e2) {}
    return false;
}

function writeNotesToLiveClip(clipApi, notes) {
    var clean = [];
    for (var i = 0; i < notes.length; i++) {
        var n = notes[i];
        clean.push({
            pitch: clamp(Math.round(n.pitch), 0, 127),
            start_time: Math.max(0.0, Math.round(n.start_time * 10000) / 10000),
            duration: Math.max(0.04, Math.round(n.duration * 10000) / 10000),
            velocity: clamp(Math.round(n.velocity), 1, 127),
            mute: 0
        });
    }
    var dictObj = {notes: clean};
    try {
        clipApi.call("add_new_notes", dictObj);
        return true;
    } catch (e1) {}
    try {
        clipApi.call("add_new_notes", JSON.stringify(dictObj));
        return true;
    } catch (e2) {}
    try {
        clipApi.call("set_notes");
        clipApi.call("notes", clean.length);
        for (var j = 0; j < clean.length; j++) {
            var m = clean[j];
            clipApi.call("note", m.pitch, m.start_time.toFixed(4), m.duration.toFixed(4), m.velocity, 0);
        }
        clipApi.call("done");
        return true;
    } catch (e3) {}
    return false;
}

function startBuildFullSong() {
    if (!st.ready) { flash("Live API is still initializing"); return; }
    if (st.building) { flash("Song build already in progress..."); return; }

    var gen = generateFullSongClips();
    st.building = true;
    st.buildStep = 0;
    st.buildTotal = gen.clips.length;
    outlet(1, "flush");

    buildCtx = {
        phase: "stop_first",
        clips: gen.clips,
        totalBeats: gen.total_beats,
        trackPath: ""
    };

    if (!buildTask) {
        buildTask = new Task(stepBuildTask, this);
        buildTask.interval = 60;
    }
    flash("Building " + gen.clips.length + " song sections in Arrangement...", 8000);
    buildTask.repeat();
}

function stepBuildTask() {
    if (dead || !buildCtx) {
        if (buildTask) buildTask.cancel();
        st.building = false;
        return;
    }
    try {
        var song = new LiveAPI("live_set");

        if (buildCtx.phase === "stop_first") {
            // Always pause Live transport first on its own tick so LomObjectRegistrar never collides
            if (parseInt(song.get("is_playing"), 10) !== 0) {
                song.call("stop_playing");
            }
            buildCtx.phase = "prepare_track";
            return;
        }

        if (buildCtx.phase === "prepare_track") {
            var trk = null;
            if (st.kitModeIdx === 2 || (st.kitModeIdx === 1 && st.slicedKit)) {
                // Create a fresh MIDI drum track when New Kit or Sliced Kit is chosen and current track already has clips
                var hostT = findHostMidiTrack(song);
                var existingArr = hostT.get("arrangement_clips");
                if (existingArr && existingArr.length >= 2) {
                    song.call("create_midi_track", -1);
                    trk = new LiveAPI("live_set tracks " + (song.getcount("tracks") - 1));
                } else {
                    trk = hostT;
                }
                var kLabel = st.kitModeIdx === 1 ? "Sliced Kit" : KIT_PRESETS[st.kitPresetIdx].label;
                try { trk.set("name", "Drums · " + kLabel); } catch (eN) {}
                tryInsertDrumInstrument(trk);
                if (st.kitModeIdx === 2) {
                    // Also trigger background SFZ/WAV build when HypnoMix app is open
                    httpPost("/api/m4l/groove_drummer/build_kit", {
                        style: STYLE_KEYS[st.styleIdx],
                        bpm: st.bpm,
                        kit_mode: "new_kit",
                        kit_preset: KIT_PRESETS[st.kitPresetIdx].id,
                        apply_to_engine: false
                    }, null);
                }
            } else {
                trk = findHostMidiTrack(song);
                tryInsertDrumInstrument(trk);
            }
            buildCtx.trackPath = trk.unquotedpath;
            buildCtx.phase = "write_clips";
            return;
        }

        if (buildCtx.phase === "write_clips") {
            if (st.buildStep >= buildCtx.clips.length) {
                buildCtx.phase = "finish";
                return;
            }
            var trkApi = new LiveAPI(buildCtx.trackPath);
            var secClip = buildCtx.clips[st.buildStep];
            var slotIdx = st.buildStep;

            while (song.getcount("scenes") <= slotIdx) {
                song.call("create_scene", -1);
            }
            var slot = new LiveAPI(trkApi.unquotedpath + " clip_slots " + slotIdx);
            if (parseInt(slot.get("has_clip"), 10) === 1) {
                slot.call("delete_clip");
            }
            slot.call("create_clip", secClip.length_beats);
            var sClip = new LiveAPI(slot.unquotedpath + " clip");
            sClip.set("name", secClip.name);
            try { sClip.set("color_index", secClip.live_color); } catch (ec) {}
            sClip.set("loop_end", secClip.length_beats);
            writeNotesToLiveClip(sClip, secClip.notes);

            // Stamp onto Arrangement timeline at exact section start_beat
            var placed = false;
            try {
                trkApi.call("duplicate_clip_to_arrangement", "id", sClip.id, secClip.start_beat);
                placed = true;
            } catch (ed1) {}
            if (!placed) {
                try {
                    sClip.call("duplicate_clip_to_arrangement", secClip.start_beat);
                    placed = true;
                } catch (ed2) {}
            }
            if (!placed) {
                try {
                    var resArr = trkApi.call("create_midi_clip", secClip.start_beat, secClip.length_beats);
                    if (resArr && resArr.length >= 2) {
                        var aClip = new LiveAPI("id " + resArr[1]);
                        aClip.set("name", secClip.name);
                        try { aClip.set("color_index", secClip.live_color); } catch (ec2) {}
                        writeNotesToLiveClip(aClip, secClip.notes);
                    }
                } catch (ed3) {}
            }

            st.buildStep++;
            flash("Built " + st.buildStep + "/" + st.buildTotal + ": " + secClip.name, 4000);
            redraw();
            return;
        }

        if (buildCtx.phase === "finish") {
            buildTask.cancel();
            try { song.set("back_to_arranger", 0); } catch (eb) {}
            try {
                song.set("current_song_time", 0.0);
                song.set("loop_start", 0.0);
                song.set("loop_length", buildCtx.totalBeats);
                var appV = new LiveAPI("live_app view");
                appV.call("show_view", "Arranger");
            } catch (ev) {}
            // Mute live real-time generator so Arrangement MIDI clips play cleanly without doubling
            st.livePlay = false;
            outlet(1, "liveplay_off", 0);
            st.building = false;
            var doneTotal = st.buildTotal;
            var totalBars = Math.round(buildCtx.totalBeats / 4.0);
            buildCtx = null;
            flash("Built " + doneTotal + " sections (" + totalBars + " bars) on Arrangement! Press Play.", 6500);
            redraw();
        }
    } catch (err) {
        if (buildTask) buildTask.cancel();
        st.building = false;
        buildCtx = null;
        flash("Build error: " + String(err), 6000);
        redraw();
    }
}

// ---------------------------------------------------------------- UI Visualization & X-Y Pad Interaction
function updateGridDisplay(barNotes) {
    var g = [[], [], [], []];
    for (var s = 0; s < 16; s++) { g[0].push(0); g[1].push(0); g[2].push(0); g[3].push(0); }
    for (var i = 0; i < barNotes.length; i++) {
        var n = barNotes[i];
        var stp = clamp(Math.round(n.start_time * 4.0), 0, 15);
        var row = n.pitch === KICK ? 3 : ((n.pitch === SNARE || n.pitch === RIM || n.pitch === CLAP) ? 2 :
                  ((n.pitch === TOM_LOW || n.pitch === TOM_MID || n.pitch === TOM_HIGH) ? 1 : 0));
        if (n.velocity > g[row][stp]) g[row][stp] = n.velocity;
    }
    st.activeGrid = g;
}

function drawText(str, x, y, rgba, sz, bold) {
    mgraphics.select_font_face(bold ? "Arial Bold" : "Arial");
    mgraphics.set_font_size(sz);
    mgraphics.set_source_rgba(rgba[0], rgba[1], rgba[2], rgba[3]);
    mgraphics.move_to(x, y);
    mgraphics.show_text(String(str));
}

function drawButton(label, x, y, w, h, accent, actId) {
    mgraphics.set_source_rgba(accent[0], accent[1], accent[2], accent[3]);
    mgraphics.rectangle_rounded(x, y, w, h, 5, 5);
    mgraphics.fill();
    mgraphics.select_font_face("Arial Bold");
    mgraphics.set_font_size(9.5);
    var tw = mgraphics.text_measure(label)[0];
    drawText(label, x + Math.max(4, (w - tw) * 0.5), y + h * 0.66, [0.97, 0.95, 0.91, 1], 9.5, true);
    uiButtons.push({x: x, y: y, w: w, h: h, act: actId});
}

function paint() {
    uiButtons = [];
    mgraphics.set_source_rgba(0.11, 0.11, 0.12, 1.0);
    mgraphics.rectangle(0, 0, W, H);
    mgraphics.fill();

    var ink = [0.94, 0.92, 0.88, 1.0];
    var mute = [0.60, 0.58, 0.55, 1.0];
    var amber = [0.85, 0.53, 0.28, 1.0];
    var teal = [0.34, 0.66, 0.62, 1.0];

    // Title
    drawText("HYPNOMIX GROOVE DRUMMER", 8, 15, ink, 9.5, true);

    // 2D X-Y Pad (Complexity x Energy)
    mgraphics.set_source_rgba(0.16, 0.16, 0.18, 1.0);
    mgraphics.rectangle_rounded(XY_RECT.x, XY_RECT.y, XY_RECT.w, XY_RECT.h, 6, 6);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.28, 0.28, 0.30, 1.0);
    mgraphics.set_line_width(1.0);
    mgraphics.move_to(XY_RECT.x + XY_RECT.w * 0.5, XY_RECT.y + 4);
    mgraphics.line_to(XY_RECT.x + XY_RECT.w * 0.5, XY_RECT.y + XY_RECT.h - 4);
    mgraphics.move_to(XY_RECT.x + 4, XY_RECT.y + XY_RECT.h * 0.5);
    mgraphics.line_to(XY_RECT.x + XY_RECT.w - 4, XY_RECT.y + XY_RECT.h * 0.5);
    mgraphics.stroke();

    drawText("LOUD", XY_RECT.x + 6, XY_RECT.y + 11, mute, 7.5, true);
    drawText("SOFT", XY_RECT.x + 6, XY_RECT.y + XY_RECT.h - 4, mute, 7.5, true);
    drawText("SIMPLE", XY_RECT.x + 42, XY_RECT.y + XY_RECT.h - 4, mute, 7.5, false);
    drawText("BUSY", XY_RECT.x + XY_RECT.w - 28, XY_RECT.y + XY_RECT.h - 4, mute, 7.5, true);

    var px = XY_RECT.x + 8 + st.complexity * (XY_RECT.w - 16);
    var py = XY_RECT.y + 8 + (1.0 - st.energy) * (XY_RECT.h - 16);
    mgraphics.set_source_rgba(0.85, 0.53, 0.28, 0.26);
    mgraphics.arc(px, py, 12, 0, Math.PI * 2);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.95, 0.64, 0.34, 1.0);
    mgraphics.arc(px, py, 5.5, 0, Math.PI * 2);
    mgraphics.fill();

    // Status line under X-Y Pad
    var barNow = Math.floor(st.songBeat / 4.0);
    var secNow = currentSectionAtBar(barNow);
    var dnaActive = activeSeedDna();
    var leftFoot = dnaActive
        ? ("SEED: " + String(dnaActive.name).slice(0, 16))
        : (secNow.name + " · Bar " + (secNow.barInSec + 1) + "/" + secNow.secBars);
    drawText(leftFoot, 8, 151, dnaActive ? teal : amber, 8.5, true);
    drawText(Math.round(st.bpm) + " BPM", 118, 151, mute, 8.5, false);

    // Right-hand Action Buttons (Capture Clip + Build Full Song)
    var capLabel = st.seedSourceIdx === 2 ? "Capture Audio Clip" : "Capture Clip Groove";
    drawButton(capLabel, 542, 48, 190, 24, [0.22, 0.35, 0.38, 1.0], "capture");
    var buildLabel = st.building
        ? ("Building " + st.buildStep + "/" + st.buildTotal + "...")
        : "Build Full Song in Set";
    drawButton(buildLabel, 542, 78, 190, 28, [0.76, 0.40, 0.24, 1.0], "build");

    // 16-Step Live Groove Visualizer Strip (x = 172..732, y = 118..154)
    if (!st.playing && st.lastBarCached < 0) {
        updateGridDisplay(generateRealtimeBarNotes(0, secNow, false));
        st.lastBarCached = 0;
    }
    var gx = 172, gy = 116, gw = 560, gh = 34;
    mgraphics.set_source_rgba(0.14, 0.14, 0.16, 1.0);
    mgraphics.rectangle_rounded(gx, gy, gw, gh, 4, 4);
    mgraphics.fill();

    var cellW = (gw - 8) / 16.0;
    var cellH = (gh - 6) / 4.0;
    var activeStep = st.playing ? (Math.floor((st.songBeat % 4.0) * 4.0) % 16) : -1;
    var rowColors = [
        [0.45, 0.78, 0.82],
        [0.68, 0.54, 0.85],
        [0.94, 0.68, 0.32],
        [0.88, 0.44, 0.32]
    ];
    for (var s = 0; s < 16; s++) {
        var cx = gx + 4 + s * cellW;
        if (s === activeStep) {
            mgraphics.set_source_rgba(1.0, 1.0, 1.0, 0.10);
            mgraphics.rectangle(cx, gy + 2, cellW - 2, gh - 4);
            mgraphics.fill();
        }
        for (var r = 0; r < 4; r++) {
            var v = (st.activeGrid[r] && st.activeGrid[r][s]) || 0;
            var cy = gy + 3 + r * cellH;
            if (v > 0) {
                var rc = rowColors[r];
                var alpha = clamp(0.35 + (v / 127.0) * 0.65, 0.35, 1.0);
                mgraphics.set_source_rgba(rc[0], rc[1], rc[2], alpha);
            } else {
                mgraphics.set_source_rgba(0.22, 0.22, 0.25, s % 4 === 0 ? 0.85 : 0.45);
            }
            mgraphics.rectangle_rounded(cx + 1, cy + 0.5, cellW - 3, cellH - 1.5, 1.5, 1.5);
            mgraphics.fill();
        }
    }

    // Bottom Flash / Info Line
    var infoTxt = (nowMs() < st.flashUntil || !st.playing)
        ? st.flashMsg
        : ("Playing " + STYLE_KEYS[st.styleIdx] + " · " + secNow.name + (st.livePlay ? "" : " (Live Play Muted)"));
    drawText(infoTxt, 172, 163, mute, 8.5, false);
}

function updateXYFromMouse(x, y) {
    var nx = clamp((x - (XY_RECT.x + 8)) / (XY_RECT.w - 16), 0.0, 1.0);
    var ny = clamp(1.0 - (y - (XY_RECT.y + 8)) / (XY_RECT.h - 16), 0.0, 1.0);
    st.complexity = Math.round(nx * 100) / 100;
    st.energy = Math.round(ny * 100) / 100;
    invalidateBarCache();
    outlet(1, "sync_xy", Math.round(st.complexity * 100), Math.round(st.energy * 100));
    redraw();
}

function onclick(x, y) {
    st.draggingXY = false;
    if (x >= XY_RECT.x && x <= XY_RECT.x + XY_RECT.w && y >= XY_RECT.y && y <= XY_RECT.y + XY_RECT.h) {
        st.draggingXY = true;
        updateXYFromMouse(x, y);
        return;
    }
    for (var i = 0; i < uiButtons.length; i++) {
        var b = uiButtons[i];
        if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) {
            if (b.act === "capture") captureSelectedClip();
            else if (b.act === "build") startBuildFullSong();
            return;
        }
    }
}

function ondrag(x, y, but) {
    if (!but) { st.draggingXY = false; return; }
    if (st.draggingXY) updateXYFromMouse(x, y);
}
"""


def _js_styles_payload() -> dict:
    out = {}
    for k in GD.STYLE_ORDER:
        s = GD.STYLES[k]
        out[k] = {
            "id": s["id"],
            "label": s["label"],
            "bpm": s["bpm"],
            "kick_base": s["kick_base"],
            "kick_alt": s["kick_alt"],
            "kick_busy": s["kick_busy"],
            "snare_steps": s["snare_steps"],
            "ghost_steps": s.get("ghost_steps", []),
            "verse_rim": bool(s.get("verse_rim", False)),
            "clap_layer": bool(s.get("clap_layer", False)),
            "clap_chorus": bool(s.get("clap_chorus", False)),
            "tamb_quarter": bool(s.get("tamb_quarter", False)),
            "hat_mode": s["hat_mode"],
            "chorus_top": s["chorus_top"],
            "fill_flavor": s["fill_flavor"],
        }
    return out


def _js_kits_payload() -> list[dict]:
    return [
        {"id": k, "label": GD.BUILTIN_KIT_PRESETS[k]["label"]}
        for k in KIT_PRESET_KEYS
    ]


def render_js() -> str:
    return (
        JS.replace("__PORT__", str(app_port()))
        .replace("__W__", str(W))
        .replace("__H__", str(H))
        .replace("__STYLES_JSON__", json.dumps(_js_styles_payload()))
        .replace("__STYLE_KEYS_JSON__", json.dumps(list(GD.STYLE_ORDER)))
        .replace("__ARR_JSON__", json.dumps(GD.ARRANGEMENT_PRESETS))
        .replace("__ARR_KEYS_JSON__", json.dumps(ARR_KEYS))
        .replace("__KIT_PRESETS_JSON__", json.dumps(_js_kits_payload()))
    )


def controls() -> list[dict]:
    c: list[dict] = []

    def add(param, cls, label, rect, sat, scale=None, label_rect=None, **kw):
        c.append({
            "param": param, "cls": cls, "label": label, "rect": rect,
            "sat": sat, "scale": scale, "label_rect": label_rect, "kw": kw,
        })

    # Row 1: Menus (x = 172..530, y = 18) + Live Play & Fill Now buttons (x = 542..732, y = 18)
    add("style", "live.menu", "Style", [172, 18, 114, 15],
        _param_spec("Style", "Style", 2, 0, len(STYLE_SHORT) - 1, 0, STYLE_SHORT),
        label_rect=[172, 5, 114, 13])
    add("arrangement", "live.menu", "Structure", [292, 18, 112, 15],
        _param_spec("Arrangement", "Struct", 2, 0, len(ARR_ITEMS) - 1, 0, ARR_ITEMS),
        label_rect=[292, 5, 112, 13])
    add("seed_source", "live.menu", "Seed Source", [410, 18, 122, 15],
        _param_spec("Seed Source", "SeedSrc", 2, 0, len(SEED_SOURCE_ITEMS) - 1, 0, SEED_SOURCE_ITEMS),
        label_rect=[410, 5, 122, 13])

    add("liveplay", "live.text", "Live Play", [542, 18, 92, 22],
        _param_spec("Live Play", "LivePlay", 2, 0, 1, 1, ["off", "on"]),
        mode=1, text="Live Off", texton="Live Play ON", fontsize=9.5, label_rect=[542, 4, 92, 13])
    add("fillnow", "live.text", "Fill Now", [640, 18, 92, 22],
        _param_spec("Fill Now", "FillNow", 2, 0, 1, 0, ["off", "on"]),
        scale="bang_on_1", mode=0, text="Fill Now", texton="Fill Now!", fontsize=9.5, label_rect=[640, 4, 92, 13])

    # Row 2: Kit Mode & New Kit Menus (x = 172..404, y = 46) + Seed Numbox (x = 410..462, y = 46)
    add("kit_mode", "live.menu", "Kit Mode", [172, 46, 128, 15],
        _param_spec("Kit Mode", "KitMode", 2, 0, len(KIT_MODE_ITEMS) - 1, 0, KIT_MODE_ITEMS),
        label_rect=[172, 34, 128, 12])
    add("kit_preset", "live.menu", "New Kit", [306, 46, 118, 15],
        _param_spec("New Kit", "NewKit", 2, 0, len(KIT_PRESET_ITEMS) - 1, 0, KIT_PRESET_ITEMS),
        label_rect=[306, 34, 118, 12])
    add("seed", "live.numbox", "Seed", [430, 46, 48, 15],
        _param_spec("Seed", "Seed", 1, 1, 9999, 42, unit=0),
        label_rect=[430, 34, 48, 12])

    # Row 3: Expressive Dials (x = 172..526, y = 65..113)
    dials = [
        ("complexity", "Complex", 0, 100, 50, "pct", 5),
        ("energy",     "Energy",  0, 100, 58, "pct", 5),
        ("swing",      "Swing",   0, 65,  12, "pct", 5),
        ("pocket_ms",  "Pocket", -10, 25,  6, None,  2),
        ("humanize",   "Human",   0, 100, 55, "pct", 5),
        ("fill_amount","Fills",   0, 100, 55, "pct", 5),
        ("variation",  "Vary",    0, 100, 45, "pct", 5),
    ]
    for idx, (pname, lbl, lo, hi, init, scl, unit) in enumerate(dials):
        dx = 172 + idx * 51
        add(pname, "live.dial", lbl, [dx, 65, 46, 48],
            _param_spec(lbl, lbl, 0, lo, hi, init, unit=unit), scale=scl)
    return c


def build_patch(patch: dict) -> dict:
    """Construct the pure Max MIDI Effect patcher (zero gen~)."""
    p = patch["patcher"]
    keep = [
        b for b in p["boxes"]
        if b["box"].get("text") in ("midiin", "midiout") or b["box"].get("text") == "Device vertical limit"
    ]
    midiin_id = next((b["box"]["id"] for b in keep if b["box"].get("text") == "midiin"), "obj-1")
    midiout_id = next((b["box"]["id"] for b in keep if b["box"].get("text") == "midiout"), "obj-2")

    boxes = list(keep)
    lines = [{"patchline": {"source": [midiin_id, 0], "destination": [midiout_id, 0]}}]

    def box(bid: str, text: str, rect: list[float], nin: int, outs: list[str], **kw) -> dict:
        return {
            "box": dict(
                {
                    "id": bid,
                    "maxclass": "newobj",
                    "numinlets": nin,
                    "numoutlets": len(outs),
                    "outlettype": outs,
                    "patching_rect": rect,
                    "text": text,
                },
                **kw,
            )
        }

    def line(src: str, so: int, dst: str, di: int = 0) -> None:
        lines.append({"patchline": {"source": [src, so], "destination": [dst, di]}})

    # Core jsui panel (placed behind native Live menus/dials in presentation order: listed LAST in boxes? Wait:
    # in Max presentation order, boxes listed FIRST sit ON TOP of boxes listed later, just like device.py line 442!)
    ui_box = {
        "box": {
            "id": "gd-ui",
            "maxclass": "jsui",
            "filename": JS_FILE,
            "border": 0,
            "numinlets": 1,
            "numoutlets": 2,
            "outlettype": ["", ""],
            "parameter_enable": 0,
            "patching_rect": [240.0, 220.0, float(W), float(H)],
            "presentation": 1,
            "presentation_rect": [0.0, 0.0, float(W), float(H)],
        }
    }

    # Transport & LiveAPI readiness plumbing (pure Max MIDI + plugsync~)
    core_boxes = [
        box("gd-thisdev", "live.thisdevice", [240.0, 24.0, 86.0, 22.0], 1, ["bang", "int", "int"]),
        box("gd-defer", "deferlow", [240.0, 56.0, 60.0, 22.0], 1, [""]),
        box("gd-metro", "qmetro 4 @active 1", [360.0, 24.0, 118.0, 22.0], 2, ["bang"]),
        box("gd-sync", "plugsync~", [360.0, 56.0, 128.0, 22.0], 1,
            ["int", "int", "int", "float", "list", "float", "float", "int", "int"]),
        box("gd-pp-play", "prepend playing", [360.0, 92.0, 96.0, 22.0], 1, [""]),
        box("gd-pp-bpm", "prepend bpm", [468.0, 92.0, 82.0, 22.0], 1, [""]),
        box("gd-pp-beat", "prepend songbeat", [560.0, 92.0, 108.0, 22.0], 1, [""]),
        # MIDI Note output chain: jsui outlet 0 -> unpack 0 0 0. -> makenote 100 120 -> noteout
        box("gd-unpack-n", "unpack 0 0 0.", [240.0, 412.0, 92.0, 22.0], 1, ["int", "int", "float"]),
        box("gd-makenote", "makenote 100 120", [240.0, 444.0, 110.0, 22.0], 3, ["float", "float"]),
        box("gd-noteout", "noteout", [240.0, 478.0, 56.0, 22.0], 3, []),
        # Auxiliary control messages from jsui outlet 1: flush, sync_xy, liveplay_off
        box("gd-route-ctl", "route flush sync_xy liveplay_off", [420.0, 412.0, 188.0, 22.0], 1, ["", "", "", ""]),
        {"box": {"id": "gd-msg-flush", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""],
                 "patching_rect": [420.0, 444.0, 40.0, 22.0], "text": "flush"}},
        box("gd-unpack-xy", "unpack 0. 0.", [480.0, 444.0, 84.0, 22.0], 1, ["float", "float"]),
        box("gd-set-cx", "prepend set", [480.0, 476.0, 76.0, 22.0], 1, [""]),
        box("gd-set-en", "prepend set", [568.0, 476.0, 76.0, 22.0], 1, [""]),
        box("gd-set-lp", "prepend set", [656.0, 476.0, 76.0, 22.0], 1, [""]),
    ]

    line("gd-thisdev", 0, "gd-defer", 0)
    line("gd-defer", 0, "gd-ui", 0)
    line("gd-thisdev", 0, "gd-metro", 0)
    line("gd-metro", 0, "gd-sync", 0)
    line("gd-sync", 0, "gd-pp-play", 0)
    line("gd-sync", 3, "gd-pp-bpm", 0)
    line("gd-sync", 6, "gd-pp-beat", 0)
    line("gd-pp-play", 0, "gd-ui", 0)
    line("gd-pp-bpm", 0, "gd-ui", 0)
    line("gd-pp-beat", 0, "gd-ui", 0)

    line("gd-ui", 0, "gd-unpack-n", 0)
    line("gd-unpack-n", 0, "gd-makenote", 0)
    line("gd-unpack-n", 1, "gd-makenote", 1)
    line("gd-unpack-n", 2, "gd-makenote", 2)
    line("gd-makenote", 0, "gd-noteout", 0)
    line("gd-makenote", 1, "gd-noteout", 1)

    line("gd-ui", 1, "gd-route-ctl", 0)
    line("gd-route-ctl", 0, "gd-msg-flush", 0)
    line("gd-msg-flush", 0, "gd-makenote", 0)
    line("gd-route-ctl", 1, "gd-unpack-xy", 0)
    line("gd-unpack-xy", 0, "gd-set-cx", 0)
    line("gd-unpack-xy", 1, "gd-set-en", 0)
    line("gd-set-cx", 0, "c-complexity", 0)
    line("gd-set-en", 0, "c-energy", 0)
    line("gd-route-ctl", 2, "gd-set-lp", 0)
    line("gd-set-lp", 0, "c-liveplay", 0)

    # Native Live controls (listed BEFORE ui_box so they sit in front of jsui on the presentation canvas!)
    ctl_boxes: list[dict] = []
    for idx, c in enumerate(controls()):
        bid = f"c-{c['param']}"
        px = 760.0 + (idx % 4) * 145.0
        py = 24.0 + (idx // 4) * 110.0
        b = {
            "id": bid,
            "maxclass": c["cls"],
            "numinlets": 1,
            "numoutlets": 2,
            "outlettype": ["", ""],
            "parameter_enable": 1,
            "patching_rect": [px, py, float(c["rect"][2]), float(c["rect"][3])],
            "presentation": 1,
            "presentation_rect": [float(v) for v in c["rect"]],
            "saved_attribute_attributes": c["sat"],
            "varname": c["param"],
        }
        if c["cls"] == "live.dial":
            b.update(numoutlets=2, outlettype=["", "float"])
        elif c["cls"] == "live.menu":
            b.update(numoutlets=3, outlettype=["", "", "float"])
        elif c["cls"] == "live.numbox":
            b.update(numoutlets=2, outlettype=["", "float"])
        b.update(c["kw"])
        ctl_boxes.append({"box": b})

        src = bid
        if c["scale"] == "pct":
            ctl_boxes.append(box(f"{bid}-div", "/ 100.", [px, py + 54.0, 44.0, 22.0], 2, ["float"]))
            line(src, 0, f"{bid}-div", 0)
            src = f"{bid}-div"
        elif c["scale"] == "bang_on_1":
            ctl_boxes.append(box(f"{bid}-sel", "sel 1", [px, py + 54.0, 40.0, 22.0], 2, ["bang", ""]))
            line(src, 0, f"{bid}-sel", 0)
            src = f"{bid}-sel"

        ctl_boxes.append(box(f"{bid}-prep", f"prepend {c['param']}", [px, py + 82.0, 116.0, 22.0], 1, [""]))
        line(src, 0, f"{bid}-prep", 0)
        line(f"{bid}-prep", 0, "gd-ui", 0)

        if c["cls"] != "live.dial" and c["label_rect"]:
            lr = [float(v) for v in c["label_rect"]]
            ctl_boxes.append({
                "box": {
                    "id": f"{bid}-lbl",
                    "maxclass": "live.comment",
                    "text": c["label"],
                    "numinlets": 1,
                    "numoutlets": 0,
                    "fontsize": 8.5,
                    "patching_rect": [px, py - 15.0, lr[2], 14.0],
                    "presentation": 1,
                    "presentation_rect": lr,
                }
            })

    p["boxes"] = ctl_boxes + [ui_box] + core_boxes + boxes
    p["lines"] = lines
    p["openinpresentation"] = 1
    p["devicewidth"] = float(W)
    p["title"] = DEVICE_NAME
    p["description"] = (
        "HypnoMix Groove Drummer: studio session drummer, X-Y groove pad, seed groove extractor, "
        "and 1-click full-song arrangement builder"
    )
    if "project" in p and isinstance(p["project"], dict):
        p["project"]["amxdtype"] = 1835887981  # 'mmmm' = Max MIDI Effect
    return patch


def build(out: str | Path, tpl: str | Path | None = None) -> Path:
    """Write `HypnoMix Groove Drummer.amxd` + `hypnomix_groove_drummer.js` into `out`."""
    tpl_path = Path(tpl) if tpl else midi_template()
    if tpl_path and tpl_path.is_file():
        head, patch = D.read_amxd(tpl_path)
    else:
        head, patch = FALLBACK_MIDI_HEAD, _fallback_midi_patch()

    out_dir = Path(out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / JS_FILE).write_text(render_js(), encoding="utf-8")
    D.write_amxd(out_dir / AMXD_FILE, head, build_patch(patch))
    return out_dir


def main() -> None:
    ap = argparse.ArgumentParser(
        prog="hypnomix groovedrummerdevice",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--out", help="folder to write into (default: your Live User Library Max MIDI Effect folder)")
    ap.add_argument("--template", help="a blank 'Max MIDI Effect.amxd' (default: the one inside your Live)")
    args = ap.parse_args()

    from hypnomix.install import user_library, user_library_words

    lib = user_library()
    out = Path(args.out).expanduser() if args.out else (lib / "Presets" / "MIDI Effects" / "Max MIDI Effect" / DEVICE_NAME)
    if not args.out and not lib.is_dir():
        sys.exit(f"no Live User Library at {user_library_words()}: say where to write with --out FOLDER")

    try:
        od = build(out, args.template)
    except (OSError, ValueError) as e:      # ValueError: the template is not a blank Max device (read_amxd)
        sys.exit(str(e))
    print(f"wrote {od / AMXD_FILE}\n      {od / JS_FILE}   (keep the two together)")
    print(f"In Live: drag {DEVICE_NAME} from MIDI Effects -> Max MIDI Effect onto a MIDI track.")


if __name__ == "__main__":
    main()
