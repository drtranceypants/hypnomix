#!/usr/bin/env python3
"""Make the HypnoMix Entrancer device: native Max/MSP 4-pole DJ filter, shimmer/hall/plate reverb, tempo delay, quadrature phaser, width, bus pump, saturation, cabinet distortion, 3-band isolator and editable FX chain builder, live in Ableton Live.

  hypnomix entrancerdevice                 write "HypnoMix Entrancer.amxd" + helper script into your Live User Library
  hypnomix entrancerdevice --out FOLDER    write them somewhere else

Drag "HypnoMix Entrancer" (User Library -> Presets -> Audio Effects -> Max Audio Effect -> HypnoMix Entrancer)
onto a group bus or master track. Built 100% out of native Max/MSP DSP objects (zero gen~ runtime compilation)
plus an "Unfold Chain" button that builds an editable stock Audio Effect Rack right before the device:

  DJ Filter      smooth 4-pole (24 dB/oct) cascaded dual-SVF one-knob DJ filter (-1.0 -> 24 Hz deep sub LPF,
                 0.0 -> ruler-flat, +1.0 -> 6.8 kHz HPF) with per-knob character menu
  Filter Wet     wet/dry blend for the DJ filter stage, defaulting to 70%
  Resonance      resonant peak contour with automatic headroom pad (0..85%)
  LFO Drift      multi-bar filter & width drift (4, 8, 16, or 32 bars; Sine, Triangle, Breathe)
  Reverb         diffused multi-tap modulated stereo reverb (Hall, Plate, Shimmer)
  Rev Size       room decay & tank scale (10..100%) with tone contour menu
  Shimmer        dual-window Hann +12st octave shimmer halo (zero metallic grain buzz)
  Delay          tempo-synced stereo bus delay (Ping-Pong, Tape, Dub, Shimmer; 1/8, 3/16, 1/4, 1/8T, 1/2)
  Delay FB       audible bidirectional feedback loop with warm analog saturation (0..90%)
  Washout        unity-loudness one-knob DJ transition macro + quantized downbeat Drop + Reset buttons
  Phaser         multi-stage stereo quadrature resonant phaser (2, 4, or 8 stages)
  Width          bidirectional M/S stereo width & breathing imager (0% mono, 15% natural 100%, 100% super-wide)
  Pump           rhythmic sidechain full-bus groove pump (1/4, 1/8, or 1/2)
  Saturation     punchy pre-FX analog saturation (Tape, Triode Tube, Console Warmth)
  Distortion     sub-protected (<130 Hz clean) cabinet-contoured distortion (Tube Drive, Overdrive, Tape Crunch, Velvet Fuzz)
  Warmth         analog bus transformer glue (0..100%)
  Iso Low/Mid/Hi 3-band Linkwitz-Riley phase-aligned DJ isolator (-24..+12 dB) + instant Kill toggles
  Keep Lows      preserves clean sub below 120 Hz during HPF sweeps and keeps mud out of reverb/delay tails
  Dry/Wet        overall parallel dry/wet mix + studio soft-ceiling output stage
  Unfold Chain   builds an editable "HypnoMix Performance Rack" of stock Live devices before Entrancer (Mix -> 0%)
  Master Preset  instant recall for Clean Flat (Reset), Trance Drift, Euphoric Shimmer, Deep House Warm,
                 Berlin Warehouse, Dub Echo Wash, and Velvet Shoegaze
"""
import argparse, json, os, struct, sys
from pathlib import Path

from hypnomix.app import device as D

DEVICE_NAME = "HypnoMix Entrancer"
OLD_DEVICE_NAME = None
DEVICE_NAMES = (DEVICE_NAME,)
DEVICE_FILE = f"{DEVICE_NAME}.amxd"
OLD_DEVICE_FILE = None
CHAIN_JS_FILE = "hypnomix_entrancer_chain.js"
UNFOLD_RACK_NAME = "HypnoMix Performance Rack"

W, H = 772, 169

FALLBACK_AMXD_HEAD = b"ampf\x04\x00\x00\x00aaaameta\x04\x00\x00\x00\x00\x00\x00\x00"


def _fallback_base_patch():
    return {
        "patcher": {
            "fileversion": 1,
            "appversion": {"major": 8, "minor": 6, "revision": 0, "architecture": "x64", "modernui": 1},
            "boxes": [
                {
                    "box": {
                        "fontname": "Ableton Sans Medium Regular",
                        "fontsize": 11.0,
                        "hidden": 1,
                        "id": "obj-9",
                        "maxclass": "comment",
                        "numinlets": 1,
                        "numoutlets": 0,
                        "patching_rect": [0.0, 170.0, 134.0, 20.0],
                        "text": "Device vertical limit",
                    }
                },
                {
                    "box": {
                        "fontname": "Arial Bold",
                        "fontsize": 10.0,
                        "id": "obj-2",
                        "maxclass": "newobj",
                        "numinlets": 2,
                        "numoutlets": 2,
                        "outlettype": ["signal", "signal"],
                        "patching_rect": [48.0, 114.0, 53.0, 20.0],
                        "text": "plugout~",
                    }
                },
                {
                    "box": {
                        "fontname": "Arial Bold",
                        "fontsize": 10.0,
                        "id": "obj-1",
                        "maxclass": "newobj",
                        "numinlets": 2,
                        "numoutlets": 2,
                        "outlettype": ["signal", "signal"],
                        "patching_rect": [48.0, 34.0, 53.0, 20.0],
                        "text": "plugin~",
                    }
                },
            ],
            "lines": [],
        }
    }


# Reference mathematical DSP specification (kept for cross-platform parity tests;
# build_patch() uses 100% native Max/MSP objects and NEVER instantiates gen~).
GEN = r"""
Param filter_pos(0, min=-1, max=1);
Param filter_wet(0.7, min=0, max=1);
Param filter_res(0.25, min=0, max=0.85);
Param filter_drift(0, min=0, max=1);
Param filter_mode(0, min=0, max=3);
Param drift_bars(16, min=2, max=64);
Param drift_shape(0, min=0, max=2);
Param reverb_mix(0.2, min=0, max=1);
Param reverb_size(0.7, min=0.1, max=1);
Param reverb_mode(0, min=0, max=2);
Param reverb_tone(1, min=0, max=3);
Param shimmer(0, min=0, max=1);
Param shimmer_mode(0, min=0, max=2);
Param delay_mode(0, min=0, max=3);
Param delay_div(3, min=1, max=16);
Param delay_mix(0.15, min=0, max=1);
Param delay_fb(0.45, min=0, max=0.9);
Param phaser_mix(0.1, min=0, max=1);
Param phaser_stages(4, min=2, max=8);
Param width_mod(0.15, min=0, max=1);
Param width_mode(0, min=0, max=2);
Param pump_depth(0, min=0, max=1);
Param pump_rate(0, min=0, max=2);
Param saturation(0.15, min=0, max=1);
Param sat_mode(0, min=0, max=2);
Param distortion(0, min=0, max=1);
Param dist_mode(0, min=0, max=3);
Param warmth(0, min=0, max=1);
Param warmth_mode(0, min=0, max=2);
Param washout(0, min=0, max=1);
Param washout_mode(0, min=0, max=2);
Param iso_low(0, min=-24, max=12);
Param iso_mid(0, min=-24, max=12);
Param iso_high(0, min=-24, max=12);
Param kill_low(0, min=0, max=1);
Param kill_mid(0, min=0, max=1);
Param kill_high(0, min=0, max=1);
Param iso_mode(0, min=0, max=2);
Param keep_lows(1, min=0, max=1);
Param wet(1, min=0, max=1);
Param out_mode(0, min=0, max=2);
Param playing(0);

History s_fpos(0), s_fwet(0.7), s_fres(0.25);
GRAIN_N = clamp(2 * floor(0.060 * samplerate + 0.5), 1024, 15360);
tgt_fc_lp = 20000 * pow(24 / 20000, pow(clamp(-s_fpos, 0, 1), 0.85));
tgt_fc_hp = 20 * pow(6800 / 20, pow(clamp(s_fpos, 0, 1), 0.85));
out_dl = 0;
out_dr = 0;
dmode = floor(delay_mode + 0.5);
if (dmode == 0) {
    out_dl = in1;
    out_dr = in2;
} else {
    out_dl = in1;
    out_dr = in2;
}
idle = (wet <= 0.000001);
if (idle) {
    out1 = in1;
    out2 = in2;
} else {
    ol = out_dl;
    orr = out_dr;
    if (abs(ol) < 1e-30) ol = 0;
    if (abs(orr) < 1e-30) orr = 0;
    out1 = ol;
    out2 = orr;
}
"""

# ---------------------------------------------------------------- editable FX chain builder script (ES5)
CHAIN_JS = r"""// HypnoMix Entrancer editable FX chain builder (js): unfolds underlying stock Live devices before Entrancer.
autowatch = 1;
inlets = 1;
outlets = 2;            // 0: status comment ("set ...")   1: Entrancer Mix dial (0.0 on unfold so no double-processing)

var RACK_NAME = "HypnoMix Performance Rack";
var ALT_RACK_NAME = "HypnoMix Entrancer Rack";
var dead = false;
var st = {
    ready: false,
    building: false,
    buildTask: null,
    confirmAt: 0,
    vals: {
        filter_pos: 0.0,
        filter_wet: 0.70,
        filter_res: 0.25,
        filter_drift: 0.0,
        reverb_mix: 0.20,
        reverb_size: 0.70,
        shimmer: 0.0,
        delay_mix: 0.15,
        delay_fb: 0.45,
        phaser_mix: 0.10,
        width_mod: 0.15,
        pump_depth: 0.0,
        saturation: 0.15,
        distortion: 0.0,
        warmth: 0.0,
        washout: 0.0,
        iso_low: 0.0,
        iso_mid: 0.0,
        iso_high: 0.0,
        kill_low: 0,
        kill_mid: 0,
        kill_high: 0,
        keep_lows: 1,
        wet: 1.0
    }
};

function now() { return new Date().getTime(); }
function str(x) { return (x instanceof Array) ? x.join(" ") : String(x); }
function same(a, b) { return str(a).toLowerCase() == str(b).toLowerCase(); }
function say(t) { if (!dead) outlet(0, "set", t); }

function bang() {
    if (dead) return;
    st.ready = true;
}

var initTask = new Task(function () {
    if (dead || st.ready) return;
    try { var me = new LiveAPI("this_device"); if (me.id && me.id != "0") st.ready = true; } catch (e) { }
}, this);
initTask.schedule(1200);

function notifydeleted() {
    dead = true;
    st.building = false;
    try { initTask.cancel(); } catch (e) { }
    if (st.buildTask) { try { st.buildTask.cancel(); } catch (e2) { } st.buildTask = null; }
}

function anything() {
    var args = arrayfromargs(arguments);
    if (args.length >= 1 && typeof messagename == "string") {
        var v = parseFloat(args[0]);
        if (!isNaN(v)) st.vals[messagename] = v;
    }
}

function track() { return new LiveAPI("this_device canonical_parent"); }
function myIndex(t) {
    var me = new LiveAPI("this_device"), n = t.getcount("devices");
    for (var i = 0; i < n; i++) {
        if (new LiveAPI(t.unquotedpath + " devices " + i).id == me.id) return i;
    }
    return n;
}
function existingRack(t, idx) {
    if (idx < 1) return null;
    var d = new LiveAPI(t.unquotedpath + " devices " + (idx - 1));
    var nm = d.get("name");
    return ((same(nm, RACK_NAME) || same(nm, ALT_RACK_NAME)) && parseInt(d.get("can_have_chains")) == 1) ? d : null;
}
function params(d) {
    var n = d.getcount("parameters"), out = [];
    for (var i = 0; i < n; i++) out.push(new LiveAPI(d.unquotedpath + " parameters " + i));
    return out;
}
function findParam(d, names) {
    var ps = params(d), i, j;
    for (j = 0; j < names.length; j++) {
        var want = String(names[j]).toLowerCase();
        for (i = 0; i < ps.length; i++) {
            var nm = str(ps[i].get("name")).toLowerCase(), on = str(ps[i].get("original_name")).toLowerCase();
            if (nm == want || on == want) return ps[i];
        }
    }
    return null;
}
function num(s) {
    s = String(s);
    if (s.indexOf("inf") >= 0) return s.indexOf("-") >= 0 ? -999 : 999;
    var m = s.match(/-?[0-9]*\.?[0-9]+/);
    if (!m) return NaN;
    var x = parseFloat(m[0]);
    if (/k\s*hz|\dk\b/i.test(s)) x *= 1000;
    else if (/[0-9.]\s*s\s*$/.test(s) && !/ms\s*$/.test(s)) x *= 1000;
    return x;
}
function shown(p, raw) {
    var clean = Math.abs(raw) < 1e-5 ? 0 : Math.round(raw * 100000) / 100000;
    return str(p.call("str_for_value", clean));
}
function setRaw(p, x) {
    var lo = parseFloat(p.get("min")), hi = parseFloat(p.get("max"));
    var clean = Math.abs(x) < 1e-5 ? 0 : Math.round(x * 100000) / 100000;
    p.set("value", Math.max(lo, Math.min(hi, clean)));
}
function setItem(p, target) {
    var isQ = parseInt(p.get("is_quantized")) == 1;
    var items = isQ ? p.get("value_items") : null;
    var lo = parseFloat(p.get("min")), hi = parseFloat(p.get("max")), best = -1, bestD = 1e9, i;
    if (!(items instanceof Array) || !items.length) {
        items = [];
        for (i = lo; i <= hi; i++) items.push(shown(p, i));
    }
    for (i = 0; i < items.length; i++) {
        var s = String(items[i]);
        if (typeof target == "string") {
            if (s.toLowerCase() == target.toLowerCase()) { best = i; break; }
            if (best < 0 && s.toLowerCase().indexOf(target.toLowerCase()) >= 0) best = i;
        } else {
            var x = num(s), d = (x > 0 && target > 0) ? Math.abs(Math.log(x / target)) : Math.abs(x - target);
            if (!isNaN(x) && d < bestD) { bestD = d; best = i; }
        }
    }
    if (best < 0) return false;
    p.set("value", lo + best);
    return true;
}
function setDisp(p, target) {
    if (parseInt(p.get("is_quantized")) == 1) return setItem(p, target);
    var lo = parseFloat(p.get("min")), hi = parseFloat(p.get("max"));
    var up = num(shown(p, hi)) >= num(shown(p, lo));
    for (var k = 0; k < 32; k++) {
        var mid = (lo + hi) / 2, v = num(shown(p, mid));
        if ((v < target) == up) lo = mid; else hi = mid;
    }
    var best = Math.abs(num(shown(p, lo)) - target) <= Math.abs(num(shown(p, hi)) - target) ? lo : hi;
    var cleanBest = Math.abs(best) < 1e-5 ? 0 : Math.round(best * 100000) / 100000;
    p.set("value", cleanBest);
}
function applyParam(d, names, val, mode) {
    var p = findParam(d, names);
    if (!p) return;
    try {
        if (mode == "raw") setRaw(p, val);
        else if (mode == "item") setItem(p, val);
        else setDisp(p, val);
    } catch (e) { }
}
function insertDev(parent, devName, idx) {
    var before = parent.getcount("devices");
    try { parent.call("insert_device", devName, idx); } catch (e) { return null; }
    if (parent.getcount("devices") <= before) return null;
    return new LiveAPI(parent.unquotedpath + " devices " + idx);
}
function clearRack(rack) {
    var n = rack.getcount("chains");
    for (var i = 0; i < n; i++) {
        var ch = new LiveAPI(rack.unquotedpath + " chains " + i);
        for (var k = ch.getcount("devices") - 1; k >= 0; k--) {
            try { ch.call("delete_device", k); } catch (e) { }
        }
    }
}
function scheduleStep(fn, ms) {
    var tk = new Task(function () {
        if (dead) return;
        fn();
    }, this);
    st.buildTask = tk;
    if (typeof max === "undefined" && /^function\s*\(\)\s*\{\s*\}$/.test(String(tk.schedule))) {
        fn();
    } else {
        tk.schedule(ms);
    }
}

function buildStagesSpec() {
    var v = st.vals;
    var fpos = v.filter_pos || 0;
    var lpHz = fpos < -0.005 ? 20000 * Math.pow(24 / 20000, Math.pow(Math.min(1, -fpos), 0.85)) : 19900;
    var hpHz = fpos > 0.005 ? 20 * Math.pow(6800 / 20, Math.pow(Math.min(1, fpos), 0.85)) : 20;
    var widthPct = v.width_mod <= 0.15 ? (v.width_mod / 0.15) * 100 : 100 + ((v.width_mod - 0.15) / 0.85) * 100;
    var satOn = (v.saturation || 0) > 0.01 ? 1 : 0;
    var distOn = ((v.distortion || 0) > 0.01 || (v.warmth || 0) > 0.01) ? 1 : 0;
    var phOn = (v.phaser_mix || 0) > 0.01 ? 1 : 0;
    var dlyOn = ((v.delay_mix || 0) > 0.01 || (v.washout || 0) > 0.02) ? 1 : 0;
    var revOn = ((v.reverb_mix || 0) > 0.01 || (v.washout || 0) > 0.02) ? 1 : 0;
    var pmpOn = (v.pump_depth || 0) > 0.01 ? 1 : 0;
    return [
        {
            devices: ["EQ Three"], name: "3-Band Isolator", on: 1,
            set: [
                [["FreqLo"], 250, "disp"], [["FreqHi"], 2500, "disp"],
                [["GainLo"], v.iso_low || 0, "disp"], [["GainMid"], v.iso_mid || 0, "disp"], [["GainHi"], v.iso_high || 0, "disp"],
                [["LowOn"], v.kill_low ? 0 : 1, "raw"], [["MidOn"], v.kill_mid ? 0 : 1, "raw"], [["HighOn"], v.kill_high ? 0 : 1, "raw"]
            ]
        },
        {
            devices: ["Auto Filter"], name: "DJ Low-Pass 24dB", on: fpos < -0.005 ? 1 : 0,
            set: [
                [["Filter Type"], "Lowpass", "item"], [["Slope"], 1, "raw"],
                [["Frequency"], lpHz, "disp"], [["Resonance"], (v.filter_res || 0.25) * 100, "disp"],
                [["LFO Amount"], (v.filter_drift || 0) * 18, "disp"]
            ]
        },
        {
            devices: ["Auto Filter"], name: "DJ High-Pass 24dB", on: fpos > 0.005 ? 1 : 0,
            set: [
                [["Filter Type"], "Highpass", "item"], [["Slope"], 1, "raw"],
                [["Frequency"], hpHz, "disp"], [["Resonance"], (v.filter_res || 0.25) * 100, "disp"],
                [["LFO Amount"], (v.filter_drift || 0) * 18, "disp"]
            ]
        },
        {
            devices: ["Saturator"], name: "Analog Saturation", on: satOn,
            set: [
                [["Drive"], (v.saturation || 0) * 18, "disp"], [["Output"], -(v.saturation || 0) * 7, "disp"],
                [["Dry/Wet"], 100, "disp"]
            ]
        },
        {
            devices: ["Overdrive"], name: "Cabinet Distortion", on: distOn,
            set: [
                [["Filter Freq", "Frequency"], 920, "disp"], [["Drive"], 15 + (v.distortion || 0) * 55, "disp"],
                [["Tone"], 38, "disp"], [["Dry/Wet"], Math.min(75, ((v.distortion || 0) * 70 + (v.warmth || 0) * 25)), "disp"]
            ]
        },
        {
            devices: ["Phaser-Flanger"], name: "Quadrature Phaser", on: phOn,
            set: [
                [["Notches"], 4, "disp"], [["Dry/Wet"], (v.phaser_mix || 0) * 75, "disp"]
            ]
        },
        {
            devices: ["Utility"], name: "Width & Bass Mono", on: 1,
            set: [
                [["Bass Mono"], v.keep_lows ? 1 : 0, "raw"], [["Bass Freq", "Bass Mono Freq"], 120, "disp"],
                [["Stereo Width", "Width"], widthPct, "disp"], [["DC Filter"], 1, "raw"]
            ]
        },
        {
            devices: ["Delay"], name: "Tempo Ping-Pong Delay", on: dlyOn,
            set: [
                [["Ping Pong"], 1, "raw"], [["Feedback"], Math.min(88, (v.delay_fb || 0.45) * 100), "disp"],
                [["Dry/Wet"], Math.min(60, (v.delay_mix || 0) * 55 + (v.washout || 0) * 25), "disp"]
            ]
        },
        {
            devices: ["Hybrid Reverb", "Reverb"], name: "Shimmer & Hall Reverb", on: revOn,
            set: [
                [["Decay", "Decay Time"], 1500 + (v.reverb_size || 0.7) * 5500, "disp"],
                [["Shimmer"], (v.shimmer || 0) * 85, "disp"],
                [["Dry/Wet"], Math.min(70, (v.reverb_mix || 0) * 65 + (v.washout || 0) * 35), "disp"]
            ]
        },
        {
            devices: ["Compressor"], name: "Bus Glue Compressor", on: pmpOn,
            set: [
                [["Ratio"], 4, "disp"], [["Dry/Wet"], (v.pump_depth || 0) * 65, "disp"]
            ]
        },
        {
            devices: ["Auto Pan"], name: "1/4 Sidechain Pump", on: pmpOn,
            set: [
                [["Phase"], 0, "disp"], [["Offset"], 180, "disp"], [["Amount"], (v.pump_depth || 0) * 82, "disp"]
            ]
        }
    ];
}

function unfold() {
    if (dead) return;
    if (!st.ready) {
        try { var me = new LiveAPI("this_device"); if (me.id && me.id != "0") st.ready = true; } catch (e) { }
    }
    if (!st.ready) { say("Live API not ready yet"); return; }
    if (st.building) { say("Unfolding FX chain…"); return; }

    var t = track(), idx = myIndex(t), old = existingRack(t, idx);
    if (old && now() - st.confirmAt > 5000) {
        st.confirmAt = now();
        say("Rack already here: click Unfold again within 5s");
        return;
    }
    st.confirmAt = 0;

    var song = new LiveAPI("live_set");
    var wasPlaying = parseInt(song.get("is_playing")) == 1;
    if (wasPlaying) { try { song.call("stop_playing"); } catch (e) { } }
    st.building = true;
    say("Unfolding editable FX rack…");

    var stages = buildStagesSpec();

    function setupRack() {
        var tr = track(), myIdx = myIndex(tr), prev = existingRack(tr, myIdx);
        if (prev) {
            try { tr.call("delete_device", myIdx - 1); } catch (e) { }
            myIdx = myIndex(tr);
        }
        var rack = insertDev(tr, "Audio Effect Rack", myIdx), chain = null;
        if (rack) {
            try { rack.set("name", RACK_NAME); } catch (e) { }
            clearRack(rack);
            if (!rack.getcount("chains")) {
                try { rack.call("insert_chain", 0); } catch (e1) { }
                if (!rack.getcount("chains")) { try { rack.call("insert_chain"); } catch (e2) { } }
            }
            if (rack.getcount("chains")) {
                chain = new LiveAPI(rack.unquotedpath + " chains 0");
                try { chain.set("name", "Entrancer FX"); } catch (e3) { }
            }
        }
        if (!chain) {
            st.building = false;
            st.buildTask = null;
            if (wasPlaying) { try { song.call("continue_playing"); } catch (e4) { } }
            say("Use HypnoMix Performance Rack.adg in Browser");
            return;
        }
        var chainPath = chain.unquotedpath;
        var sIdx = 0, added = 0;

        function nextStage() {
            if (sIdx >= stages.length) {
                st.building = false;
                st.buildTask = null;
                outlet(1, 0.0);               // set Entrancer internal Mix to 0% so chain & Entrancer never double-process
                if (wasPlaying) { try { song.call("continue_playing"); } catch (e5) { } }
                say("Unfolded " + added + " editable FX (Mix -> 0%)");
                return;
            }
            var spec = stages[sIdx++];
            var chNow = new LiveAPI(chainPath);
            var dev = null;
            for (var c = 0; c < spec.devices.length && !dev; c++) {
                dev = insertDev(chNow, spec.devices[c], added);
            }
            if (dev) {
                added++;
                try { dev.set("name", spec.name); } catch (e6) { }
                for (var k = 0; k < spec.set.length; k++) {
                    applyParam(dev, spec.set[k][0], spec.set[k][1], spec.set[k][2]);
                }
                var onP = findParam(dev, ["Device On"]);
                if (onP) { try { onP.set("value", spec.on ? 1 : 0); } catch (e7) { } }
            }
            scheduleStep(nextStage, 60);
        }

        scheduleStep(nextStage, 60);
    }

    if (wasPlaying) scheduleStep(setupRack, 60);
    else setupRack();
}
"""

SEL = "live.thisdevice"

MASTER_PRESETS = [
    ("Manual", None),
    ("Clean Flat (Reset)", {
        "filter_pos": 0.0, "filter_wet": 70.0, "filter_res": 25.0, "filter_drift": 0.0, "filter_mode": 0,
        "reverb_mix": 0.0, "reverb_size": 70.0, "reverb_mode": 0, "shimmer": 0.0,
        "delay_mix": 0.0, "delay_fb": 45.0, "delay_mode": 0, "delay_div": 1,
        "washout": 0.0, "phaser_mix": 0.0, "phaser_stages": 1, "width_mod": 15.0,
        "pump_depth": 0.0, "pump_rate": 0, "saturation": 0.0, "sat_mode": 0,
        "distortion": 0.0, "dist_mode": 0, "warmth": 0.0,
        "iso_low": 0.0, "iso_mid": 0.0, "iso_high": 0.0,
        "kill_low": 0, "kill_mid": 0, "kill_high": 0, "wet": 100.0,
    }),
    ("Trance Drift", {
        "filter_pos": 0.0, "filter_wet": 70.0, "filter_res": 32.0, "filter_drift": 38.0, "filter_mode": 1,
        "reverb_mix": 26.0, "reverb_size": 78.0, "reverb_mode": 0, "shimmer": 18.0,
        "delay_mix": 22.0, "delay_fb": 52.0, "delay_mode": 0, "delay_div": 1,
        "washout": 0.0, "phaser_mix": 18.0, "phaser_stages": 1, "width_mod": 38.0,
        "pump_depth": 32.0, "pump_rate": 0, "saturation": 18.0, "sat_mode": 0,
        "distortion": 0.0, "dist_mode": 0, "warmth": 12.0,
        "iso_low": 0.0, "iso_mid": 0.0, "iso_high": 0.0,
        "kill_low": 0, "kill_mid": 0, "kill_high": 0, "wet": 100.0,
    }),
    ("Euphoric Shimmer", {
        "filter_pos": 0.08, "filter_wet": 70.0, "filter_res": 28.0, "filter_drift": 25.0, "filter_mode": 2,
        "reverb_mix": 42.0, "reverb_size": 88.0, "reverb_mode": 2, "shimmer": 68.0,
        "delay_mix": 26.0, "delay_fb": 56.0, "delay_mode": 3, "delay_div": 1,
        "washout": 0.0, "phaser_mix": 16.0, "phaser_stages": 1, "width_mod": 48.0,
        "pump_depth": 24.0, "pump_rate": 0, "saturation": 15.0, "sat_mode": 2,
        "distortion": 0.0, "dist_mode": 0, "warmth": 10.0,
        "iso_low": 0.0, "iso_mid": 0.0, "iso_high": 1.5,
        "kill_low": 0, "kill_mid": 0, "kill_high": 0, "wet": 100.0,
    }),
    ("Deep House Warm", {
        "filter_pos": -0.18, "filter_wet": 70.0, "filter_res": 30.0, "filter_drift": 18.0, "filter_mode": 1,
        "reverb_mix": 18.0, "reverb_size": 62.0, "reverb_mode": 1, "shimmer": 0.0,
        "delay_mix": 18.0, "delay_fb": 48.0, "delay_mode": 1, "delay_div": 1,
        "washout": 0.0, "phaser_mix": 12.0, "phaser_stages": 0, "width_mod": 26.0,
        "pump_depth": 36.0, "pump_rate": 0, "saturation": 34.0, "sat_mode": 1,
        "distortion": 6.0, "dist_mode": 0, "warmth": 24.0,
        "iso_low": 1.5, "iso_mid": 0.0, "iso_high": -1.0,
        "kill_low": 0, "kill_mid": 0, "kill_high": 0, "wet": 100.0,
    }),
    ("Berlin Warehouse", {
        "filter_pos": -0.08, "filter_wet": 75.0, "filter_res": 42.0, "filter_drift": 15.0, "filter_mode": 3,
        "reverb_mix": 24.0, "reverb_size": 74.0, "reverb_mode": 0, "shimmer": 0.0,
        "delay_mix": 24.0, "delay_fb": 60.0, "delay_mode": 2, "delay_div": 0,
        "washout": 0.0, "phaser_mix": 8.0, "phaser_stages": 1, "width_mod": 22.0,
        "pump_depth": 48.0, "pump_rate": 0, "saturation": 38.0, "sat_mode": 0,
        "distortion": 34.0, "dist_mode": 1, "warmth": 18.0,
        "iso_low": 2.0, "iso_mid": -1.0, "iso_high": 0.5,
        "kill_low": 0, "kill_mid": 0, "kill_high": 0, "wet": 100.0,
    }),
    ("Dub Echo Wash", {
        "filter_pos": 0.14, "filter_wet": 70.0, "filter_res": 36.0, "filter_drift": 22.0, "filter_mode": 1,
        "reverb_mix": 34.0, "reverb_size": 82.0, "reverb_mode": 0, "shimmer": 12.0,
        "delay_mix": 44.0, "delay_fb": 74.0, "delay_mode": 2, "delay_div": 1,
        "washout": 18.0, "phaser_mix": 24.0, "phaser_stages": 2, "width_mod": 34.0,
        "pump_depth": 16.0, "pump_rate": 2, "saturation": 26.0, "sat_mode": 0,
        "distortion": 8.0, "dist_mode": 2, "warmth": 16.0,
        "iso_low": 1.0, "iso_mid": -1.5, "iso_high": 0.0,
        "kill_low": 0, "kill_mid": 0, "kill_high": 0, "wet": 100.0,
    }),
    ("Velvet Shoegaze", {
        "filter_pos": -0.12, "filter_wet": 70.0, "filter_res": 24.0, "filter_drift": 30.0, "filter_mode": 2,
        "reverb_mix": 52.0, "reverb_size": 90.0, "reverb_mode": 2, "shimmer": 56.0,
        "delay_mix": 32.0, "delay_fb": 62.0, "delay_mode": 1, "delay_div": 2,
        "washout": 12.0, "phaser_mix": 32.0, "phaser_stages": 2, "width_mod": 52.0,
        "pump_depth": 0.0, "pump_rate": 0, "saturation": 32.0, "sat_mode": 1,
        "distortion": 28.0, "dist_mode": 3, "warmth": 22.0,
        "iso_low": 0.0, "iso_mid": 0.5, "iso_high": -1.0,
        "kill_low": 0, "kill_mid": 0, "kill_high": 0, "wet": 100.0,
    }),
]


def gen_code():
    return GEN


def chain_script():
    return CHAIN_JS


def _p(name, short, typ, lo, hi, init, enum=None, unit=None):
    v = {"parameter_longname": name, "parameter_shortname": short, "parameter_type": typ, "parameter_mmin": lo,
         "parameter_mmax": hi, "parameter_initial_enable": 1, "parameter_initial": [init]}
    if enum:
        v["parameter_enum"] = enum
    if unit is not None:
        v["parameter_unitstyle"] = unit
    return {"valueof": v}


def controls():
    """(param name, live.* box fields, value map) for every control, in non-overlapping presentation order."""
    c = []

    def add(param, cls, label, rect, sat, mapping=None, **kw):
        c.append(dict(param=param, cls=cls, label=label, rect=rect, sat=sat, mapping=mapping, kw=kw))

    def cx(col):
        return 10.0 + col * 69.0

    yd1, ym1 = 21.0, 69.0
    yd2, ym2 = 88.0, 136.0
    dw, dh = 54.0, 46.0
    mw, mh = 64.0, 15.0

    # Header bar controls (y = 3..18, strictly disjoint alongside Reset & Unfold Chain buttons)
    add("master_preset", "live.menu", "Master Preset", [176.0, 3.0, 138.0, 15.0],
        _p("Master Preset", "Preset", 2, 0, len(MASTER_PRESETS) - 1, 0, [n for n, _ in MASTER_PRESETS]),
        "master_preset")
    add("keep_lows", "live.text", "Keep Lows", [320.0, 3.0, 62.0, 15.0],
        _p("Keep Lows", "Lows", 2, 0, 1, 1, ["off", "on"]), None, mode=1, text="Lows", texton="Keep Lows")
    add("drop", "live.text", "Drop", [388.0, 3.0, 44.0, 15.0],
        _p("Drop", "Drop", 2, 0, 1, 0, ["off", "on"]), "drop", mode=0, text="Drop", texton="Drop")

    # Row 1 Dials + Per-Knob Mode/Preset Menus directly underneath (Cols 0..10)
    add("filter_pos", "live.dial", "DJ Filter", [cx(0), yd1, dw, dh], _p("DJ Filter", "Filter", 0, -1.0, 1.0, 0.0, unit=1), None)
    add("filter_mode", "live.menu", "Filter Mode", [cx(0), ym1, mw, mh],
        _p("Filter Mode", "Flt Mode", 2, 0, 3, 0, ["Clean 24dB", "Warm 24dB", "Silk 12dB", "Acid 24dB"]), "0 1 2 3")

    add("filter_wet", "live.dial", "Filter Wet", [cx(1), yd1, dw, dh], _p("Filter Wet", "Flt Wet", 0, 0.0, 100.0, 70.0, unit=5), "pct")
    add("drift_bars", "live.menu", "Drift Bars", [cx(1), ym1, mw, mh],
        _p("Drift Bars", "Bars", 2, 0, 3, 2, ["4 Bars", "8 Bars", "16 Bars", "32 Bars"]), "4 8 16 32")

    add("filter_res", "live.dial", "Resonance", [cx(2), yd1, dw, dh], _p("Resonance", "Reso", 0, 0.0, 85.0, 25.0, unit=5), "pct")
    add("drift_shape", "live.menu", "Drift Shape", [cx(2), ym1, mw, mh],
        _p("Drift Shape", "LFO Shp", 2, 0, 2, 0, ["Sine", "Triangle", "Breathe"]), "0 1 2")

    add("filter_drift", "live.dial", "LFO Drift", [cx(3), yd1, dw, dh], _p("LFO Drift", "Drift", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("reverb_tone", "live.menu", "Reverb Tone", [cx(3), ym1, mw, mh],
        _p("Reverb Tone", "Rev Tone", 2, 0, 3, 1, ["Warm", "Lush", "Bright", "Dark"]), "0 1 2 3")

    add("reverb_mix", "live.dial", "Reverb", [cx(4), yd1, dw, dh], _p("Reverb", "Reverb", 0, 0.0, 100.0, 20.0, unit=5), "pct")
    add("reverb_mode", "live.menu", "Reverb Mode", [cx(4), ym1, mw, mh],
        _p("Reverb Mode", "Rev Mode", 2, 0, 2, 0, ["Hall", "Plate", "Shimmer"]), "0 1 2")

    add("reverb_size", "live.dial", "Rev Size", [cx(5), yd1, dw, dh], _p("Reverb Size", "Rev Size", 0, 10.0, 100.0, 70.0, unit=5), "pct")
    add("shimmer_mode", "live.menu", "Shimmer Mode", [cx(5), ym1, mw, mh],
        _p("Shimmer Mode", "Shm Mode", 2, 0, 2, 0, ["Octave +12", "Angel Halo", "Velvet +12"]), "0 1 2")

    add("shimmer", "live.dial", "Shimmer", [cx(6), yd1, dw, dh], _p("Shimmer", "Shimmer", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("delay_mode", "live.menu", "Delay Mode", [cx(6), ym1, mw, mh],
        _p("Delay Mode", "Dly Mode", 2, 0, 3, 0, ["Ping-Pong", "Tape", "Dub", "Shimmer"]), "0 1 2 3")

    add("delay_mix", "live.dial", "Delay", [cx(7), yd1, dw, dh], _p("Delay", "Delay", 0, 0.0, 100.0, 15.0, unit=5), "pct")
    add("delay_div", "live.menu", "Delay Div", [cx(7), ym1, mw, mh],
        _p("Delay Div", "Dly Div", 2, 0, 4, 1, ["1/8", "3/16", "1/4", "1/8T", "1/2"]), "2 3 4 1.333333 8")

    add("delay_fb", "live.dial", "Delay FB", [cx(8), yd1, dw, dh], _p("Delay FB", "Dly FB", 0, 0.0, 90.0, 45.0, unit=5), "pct")
    add("washout_mode", "live.menu", "Washout Mode", [cx(8), ym1, mw, mh],
        _p("Washout Mode", "Wsh Mode", 2, 0, 2, 0, ["Club Lift", "Space Swell", "Dub Fade"]), "0 1 2")

    add("washout", "live.dial", "Washout", [cx(9), yd1, dw, dh], _p("Washout", "Washout", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("out_mode", "live.menu", "Ceiling Mode", [cx(9), ym1, mw, mh],
        _p("Ceiling Mode", "Ceiling", 2, 0, 2, 0, ["Soft Ceil", "Warm Clip", "Clean"]), "0 1 2")

    add("wet", "live.dial", "Dry/Wet", [cx(10), yd1, dw, dh], _p("Mix", "Mix", 0, 0.0, 100.0, 100.0, unit=5), "pct")
    add("iso_mode", "live.menu", "Iso Xover", [cx(10), ym1, mw, mh],
        _p("Iso Xover", "Iso Freq", 2, 0, 2, 0, ["250/2.5k DJ", "180/3.2k Club", "300/2.0k Warm"]), "0 1 2")

    # Row 2 Dials + Per-Knob Mode/Preset Menus & Isolator Kills directly underneath (Cols 0..8)
    add("phaser_mix", "live.dial", "Phaser", [cx(0), yd2, dw, dh], _p("Phaser", "Phaser", 0, 0.0, 100.0, 10.0, unit=5), "pct")
    add("phaser_stages", "live.menu", "Phaser Stages", [cx(0), ym2, mw, mh],
        _p("Phaser Stages", "Stages", 2, 0, 2, 1, ["2 Stages", "4 Stages", "8 Stages"]), "2 4 8")

    add("width_mod", "live.dial", "Width", [cx(1), yd2, dw, dh], _p("Width", "Width", 0, 0.0, 100.0, 15.0, unit=5), "pct")
    add("width_mode", "live.menu", "Width Mode", [cx(1), ym2, mw, mh],
        _p("Width Mode", "Wid Mode", 2, 0, 2, 0, ["M/S Breathe", "Steady Wide", "Velvet Wide"]), "0 1 2")

    add("pump_depth", "live.dial", "Pump", [cx(2), yd2, dw, dh], _p("Pump", "Pump", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("pump_rate", "live.menu", "Pump Rate", [cx(2), ym2, mw, mh],
        _p("Pump Rate", "Pmp Rate", 2, 0, 2, 0, ["1/4", "1/8", "1/2"]), "0 1 2")

    add("saturation", "live.dial", "Saturation", [cx(3), yd2, dw, dh], _p("Saturation", "Sat", 0, 0.0, 100.0, 15.0, unit=5), "pct")
    add("sat_mode", "live.menu", "Sat Mode", [cx(3), ym2, mw, mh],
        _p("Saturation Mode", "Sat Mode", 2, 0, 2, 0, ["Tape", "Triode Tube", "Console Warmth"]), "0 1 2")

    add("distortion", "live.dial", "Distortion", [cx(4), yd2, dw, dh], _p("Distortion", "Dist", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("dist_mode", "live.menu", "Dist Mode", [cx(4), ym2, mw, mh],
        _p("Distortion Mode", "Dst Mode", 2, 0, 3, 0, ["Tube Drive", "Overdrive", "Tape Crunch", "Velvet Fuzz"]), "0 1 2 3")

    add("warmth", "live.dial", "Warmth", [cx(5), yd2, dw, dh], _p("Warmth", "Warmth", 0, 0.0, 100.0, 0.0, unit=5), "pct")
    add("warmth_mode", "live.menu", "Warmth Mode", [cx(5), ym2, mw, mh],
        _p("Warmth Mode", "Wrm Mode", 2, 0, 2, 0, ["Analog Bus", "Transformer", "Velvet"]), "0 1 2")

    add("iso_low", "live.dial", "Iso Low", [cx(6), yd2, dw, dh], _p("Iso Low", "Iso Low", 0, -24.0, 12.0, 0.0, unit=4), None)
    add("kill_low", "live.text", "Kill Low", [cx(6), ym2, mw, mh],
        _p("Kill Low", "Kill Lo", 2, 0, 1, 0, ["off", "on"]), None, mode=1, text="Kill Lo", texton="KILL LO")

    add("iso_mid", "live.dial", "Iso Mid", [cx(7), yd2, dw, dh], _p("Iso Mid", "Iso Mid", 0, -24.0, 12.0, 0.0, unit=4), None)
    add("kill_mid", "live.text", "Kill Mid", [cx(7), ym2, mw, mh],
        _p("Kill Mid", "Kill Mid", 2, 0, 1, 0, ["off", "on"]), None, mode=1, text="Kill Mid", texton="KILL MID")

    add("iso_high", "live.dial", "Iso High", [cx(8), yd2, dw, dh], _p("Iso High", "Iso High", 0, -24.0, 12.0, 0.0, unit=4), None)
    add("kill_high", "live.text", "Kill High", [cx(8), ym2, mw, mh],
        _p("Kill High", "Kill Hi", 2, 0, 1, 0, ["off", "on"]), None, mode=1, text="Kill Hi", texton="KILL HI")

    return c


def build_patch(patch):
    """Build 100% native Max/MSP stereo DSP graph (ZERO gen~) + editable FX chain builder button."""
    p = patch["patcher"]
    keep = [b for b in p["boxes"] if b["box"].get("text") in ("plugin~", "plugout~") or b["box"].get("text") == "Device vertical limit"]
    ids = {b["box"]["text"]: b["box"]["id"] for b in keep if b["box"].get("text") in ("plugin~", "plugout~")}
    boxes = list(keep)
    lines = []

    def obj(bid, text, nin, outs, x=20.0, y=20.0, w=None, **kw):
        bw = float(w) if w is not None else float(max(44, 8 * len(text) + 14))
        b = {
            "id": bid,
            "maxclass": "newobj",
            "numinlets": nin,
            "numoutlets": len(outs),
            "outlettype": list(outs),
            "patching_rect": [float(x), float(y), bw, 22.0],
            "text": text,
        }
        b.update(kw)
        boxes.append({"box": b})
        return bid

    def sig_obj(bid, text, nin, nout=1, x=20.0, y=20.0, **kw):
        return obj(bid, text, nin, ["signal"] * nout, x=x, y=y, **kw)

    def msg(bid, text, x=20.0, y=20.0, w=48.0, **kw):
        b = {
            "id": bid,
            "maxclass": "message",
            "numinlets": 2,
            "numoutlets": 1,
            "outlettype": [""],
            "patching_rect": [float(x), float(y), float(w), 22.0],
            "text": text,
        }
        b.update(kw)
        boxes.append({"box": b})
        return bid

    def line(a, ao, b, bi=0):
        lines.append({"patchline": {"source": [a, ao], "destination": [b, bi]}})

    def smooth(prefix, init_val, ramp_ms=15, x=40.0, y=200.0):
        """Control-to-signal smoother with explicit initial float argument (NEVER bare line~)."""
        init_txt = f"{float(init_val):g}"
        if "." not in init_txt:
            init_txt += "."
        pk = obj(f"{prefix}-pk", f"pack f {int(ramp_ms)}", 2, [""], x=x, y=y)
        ln = obj(f"{prefix}-ln", f"line~ {init_txt}", 2, ["signal", "bang"], x=x, y=y + 26.0)
        line(pk, 0, ln, 0)
        return pk, ln

    def enum_map(prefix, src_id, src_out, values, x=40.0, y=200.0):
        """Map integer menu index 0..N-1 to float/list messages via sel."""
        sel = obj(f"{prefix}-sel", "sel " + " ".join(str(i) for i in range(len(values))), 1,
                  ["bang"] * len(values) + [""], x=x, y=y)
        line(src_id, src_out, sel, 0)
        m_ids = []
        for idx, val in enumerate(values):
            mid = msg(f"{prefix}-v{idx}", str(val), x=x + idx * 42.0, y=y + 26.0, w=40.0)
            line(sel, idx, mid, 0)
            m_ids.append(mid)
        return m_ids

    plugin, plugout = ids["plugin~"], ids["plugout~"]

    # Tape and Console Warmth saturation, and Warmth with either, run at twice the sample rate so heavy drive folds
    # far less false tone back into the audible band. The half-band filter is two first-order allpasses
    # (y = x1 + a * (x - y1)), so every object still runs at the normal rate: no poly~, no gen~, no added latency.
    # Up and down together are one plain allpass, which the dry signals pass too so the dry/wet mixes don't comb.
    # Triode Tube keeps the original path.
    hb_a, hb_b = 0.157605609, 0.614840477

    def allpass(bid, coef, src, x=20.0, y=20.0):
        sig_obj(bid, f"biquad~ {coef} 1. 0. {coef} 0.", 6, 1, x=x, y=y)
        line(src[0], src[1], bid, 0)
        return (bid, 0)

    def as_resampled(bid, src, x=20.0, y=20.0):
        return allpass(f"{bid}-b", hb_b, allpass(f"{bid}-a", hb_a, src, x=x, y=y), x=x, y=y + 26.0)

    def twice(bid, src, curve, x=20.0, y=20.0):
        """`curve(tag, src)` applied at twice the rate: up through both branches, shaped, and back down."""
        ua = allpass(f"{bid}-ua", hb_a, src, x=x, y=y)
        ub = allpass(f"{bid}-ub", hb_b, src, x=x + 60.0, y=y)
        da = allpass(f"{bid}-da", hb_a, curve(f"{bid}-1", ub), x=x, y=y + 104.0)
        db = allpass(f"{bid}-db", hb_b, curve(f"{bid}-0", ua), x=x + 60.0, y=y + 104.0)
        sig_obj(f"{bid}-sum", "+~", 2, 1, x=x, y=y + 130.0)
        sig_obj(f"{bid}-half", "*~ 0.5", 2, 1, x=x, y=y + 156.0)
        line(da[0], 0, f"{bid}-sum", 0)
        line(db[0], 0, f"{bid}-sum", 1)
        line(f"{bid}-sum", 0, f"{bid}-half", 0)
        return (f"{bid}-half", 0)

    def pick(bid, off, on, flag, x=20.0, y=20.0):
        """`off` while the flag signal is 0 (sample for sample), `on` while it is 1, and a crossfade between."""
        sig_obj(f"{bid}-d", "-~", 2, 1, x=x, y=y)
        sig_obj(f"{bid}-m", "*~", 2, 1, x=x, y=y + 26.0)
        sig_obj(f"{bid}-s", "+~", 2, 1, x=x, y=y + 52.0)
        line(on[0], on[1], f"{bid}-d", 0)
        line(off[0], off[1], f"{bid}-d", 1)
        line(f"{bid}-d", 0, f"{bid}-m", 0)
        line(flag, 0, f"{bid}-m", 1)
        line(off[0], off[1], f"{bid}-s", 0)
        line(f"{bid}-m", 0, f"{bid}-s", 1)
        return (f"{bid}-s", 0)

    def twice_flag(bid, amount, init, x=20.0, y=20.0):
        """1 while the stage has some `amount` and the saturation mode isn't Triode Tube."""
        obj(f"{bid}-pak", "pak 0 0.", 2, [""], x=x, y=y)
        obj(f"{bid}-ex", "expr ($i1 != 1) && ($f2 > 0.)", 2, [""], x=x, y=y + 26.0)
        pk, ln = smooth(bid, init, ramp_ms=5, x=x, y=y + 52.0)
        line(ctrl_out["sat_mode"], 0, f"{bid}-pak", 0)
        line(ctrl_out[amount], 0, f"{bid}-pak", 1)
        line(f"{bid}-pak", 0, f"{bid}-ex", 0)
        line(f"{bid}-ex", 0, pk, 0)
        return ln

    # ------------------------------------------------------------------ Transport, Sync & Chain Unfold Helper
    obj("e-lb", "loadbang", 1, ["bang"], x=280.0, y=16.0)
    obj("e-dev", SEL, 1, ["bang", "int", "int"], x=360.0, y=16.0)
    obj("e-dev-defer", "deferlow", 1, [""], x=360.0, y=42.0)
    obj("e-metro", "qmetro 20 @active 1", 2, ["bang"], x=280.0, y=42.0)
    obj("e-sync", "plugsync~", 1, ["int", "int", "int", "float", "list", "float", "float", "int", "int"], x=280.0, y=70.0)
    obj("e-chain-js", f"js {CHAIN_JS_FILE}", 1, ["", ""], x=360.0, y=98.0)

    line("e-dev", 0, "e-dev-defer", 0)
    line("e-dev-defer", 0, "e-chain-js", 0)
    line("e-dev", 0, "e-metro", 0)
    line("e-lb", 0, "e-metro", 0)
    line("e-metro", 0, "e-sync", 0)

    # Header bar labels & buttons (presentation y = 3..18, strictly non-overlapping inside W=772)
    boxes.append({"box": {"id": "e-title", "maxclass": "live.comment", "text": DEVICE_NAME, "numinlets": 1, "numoutlets": 0,
                          "fontsize": 10.0, "patching_rect": [450.0, 16.0, 122.0, 15.0], "presentation": 1,
                          "presentation_rect": [10.0, 3.0, 122.0, 15.0]}})
    boxes.append({"box": {"id": "e-preset-lab", "maxclass": "live.comment", "text": "Preset", "numinlets": 1, "numoutlets": 0,
                          "fontsize": 9.0, "patching_rect": [450.0, 36.0, 38.0, 15.0], "presentation": 1,
                          "presentation_rect": [136.0, 3.0, 38.0, 15.0]}})
    msg("e-reset", "Reset", x=450.0, y=56.0, w=44.0,
        presentation=1, presentation_rect=[438.0, 3.0, 44.0, 15.0],
        fontsize=9.0, bgcolor=[0.28, 0.27, 0.25, 1.0], textcolor=[0.95, 0.93, 0.89, 1.0], textjustification=1)
    msg("e-unfold", "Unfold Chain", x=505.0, y=56.0, w=82.0,
        presentation=1, presentation_rect=[488.0, 3.0, 82.0, 15.0],
        fontsize=9.0, bgcolor=[0.20, 0.33, 0.40, 1.0], textcolor=[0.95, 0.93, 0.89, 1.0], textjustification=1)
    boxes.append({"box": {"id": "e-chain-status", "maxclass": "comment",
                          "text": "Native MSP · Click Unfold to edit", "numinlets": 1, "numoutlets": 0,
                          "fontsize": 9.0, "textcolor": [0.72, 0.76, 0.78, 1.0],
                          "patching_rect": [600.0, 56.0, 186.0, 18.0], "presentation": 1,
                          "presentation_rect": [576.0, 3.0, 186.0, 15.0]}})
    boxes.append({"box": {"id": "e-iso-badge", "maxclass": "live.comment",
                          "text": "Native MSP Bus FX\n3-Band Isolator & Kills\nEditable Rack Unfold", "numinlets": 1, "numoutlets": 0,
                          "fontsize": 9.0, "patching_rect": [450.0, 82.0, 130.0, 56.0], "presentation": 1,
                          "presentation_rect": [632.0, 92.0, 130.0, 56.0]}})

    obj("e-reset-defer", "deferlow", 1, [""], x=450.0, y=82.0)
    msg("e-reset-idx", "1", x=450.0, y=108.0, w=30.0)
    line("e-reset", 0, "e-reset-defer", 0)
    line("e-reset-defer", 0, "e-reset-idx", 0)

    obj("e-unfold-defer", "deferlow", 1, [""], x=505.0, y=82.0)
    obj("e-unfold-cmd", "t unfold", 1, [""], x=505.0, y=108.0)
    line("e-unfold", 0, "e-unfold-defer", 0)
    line("e-unfold-defer", 0, "e-unfold-cmd", 0)
    line("e-unfold-cmd", 0, "e-chain-js", 0)
    line("e-chain-js", 0, "e-chain-status", 0)

    # ------------------------------------------------------------------ UI Controls + Value Maps
    ctrl_out = {}
    for n, c in enumerate(controls()):
        bid = f"c-{c['param']}"
        x = 560.0 + (n % 8) * 165.0
        yy = 20.0 + (n // 8) * 145.0
        b = {"id": bid, "maxclass": c["cls"], "numinlets": 1, "numoutlets": 2, "outlettype": ["", ""], "parameter_enable": 1,
             "patching_rect": [x, yy, float(c["rect"][2]), float(c["rect"][3])], "presentation": 1,
             "presentation_rect": [float(v) for v in c["rect"]],
             "saved_attribute_attributes": c["sat"], "varname": c["sat"]["valueof"]["parameter_longname"]}
        if c["cls"] == "live.dial":
            b.update(numoutlets=2, outlettype=["", "float"])
        if c["cls"] in ("live.menu", "live.tab"):
            b.update(numoutlets=3, outlettype=["", "", "float"])
        b.update(c["kw"])
        boxes.append({"box": b})

        m = c["mapping"]
        if m not in ("drop", "master_preset"):
            src = bid
            val_sources = []
            if m == "pct":
                obj(bid + "-m", "/ 100.", 2, ["float"], x=x, y=yy + 60.0)
                line(src, 0, bid + "-m", 0)
                src = bid + "-m"
                val_sources = [src]
            elif m:
                vals = m.split()
                obj(bid + "-m", f"sel {' '.join(str(i) for i in range(len(vals)))}", 1,
                    ["bang"] * len(vals) + [""], x=x, y=yy + 30.0)
                line(src, 0, bid + "-m", 0)
                for i, val in enumerate(vals):
                    vm = msg(f"{bid}-v{i}", val, x=x + 32.0 * i, y=yy + 60.0, w=30.0)
                    line(bid + "-m", i, vm, 0)
                    val_sources.append(vm)
                src = None
            else:
                val_sources = [src]

            # Unified scalar float/int node for MSP control routing + prepend <param> into chain builder JS
            hub = obj(bid + "-val", "t f", 1, ["float"], x=x + 80.0, y=yy + 60.0)
            obj(bid + "-p", f"prepend {c['param']}", 1, [""], x=x, y=yy + 90.0)
            for vs in val_sources:
                line(vs, 0, hub, 0)
                line(vs, 0, bid + "-p", 0)
            line(bid + "-p", 0, "e-chain-js", 0)
            ctrl_out[c["param"]] = hub

    # Reset button recalls Clean Flat (Reset) (index 1 on c-master_preset), and chain unfold outlet 1 zeroes c-wet
    line("e-reset-idx", 0, "c-master_preset", 0)
    line("e-chain-js", 1, "c-wet", 0)

    # Master Preset selector wiring: drives all UI controls cleanly when preset 1..N is selected
    preset_indices = [i for i, (_, vals) in enumerate(MASTER_PRESETS) if vals is not None]
    px0, py0 = 560.0, 1100.0
    obj("mp-sel", f"sel {' '.join(str(i) for i in preset_indices)}", 1,
        ["bang"] * len(preset_indices) + [""], x=px0, y=py0)
    line("c-master_preset", 0, "mp-sel", 0)
    for out_idx, p_idx in enumerate(preset_indices):
        _, pvals = MASTER_PRESETS[p_idx]
        py_row = py0 + 36.0 + out_idx * 32.0
        for k_idx, (target_param, target_val) in enumerate(pvals.items()):
            mid = f"mp-{p_idx}-{target_param}"
            txt = f"{target_val:g}" if isinstance(target_val, float) else str(target_val)
            if isinstance(target_val, float) and "." not in txt:
                txt += "."
            msg(mid, txt, x=px0 + k_idx * 48.0, y=py_row, w=42.0)
            line("mp-sel", out_idx, mid, 0)
            line(mid, 0, f"c-{target_param}", 0)

    # Quantized Drop button wiring: resets c-washout to 0 immediately when stopped, or on next bar downbeat when playing
    dx, dy = 200.0, 380.0
    obj("d-trig", "route bang", 1, ["", ""], x=dx, y=dy)
    obj("d-trig-one", "sel 1", 2, ["bang", ""], x=dx + 38.0, y=dy + 28.0)
    obj("d-go", "t b", 1, ["bang"], x=dx, y=dy + 56.0)
    obj("d-play-idx", "+ 1", 2, ["int"], x=dx + 80.0, y=dy)
    obj("d-play-gate", "gate 2 1", 2, ["", ""], x=dx, y=dy + 86.0)
    msg("d-arm-msg", "1", x=dx + 70.0, y=dy + 116.0, w=28.0)
    obj("d-arm-gate", "gate 1 0", 2, [""], x=dx + 70.0, y=dy + 150.0)
    obj("d-beat-chg", "change -1", 1, ["", "int", "int"], x=dx + 160.0, y=dy + 30.0)
    obj("d-beat-one", "sel 1", 2, ["bang", ""], x=dx + 160.0, y=dy + 60.0)
    obj("d-bar-chg", "change -1", 1, ["", "int", "int"], x=dx + 235.0, y=dy + 30.0)
    obj("d-bar-bang", "t b", 1, ["bang"], x=dx + 235.0, y=dy + 60.0)
    obj("d-play-chg", "change 0", 1, ["", "int", "int"], x=dx + 310.0, y=dy + 30.0)
    msg("d-disarm-msg", "0", x=dx + 310.0, y=dy + 60.0, w=28.0)
    obj("d-fire", "t b 0", 1, ["bang", "int"], x=dx, y=dy + 185.0)
    msg("d-zero", "0.", x=dx, y=dy + 220.0, w=32.0)
    obj("d-reset-delay", "delay 20", 2, ["bang"], x=dx + 45.0, y=dy + 220.0)
    obj("d-reset-defer", "deferlow", 1, [""], x=dx + 110.0, y=dy + 220.0)
    msg("d-reset-btn", "set 0", x=dx + 175.0, y=dy + 220.0, w=42.0)

    line("c-drop", 0, "d-trig", 0)
    line("d-trig", 0, "d-go", 0)
    line("d-trig", 1, "d-trig-one", 0)
    line("d-trig-one", 0, "d-go", 0)
    line("d-go", 0, "d-play-gate", 1)
    line("e-sync", 0, "d-play-idx", 0)
    line("d-play-idx", 0, "d-play-gate", 0)
    line("d-play-gate", 0, "d-fire", 0)
    line("d-play-gate", 1, "d-arm-msg", 0)
    line("d-arm-msg", 0, "d-arm-gate", 0)
    line("e-sync", 2, "d-beat-chg", 0)
    line("d-beat-chg", 0, "d-beat-one", 0)
    line("d-beat-one", 0, "d-arm-gate", 1)
    line("e-sync", 1, "d-bar-chg", 0)
    line("d-bar-chg", 0, "d-bar-bang", 0)
    line("d-bar-bang", 0, "d-arm-gate", 1)
    line("e-sync", 0, "d-play-chg", 0)
    line("d-play-chg", 2, "d-disarm-msg", 0)
    line("d-disarm-msg", 0, "d-arm-gate", 0)
    line("d-arm-gate", 0, "d-fire", 0)
    line("d-fire", 1, "d-arm-gate", 0)
    line("d-fire", 0, "d-zero", 0)
    line("d-zero", 0, "c-washout", 0)
    line("d-fire", 0, "d-reset-delay", 0)
    line("d-reset-delay", 0, "d-reset-defer", 0)
    line("d-reset-defer", 0, "d-reset-btn", 0)
    line("d-reset-btn", 0, "c-drop", 0)

    # ================================================================== NATIVE MAX/MSP STEREO AUDIO ENGINE
    # Shared tempo BPM state from plugsync~ outlet 5 (initialized to 120.0 BPM on loadbang, clamped 40..300)
    msg("bpm-init", "120.", x=20.0, y=680.0, w=40.0)
    obj("bpm-chg", "change 0.", 1, ["float", "int", "int"], x=70.0, y=680.0)
    obj("bpm-clip", "clip 40. 300.", 3, ["float"], x=70.0, y=708.0)
    line("e-lb", 0, "bpm-init", 0)
    line("bpm-init", 0, "bpm-clip", 0)
    line("e-sync", 5, "bpm-chg", 0)
    line("bpm-chg", 0, "bpm-clip", 0)

    # Keep Lows smoothed control signal (1.0 default)
    kl_pk, kl_ln = smooth("kl", 1.0, ramp_ms=15, x=180.0, y=680.0)
    line(ctrl_out["keep_lows"], 0, kl_pk, 0)

    # Washout smoothed control signal + Washout Mode (0=Club Lift, 1=Space Swell, 2=Dub Fade)
    wash_pk, wash_ln = smooth("wash", 0.0, ramp_ms=20, x=280.0, y=680.0)
    line(ctrl_out["washout"], 0, wash_pk, 0)
    w_lifts = enum_map("wmode-lift", ctrl_out["washout_mode"], 0, [0.58, 0.38, 0.48], x=380.0, y=680.0)
    obj("wash-lift-pak", "pak 0. 0.58", 2, [""], x=380.0, y=740.0)
    obj("wash-lift-mul", "* 1.", 2, ["float"], x=380.0, y=766.0)
    wlift_pk, wlift_ln = smooth("wash-lift", 0.0, ramp_ms=20, x=380.0, y=792.0)
    line(ctrl_out["washout"], 0, "wash-lift-pak", 0)
    for wm in w_lifts:
        line(wm, 0, "wash-lift-pak", 1)
    line("wash-lift-pak", 0, "wash-lift-mul", 0)
    line("wash-lift-mul", 0, wlift_pk, 0)

    # ------------------------------------------------------------------ Stage 1: 3-Band Isolator & Kills (cross~)
    iso_lo_freqs = enum_map("iso-xlo", ctrl_out["iso_mode"], 0, [250.0, 180.0, 300.0], x=20.0, y=860.0)
    iso_hi_freqs = enum_map("iso-xhi", ctrl_out["iso_mode"], 0, [2500.0, 3200.0, 2000.0], x=180.0, y=860.0)

    sig_obj("iso-x1-l", "cross~ 250.", 2, 2, x=20.0, y=930.0)
    sig_obj("iso-x2-l", "cross~ 2500.", 2, 2, x=20.0, y=960.0)
    sig_obj("iso-x1-r", "cross~ 250.", 2, 2, x=140.0, y=930.0)
    sig_obj("iso-x2-r", "cross~ 2500.", 2, 2, x=140.0, y=960.0)

    line(plugin, 0, "iso-x1-l", 0)
    line("iso-x1-l", 1, "iso-x2-l", 0)
    line(plugin, 1, "iso-x1-r", 0)
    line("iso-x1-r", 1, "iso-x2-r", 0)
    for m_lo in iso_lo_freqs:
        line(m_lo, 0, "iso-x1-l", 1)
        line(m_lo, 0, "iso-x1-r", 1)
    for m_hi in iso_hi_freqs:
        line(m_hi, 0, "iso-x2-l", 1)
        line(m_hi, 0, "iso-x2-r", 1)

    iso_band_lines = {}
    for b_idx, (bname, dial_key, kill_key) in enumerate((
        ("lo", "iso_low", "kill_low"),
        ("mid", "iso_mid", "kill_mid"),
        ("hi", "iso_high", "kill_high"),
    )):
        bx = 300.0 + b_idx * 150.0
        # <= -23.8 dB acts as full -inf DJ kill; otherwise dbtoa linear gain * (1 - kill_toggle)
        sp = obj(f"iso-{bname}-sp", "split -23.8 12.", 3, ["float", "float"], x=bx, y=860.0)
        db = obj(f"iso-{bname}-db", "dbtoa", 1, ["float"], x=bx, y=888.0)
        kz = msg(f"iso-{bname}-z", "0.", x=bx + 60.0, y=888.0, w=30.0)
        kinv = obj(f"iso-{bname}-kinv", "!- 1.", 2, ["float"], x=bx + 95.0, y=888.0)
        pak = obj(f"iso-{bname}-pak", "pak 1. 1.", 2, [""], x=bx, y=916.0)
        mul = obj(f"iso-{bname}-mul", "* 1.", 2, ["float"], x=bx, y=942.0)
        b_pk, b_ln = smooth(f"iso-{bname}", 1.0, ramp_ms=10, x=bx, y=968.0)

        line(ctrl_out[dial_key], 0, sp, 0)
        line(sp, 0, db, 0)
        line(sp, 1, kz, 0)
        line(db, 0, pak, 0)
        line(kz, 0, pak, 0)
        line(ctrl_out[kill_key], 0, kinv, 0)
        line(kinv, 0, pak, 1)
        line(pak, 0, mul, 0)
        line(mul, 0, b_pk, 0)
        iso_band_lines[bname] = b_ln

    for ch, x1, x2, cx_pos in (("l", "iso-x1-l", "iso-x2-l", 20.0), ("r", "iso-x1-r", "iso-x2-r", 140.0)):
        glo = sig_obj(f"iso-glo-{ch}", "*~ 1.", 2, 1, x=cx_pos, y=1000.0)
        gmid = sig_obj(f"iso-gmid-{ch}", "*~ 1.", 2, 1, x=cx_pos + 40.0, y=1000.0)
        ghi = sig_obj(f"iso-ghi-{ch}", "*~ 1.", 2, 1, x=cx_pos + 80.0, y=1000.0)
        s1 = sig_obj(f"iso-s1-{ch}", "+~", 2, 1, x=cx_pos, y=1030.0)
        s2 = sig_obj(f"iso-out-{ch}", "+~", 2, 1, x=cx_pos, y=1060.0)

        line(x1, 0, glo, 0)
        line(iso_band_lines["lo"], 0, glo, 1)
        line(x2, 0, gmid, 0)
        line(iso_band_lines["mid"], 0, gmid, 1)
        line(x2, 1, ghi, 0)
        line(iso_band_lines["hi"], 0, ghi, 1)
        line(glo, 0, s1, 0)
        line(gmid, 0, s1, 1)
        line(s1, 0, s2, 0)
        line(ghi, 0, s2, 1)

    # ------------------------------------------------------------------ Stage 2: Keep Lows 120 Hz Sub Split (cross~ 120.)
    for ch, cx_pos in (("l", 20.0), ("r", 140.0)):
        sig_obj(f"kl-sub-{ch}", "cross~ 120.", 2, 2, x=cx_pos, y=1095.0)
        line(f"iso-out-{ch}", 0, f"kl-sub-{ch}", 0)

    # ------------------------------------------------------------------ Stage 3: 4-Pole DJ Filter + Drift + Filter Wet (70% default)
    # Multi-bar LFO Drift rate: Hz = bpm / (240. * bars)
    obj("dr-pak", "pak 120. 16.", 2, [""], x=20.0, y=1140.0)
    obj("dr-expr", "expr $f1 / (240. * $f2)", 2, ["float"], x=20.0, y=1168.0)
    obj("dr-mul2", "* 2.", 2, ["float"], x=140.0, y=1168.0)
    line("bpm-clip", 0, "dr-pak", 0)
    line(ctrl_out["drift_bars"], 0, "dr-pak", 1)
    line("dr-pak", 0, "dr-expr", 0)
    line("dr-expr", 0, "dr-mul2", 0)

    sig_obj("dr-sin1", "cycle~ 0.03125", 2, 1, x=20.0, y=1198.0)
    sig_obj("dr-sin2", "cycle~ 0.0625", 2, 1, x=110.0, y=1198.0)
    sig_obj("dr-phs", "phasor~ 0.03125", 2, 1, x=200.0, y=1198.0)
    line("dr-expr", 0, "dr-sin1", 0)
    line("dr-mul2", 0, "dr-sin2", 0)
    line("dr-expr", 0, "dr-phs", 0)

    # Triangle wave from phasor~: 1. - 4. * abs(ph - 0.5)
    sig_obj("dr-tri-sh", "-~ 0.5", 2, 1, x=200.0, y=1226.0)
    sig_obj("dr-tri-ab", "abs~", 1, 1, x=200.0, y=1252.0)
    sig_obj("dr-tri-m4", "*~ -4.", 2, 1, x=200.0, y=1278.0)
    sig_obj("dr-tri", "+~ 1.", 2, 1, x=200.0, y=1304.0)
    line("dr-phs", 0, "dr-tri-sh", 0)
    line("dr-tri-sh", 0, "dr-tri-ab", 0)
    line("dr-tri-ab", 0, "dr-tri-m4", 0)
    line("dr-tri-m4", 0, "dr-tri", 0)

    # Breathe wave: 0.7 * sin1 + 0.3 * sin2
    sig_obj("dr-br-a", "*~ 0.7", 2, 1, x=110.0, y=1226.0)
    sig_obj("dr-br-b", "*~ 0.3", 2, 1, x=155.0, y=1226.0)
    sig_obj("dr-br", "+~", 2, 1, x=110.0, y=1252.0)
    line("dr-sin1", 0, "dr-br-a", 0)
    line("dr-sin2", 0, "dr-br-b", 0)
    line("dr-br-a", 0, "dr-br", 0)
    line("dr-br-b", 0, "dr-br", 1)

    # Drift shape selector~ 3 1 (1=Sine, 2=Triangle, 3=Breathe)
    obj("dr-shp-idx", "+ 1", 2, ["int"], x=20.0, y=1252.0)
    sig_obj("dr-wave", "selector~ 3 1", 4, 1, x=20.0, y=1332.0)
    line(ctrl_out["drift_shape"], 0, "dr-shp-idx", 0)
    line("dr-shp-idx", 0, "dr-wave", 0)
    line("dr-sin1", 0, "dr-wave", 1)
    line("dr-tri", 0, "dr-wave", 2)
    line("dr-br", 0, "dr-wave", 3)

    obj("dr-dep-scale", "* 0.28", 2, ["float"], x=120.0, y=1304.0)
    dr_pk, dr_ln = smooth("dr-dep", 0.0, ramp_ms=20, x=120.0, y=1332.0)
    sig_obj("dr-mod", "*~ 0.", 2, 1, x=20.0, y=1364.0)
    line(ctrl_out["filter_drift"], 0, "dr-dep-scale", 0)
    line("dr-dep-scale", 0, dr_pk, 0)
    line("dr-wave", 0, "dr-mod", 0)
    line(dr_ln, 0, "dr-mod", 1)

    # Filter Mode: 0=Clean 24dB, 1=Warm 24dB, 2=Silk 12dB, 3=Acid 24dB
    fmode_pole2 = enum_map("fm-p2", ctrl_out["filter_mode"], 0, [1.0, 1.0, 0.0, 1.0], x=300.0, y=1140.0)
    fmode_drv = enum_map("fm-drv", ctrl_out["filter_mode"], 0, [0.0, 0.5, 0.0, 0.85], x=480.0, y=1140.0)
    fmode_res = enum_map("fm-res", ctrl_out["filter_mode"], 0, [0.95, 1.0, 0.85, 1.12], x=660.0, y=1140.0)
    fp2_pk, fp2_ln = smooth("fm-p2s", 1.0, ramp_ms=15, x=300.0, y=1200.0)
    fdrv_pk, fdrv_ln = smooth("fm-drvs", 0.0, ramp_ms=15, x=480.0, y=1200.0)
    obj("fm-drvdry-inv", "!- 1.", 2, ["float"], x=555.0, y=1180.0)
    fdrvdry_pk, fdrvdry_ln = smooth("fm-drvdry", 1.0, ramp_ms=15, x=555.0, y=1206.0)
    for m_id in fmode_pole2:
        line(m_id, 0, fp2_pk, 0)
    for m_id in fmode_drv:
        line(m_id, 0, fdrv_pk, 0)
        line(m_id, 0, "fm-drvdry-inv", 0)
    line("fm-drvdry-inv", 0, fdrvdry_pk, 0)

    # Filter Pos + Drift + Washout Lift -> eff_fpos~ in [-1, 1]
    fpos_pk, fpos_ln = smooth("flt-pos", 0.0, ramp_ms=15, x=300.0, y=1260.0)
    fwet_pk, fwet_ln = smooth("flt-wet", 0.7, ramp_ms=15, x=400.0, y=1260.0)
    line(ctrl_out["filter_pos"], 0, fpos_pk, 0)
    line(ctrl_out["filter_wet"], 0, fwet_pk, 0)

    obj("fres-pak", "pak 0.25 0.95", 2, [""], x=500.0, y=1260.0)
    obj("fres-mul", "* 1.", 2, ["float"], x=500.0, y=1286.0)
    obj("fres-clip", "clip 0.08 0.90", 3, ["float"], x=500.0, y=1312.0)
    fres_pk, fres_ln = smooth("flt-res", 0.25, ramp_ms=15, x=500.0, y=1338.0)
    line(ctrl_out["filter_res"], 0, "fres-pak", 0)
    for m_id in fmode_res:
        line(m_id, 0, "fres-pak", 1)
    line("fres-pak", 0, "fres-mul", 0)
    line("fres-mul", 0, "fres-clip", 0)
    line("fres-clip", 0, fres_pk, 0)

    sig_obj("flt-sum1", "+~", 2, 1, x=300.0, y=1320.0)
    sig_obj("flt-sum2", "+~", 2, 1, x=300.0, y=1346.0)
    sig_obj("flt-eff", "clip~ -1. 1.", 3, 1, x=300.0, y=1372.0)
    line(fpos_ln, 0, "flt-sum1", 0)
    line("dr-mod", 0, "flt-sum1", 1)
    line("flt-sum1", 0, "flt-sum2", 0)
    line(wlift_ln, 0, "flt-sum2", 1)
    line("flt-sum2", 0, "flt-eff", 0)

    # LP sweep u_lp~ (0..1) -> MIDI 135.076 (20 kHz) down to 18.643 (24 Hz deep sub) -> mtof~
    sig_obj("flt-neg", "*~ -1.", 2, 1, x=20.0, y=1405.0)
    sig_obj("flt-ulp", "clip~ 0. 1.", 3, 1, x=20.0, y=1431.0)
    sig_obj("flt-ulp-sc", "*~ -116.433", 2, 1, x=20.0, y=1457.0)
    sig_obj("flt-lp1-midi", "+~ 135.076", 2, 1, x=20.0, y=1483.0)
    sig_obj("flt-lp1-hz", "mtof~", 1, 1, x=20.0, y=1509.0)

    sig_obj("flt-ulp2", "*~ 1.", 2, 1, x=110.0, y=1431.0)
    sig_obj("flt-ulp2-sc", "*~ -116.433", 2, 1, x=110.0, y=1457.0)
    sig_obj("flt-lp2-midi", "+~ 135.076", 2, 1, x=110.0, y=1483.0)
    sig_obj("flt-lp2-hz", "mtof~", 1, 1, x=110.0, y=1509.0)

    line("flt-eff", 0, "flt-neg", 0)
    line("flt-neg", 0, "flt-ulp", 0)
    line("flt-ulp", 0, "flt-ulp-sc", 0)
    line("flt-ulp-sc", 0, "flt-lp1-midi", 0)
    line("flt-lp1-midi", 0, "flt-lp1-hz", 0)
    line("flt-ulp", 0, "flt-ulp2", 0)
    line(fp2_ln, 0, "flt-ulp2", 1)
    line("flt-ulp2", 0, "flt-ulp2-sc", 0)
    line("flt-ulp2-sc", 0, "flt-lp2-midi", 0)
    line("flt-lp2-midi", 0, "flt-lp2-hz", 0)

    # HP sweep u_hp~ (0..1) -> MIDI 13.663 (18 Hz) up to 116.399 (6.8 kHz) -> mtof~
    sig_obj("flt-uhp", "clip~ 0. 1.", 3, 1, x=200.0, y=1431.0)
    sig_obj("flt-uhp-sc", "*~ 102.736", 2, 1, x=200.0, y=1457.0)
    sig_obj("flt-hp1-midi", "+~ 13.663", 2, 1, x=200.0, y=1483.0)
    sig_obj("flt-hp1-hz", "mtof~", 1, 1, x=200.0, y=1509.0)

    sig_obj("flt-uhp2", "*~ 1.", 2, 1, x=290.0, y=1431.0)
    sig_obj("flt-uhp2-sc", "*~ 102.736", 2, 1, x=290.0, y=1457.0)
    sig_obj("flt-hp2-midi", "+~ 13.663", 2, 1, x=290.0, y=1483.0)
    sig_obj("flt-hp2-hz", "mtof~", 1, 1, x=290.0, y=1509.0)

    line("flt-eff", 0, "flt-uhp", 0)
    line("flt-uhp", 0, "flt-uhp-sc", 0)
    line("flt-uhp-sc", 0, "flt-hp1-midi", 0)
    line("flt-hp1-midi", 0, "flt-hp1-hz", 0)
    line("flt-uhp", 0, "flt-uhp2", 0)
    line(fp2_ln, 0, "flt-uhp2", 1)
    line("flt-uhp2", 0, "flt-uhp2-sc", 0)
    line("flt-uhp2-sc", 0, "flt-hp2-midi", 0)
    line("flt-hp2-midi", 0, "flt-hp2-hz", 0)

    # Filter engagement, resonance engagement, headroom pad, and perceptual Filter Wet (70% default + deep LP taper)
    sig_obj("flt-abs", "abs~", 1, 1, x=400.0, y=1405.0)
    sig_obj("flt-eng-sc", "*~ 65.", 2, 1, x=400.0, y=1431.0)
    sig_obj("flt-eng", "clip~ 0. 1.", 3, 1, x=400.0, y=1457.0)
    line("flt-eff", 0, "flt-abs", 0)
    line("flt-abs", 0, "flt-eng-sc", 0)
    line("flt-eng-sc", 0, "flt-eng", 0)

    sig_obj("flt-res-act", "*~", 2, 1, x=500.0, y=1431.0)
    sig_obj("flt-res-sig", "clip~ 0.12 0.90", 3, 1, x=500.0, y=1457.0)
    sig_obj("flt-rpad-a", "*~ -0.28", 2, 1, x=500.0, y=1483.0)
    sig_obj("flt-rpad", "+~ 1.", 2, 1, x=500.0, y=1509.0)
    line(fres_ln, 0, "flt-res-act", 0)
    line("flt-eng", 0, "flt-res-act", 1)
    line("flt-res-act", 0, "flt-res-sig", 0)
    line("flt-res-act", 0, "flt-rpad-a", 0)
    line("flt-rpad-a", 0, "flt-rpad", 0)

    # Deep LP taper (> 50% left sweep pushes Filter Wet smoothly toward 100% so -100% goes deep underwater)
    sig_obj("flt-deep-sh", "-~ 0.45", 2, 1, x=600.0, y=1405.0)
    sig_obj("flt-deep-sc", "*~ 0.65", 2, 1, x=600.0, y=1431.0)
    sig_obj("flt-deep", "clip~ 0. 0.35", 3, 1, x=600.0, y=1457.0)
    sig_obj("flt-wsh-boost", "*~ 0.35", 2, 1, x=680.0, y=1431.0)
    sig_obj("flt-wet-s1", "+~", 2, 1, x=600.0, y=1483.0)
    sig_obj("flt-wet-s2", "+~", 2, 1, x=600.0, y=1509.0)
    sig_obj("flt-wet-cl", "clip~ 0. 1.", 3, 1, x=600.0, y=1535.0)
    sig_obj("flt-wet-eff", "*~", 2, 1, x=600.0, y=1561.0)
    sig_obj("flt-dry-inv", "*~ -1.", 2, 1, x=700.0, y=1535.0)
    sig_obj("flt-dry-eff", "+~ 1.", 2, 1, x=700.0, y=1561.0)

    line("flt-ulp", 0, "flt-deep-sh", 0)
    line("flt-deep-sh", 0, "flt-deep-sc", 0)
    line("flt-deep-sc", 0, "flt-deep", 0)
    line(wash_ln, 0, "flt-wsh-boost", 0)
    line(fwet_ln, 0, "flt-wet-s1", 0)
    line("flt-deep", 0, "flt-wet-s1", 1)
    line("flt-wet-s1", 0, "flt-wet-s2", 0)
    line("flt-wsh-boost", 0, "flt-wet-s2", 1)
    line("flt-wet-s2", 0, "flt-wet-cl", 0)
    line("flt-wet-cl", 0, "flt-wet-eff", 0)
    line("flt-eng", 0, "flt-wet-eff", 1)
    line("flt-wet-eff", 0, "flt-dry-inv", 0)
    line("flt-dry-inv", 0, "flt-dry-eff", 0)

    # Keep-Lows sub restore amount during HPF sweeps (tapers down during heavy Washout so transitions still lift)
    sig_obj("flt-hp-kpsc", "*~ 2.4", 2, 1, x=300.0, y=1535.0)
    sig_obj("flt-hp-kpcl", "clip~ 0. 1.", 3, 1, x=300.0, y=1561.0)
    sig_obj("flt-wsh-inv1", "*~ -0.85", 2, 1, x=400.0, y=1535.0)
    sig_obj("flt-wsh-inv2", "+~ 1.", 2, 1, x=400.0, y=1561.0)
    sig_obj("flt-hp-kp1", "*~", 2, 1, x=300.0, y=1587.0)
    sig_obj("flt-hp-keep", "*~", 2, 1, x=300.0, y=1613.0)
    line("flt-uhp", 0, "flt-hp-kpsc", 0)
    line("flt-hp-kpsc", 0, "flt-hp-kpcl", 0)
    line(wash_ln, 0, "flt-wsh-inv1", 0)
    line("flt-wsh-inv1", 0, "flt-wsh-inv2", 0)
    line("flt-hp-kpcl", 0, "flt-hp-kp1", 0)
    line("flt-wsh-inv2", 0, "flt-hp-kp1", 1)
    line("flt-hp-kp1", 0, "flt-hp-keep", 0)
    line(kl_ln, 0, "flt-hp-keep", 1)

    for ch, cx_pos in (("l", 20.0), ("r", 160.0)):
        # Optional pre-filter Warm/Acid analog saturation stage
        sig_obj(f"flt-pre-g-{ch}", "*~ 1.45", 2, 1, x=cx_pos, y=1560.0)
        sig_obj(f"flt-pre-th-{ch}", "tanh~", 1, 1, x=cx_pos, y=1586.0)
        sig_obj(f"flt-pre-tr-{ch}", "*~ 0.76", 2, 1, x=cx_pos, y=1612.0)
        sig_obj(f"flt-pre-w-{ch}", "*~", 2, 1, x=cx_pos, y=1638.0)
        sig_obj(f"flt-pre-d-{ch}", "*~", 2, 1, x=cx_pos + 60.0, y=1638.0)
        sig_obj(f"flt-in-{ch}", "+~", 2, 1, x=cx_pos, y=1664.0)

        line(f"iso-out-{ch}", 0, f"flt-pre-g-{ch}", 0)
        line(f"flt-pre-g-{ch}", 0, f"flt-pre-th-{ch}", 0)
        line(f"flt-pre-th-{ch}", 0, f"flt-pre-tr-{ch}", 0)
        line(f"flt-pre-tr-{ch}", 0, f"flt-pre-w-{ch}", 0)
        line(fdrv_ln, 0, f"flt-pre-w-{ch}", 1)
        line(f"iso-out-{ch}", 0, f"flt-pre-d-{ch}", 0)
        line(fdrvdry_ln, 0, f"flt-pre-d-{ch}", 1)
        line(f"flt-pre-w-{ch}", 0, f"flt-in-{ch}", 0)
        line(f"flt-pre-d-{ch}", 0, f"flt-in-{ch}", 1)

        # 4-Pole Cascaded SVF: 2x LP (outlet 0) -> 2x HP (outlet 1)
        sig_obj(f"flt-lp1-{ch}", "svf~ 20000. 0.25", 3, 4, x=cx_pos, y=1694.0)
        sig_obj(f"flt-lp2-{ch}", "svf~ 20000. 0.25", 3, 4, x=cx_pos, y=1722.0)
        sig_obj(f"flt-hp1-{ch}", "svf~ 18. 0.25", 3, 4, x=cx_pos, y=1750.0)
        sig_obj(f"flt-hp2-{ch}", "svf~ 18. 0.25", 3, 4, x=cx_pos, y=1778.0)

        line(f"flt-in-{ch}", 0, f"flt-lp1-{ch}", 0)
        line("flt-lp1-hz", 0, f"flt-lp1-{ch}", 1)
        line("flt-res-sig", 0, f"flt-lp1-{ch}", 2)

        line(f"flt-lp1-{ch}", 0, f"flt-lp2-{ch}", 0)
        line("flt-lp2-hz", 0, f"flt-lp2-{ch}", 1)
        line("flt-res-sig", 0, f"flt-lp2-{ch}", 2)

        line(f"flt-lp2-{ch}", 0, f"flt-hp1-{ch}", 0)
        line("flt-hp1-hz", 0, f"flt-hp1-{ch}", 1)
        line("flt-res-sig", 0, f"flt-hp1-{ch}", 2)

        line(f"flt-hp1-{ch}", 1, f"flt-hp2-{ch}", 0)
        line("flt-hp2-hz", 0, f"flt-hp2-{ch}", 1)
        line("flt-res-sig", 0, f"flt-hp2-{ch}", 2)

        sig_obj(f"flt-pad-{ch}", "*~", 2, 1, x=cx_pos, y=1806.0)
        sig_obj(f"flt-subr-{ch}", "*~", 2, 1, x=cx_pos + 60.0, y=1806.0)
        sig_obj(f"flt-wetp-{ch}", "+~", 2, 1, x=cx_pos, y=1832.0)
        sig_obj(f"flt-wg-{ch}", "*~", 2, 1, x=cx_pos, y=1858.0)
        sig_obj(f"flt-dg-{ch}", "*~", 2, 1, x=cx_pos + 60.0, y=1858.0)
        sig_obj(f"flt-out-{ch}", "+~", 2, 1, x=cx_pos, y=1884.0)

        line(f"flt-hp2-{ch}", 1, f"flt-pad-{ch}", 0)
        line("flt-rpad", 0, f"flt-pad-{ch}", 1)
        line(f"kl-sub-{ch}", 0, f"flt-subr-{ch}", 0)
        line("flt-hp-keep", 0, f"flt-subr-{ch}", 1)
        line(f"flt-pad-{ch}", 0, f"flt-wetp-{ch}", 0)
        line(f"flt-subr-{ch}", 0, f"flt-wetp-{ch}", 1)

        line(f"flt-wetp-{ch}", 0, f"flt-wg-{ch}", 0)
        line("flt-wet-eff", 0, f"flt-wg-{ch}", 1)
        line(f"iso-out-{ch}", 0, f"flt-dg-{ch}", 0)
        line("flt-dry-eff", 0, f"flt-dg-{ch}", 1)
        line(f"flt-wg-{ch}", 0, f"flt-out-{ch}", 0)
        line(f"flt-dg-{ch}", 0, f"flt-out-{ch}", 1)

    # ------------------------------------------------------------------ Stage 4: Pre-FX Saturation & Cabinet Distortion
    sat_scales = enum_map("sat-sc", ctrl_out["sat_mode"], 0, [4.8, 5.8, 4.0], x=20.0, y=1930.0)
    sat_biases = enum_map("sat-bi", ctrl_out["sat_mode"], 0, [0.0, 0.16, 0.04], x=180.0, y=1930.0)
    obj("sat-pak", "pak 0.15 4.8", 2, [""], x=20.0, y=1990.0)
    obj("sat-drv-ex", "expr 1. + $f1 * $f2", 2, ["float"], x=20.0, y=2016.0)
    obj("sat-trm-ex", "expr 1. / (1. + 0.52 * ($f1 - 1.))", 1, ["float"], x=160.0, y=2016.0)
    sat_drv_pk, sat_drv_ln = smooth("sat-drv", 1.72, ramp_ms=15, x=20.0, y=2042.0)
    sat_trm_pk, sat_trm_ln = smooth("sat-trm", 0.72, ramp_ms=15, x=160.0, y=2042.0)
    sat_bi_pk, sat_bi_ln = smooth("sat-bia", 0.0, ramp_ms=15, x=280.0, y=1990.0)
    sat_wet_pk, sat_wet_ln = smooth("sat-wet", 0.15, ramp_ms=15, x=380.0, y=1990.0)
    obj("sat-dry-inv", "!- 1.", 2, ["float"], x=470.0, y=1964.0)
    sat_dry_pk, sat_dry_ln = smooth("sat-dry", 0.85, ramp_ms=15, x=470.0, y=1990.0)

    line(ctrl_out["saturation"], 0, "sat-pak", 0)
    for m_id in sat_scales:
        line(m_id, 0, "sat-pak", 1)
    for m_id in sat_biases:
        line(m_id, 0, sat_bi_pk, 0)
    line("sat-pak", 0, "sat-drv-ex", 0)
    line("sat-drv-ex", 0, sat_drv_pk, 0)
    line("sat-drv-ex", 0, "sat-trm-ex", 0)
    line("sat-trm-ex", 0, sat_trm_pk, 0)
    line(ctrl_out["saturation"], 0, sat_wet_pk, 0)
    line(ctrl_out["saturation"], 0, "sat-dry-inv", 0)
    line("sat-dry-inv", 0, sat_dry_pk, 0)

    sat_x2 = twice_flag("sat-x2", "saturation", 1.0, x=900.0, y=1930.0)

    for ch, cx_pos in (("l", 20.0), ("r", 160.0)):
        sig_obj(f"sat-in-g-{ch}", "*~ 1.72", 2, 1, x=cx_pos, y=2095.0)
        sig_obj(f"sat-in-b-{ch}", "+~ 0.", 2, 1, x=cx_pos, y=2121.0)
        sig_obj(f"sat-ovd-{ch}", "overdrive~ 1.15", 2, 1, x=cx_pos, y=2147.0)
        sig_obj(f"sat-th-{ch}", "tanh~", 1, 1, x=cx_pos, y=2173.0)
        sig_obj(f"sat-dc-{ch}", "svf~ 20. 0.15", 3, 4, x=cx_pos, y=2199.0)
        sig_obj(f"sat-tr-{ch}", "*~ 0.72", 2, 1, x=cx_pos, y=2225.0)
        sig_obj(f"sat-wg-{ch}", "*~ 0.15", 2, 1, x=cx_pos, y=2251.0)
        sig_obj(f"sat-dg-{ch}", "*~ 0.85", 2, 1, x=cx_pos + 60.0, y=2251.0)
        sig_obj(f"sat-out-{ch}", "+~", 2, 1, x=cx_pos, y=2277.0)

        line(f"flt-out-{ch}", 0, f"sat-in-g-{ch}", 0)
        line(sat_drv_ln, 0, f"sat-in-g-{ch}", 1)
        line(f"sat-in-g-{ch}", 0, f"sat-in-b-{ch}", 0)
        line(sat_bi_ln, 0, f"sat-in-b-{ch}", 1)
        line(f"sat-in-b-{ch}", 0, f"sat-ovd-{ch}", 0)
        line(f"sat-ovd-{ch}", 0, f"sat-th-{ch}", 0)

        def sat_curve(tag, src, ch=ch):
            sig_obj(f"{tag}-b", "+~ 0.", 2, 1, x=900.0, y=2095.0)
            sig_obj(f"{tag}-ovd", "overdrive~ 1.15", 2, 1, x=900.0, y=2121.0)
            sig_obj(f"{tag}-th", "tanh~", 1, 1, x=900.0, y=2147.0)
            line(src[0], src[1], f"{tag}-b", 0)
            line(sat_bi_ln, 0, f"{tag}-b", 1)
            line(f"{tag}-b", 0, f"{tag}-ovd", 0)
            line(f"{tag}-ovd", 0, f"{tag}-th", 0)
            return (f"{tag}-th", 0)

        shaped_2x = twice(f"sat-2x-{ch}", (f"sat-in-g-{ch}", 0), sat_curve, x=900.0, y=2070.0)
        shaped = pick(f"sat-sh-{ch}", (f"sat-th-{ch}", 0), shaped_2x, sat_x2, x=900.0, y=2250.0)
        line(shaped[0], 0, f"sat-dc-{ch}", 0)
        line(f"sat-dc-{ch}", 1, f"sat-tr-{ch}", 0)
        line(sat_trm_ln, 0, f"sat-tr-{ch}", 1)
        line(f"sat-tr-{ch}", 0, f"sat-wg-{ch}", 0)
        line(sat_wet_ln, 0, f"sat-wg-{ch}", 1)
        sat_dry = pick(f"sat-dr-{ch}", (f"flt-out-{ch}", 0),
                       as_resampled(f"sat-ap-{ch}", (f"flt-out-{ch}", 0), x=1040.0, y=2070.0), sat_x2,
                       x=1040.0, y=2250.0)
        line(sat_dry[0], 0, f"sat-dg-{ch}", 0)
        line(sat_dry_ln, 0, f"sat-dg-{ch}", 1)
        line(f"sat-wg-{ch}", 0, f"sat-out-{ch}", 0)
        line(f"sat-dg-{ch}", 0, f"sat-out-{ch}", 1)

    # Sub-Protected (<130 Hz clean) Cabinet-Contoured (svf~ 4800 Hz LP) Distortion
    dst_scales = enum_map("dst-sc", ctrl_out["dist_mode"], 0, [6.5, 9.5, 8.0, 13.0], x=320.0, y=2095.0)
    dst_cabs = enum_map("dst-cab", ctrl_out["dist_mode"], 0, [4800.0, 5200.0, 4100.0, 3800.0], x=500.0, y=2095.0)
    obj("dst-pak", "pak 0. 6.5", 2, [""], x=320.0, y=2155.0)
    obj("dst-drv-ex", "expr 1. + $f1 * $f2", 2, ["float"], x=320.0, y=2181.0)
    obj("dst-trm-ex", "expr 1.15 / (1. + 0.48 * ($f1 - 1.))", 1, ["float"], x=460.0, y=2181.0)
    dst_drv_pk, dst_drv_ln = smooth("dst-drv", 1.0, ramp_ms=15, x=320.0, y=2207.0)
    dst_trm_pk, dst_trm_ln = smooth("dst-trm", 1.0, ramp_ms=15, x=460.0, y=2207.0)
    dst_cab_pk, dst_cab_ln = smooth("dst-cabf", 4800.0, ramp_ms=15, x=600.0, y=2155.0)
    dst_wet_pk, dst_wet_ln = smooth("dst-wet", 0.0, ramp_ms=15, x=600.0, y=2207.0)
    obj("dst-dry-inv", "!- 1.", 2, ["float"], x=690.0, y=2181.0)
    dst_dry_pk, dst_dry_ln = smooth("dst-dry", 1.0, ramp_ms=15, x=690.0, y=2207.0)

    line(ctrl_out["distortion"], 0, "dst-pak", 0)
    for m_id in dst_scales:
        line(m_id, 0, "dst-pak", 1)
    for m_id in dst_cabs:
        line(m_id, 0, dst_cab_pk, 0)
    line("dst-pak", 0, "dst-drv-ex", 0)
    line("dst-drv-ex", 0, dst_drv_pk, 0)
    line("dst-drv-ex", 0, "dst-trm-ex", 0)
    line("dst-trm-ex", 0, dst_trm_pk, 0)
    line(ctrl_out["distortion"], 0, dst_wet_pk, 0)
    line(ctrl_out["distortion"], 0, "dst-dry-inv", 0)
    line("dst-dry-inv", 0, dst_dry_pk, 0)

    for ch, cx_pos in (("l", 20.0), ("r", 160.0)):
        sig_obj(f"dst-x-{ch}", "cross~ 130.", 2, 2, x=cx_pos, y=2320.0)
        sig_obj(f"dst-pre-{ch}", "svf~ 950. 0.35", 3, 4, x=cx_pos, y=2346.0)
        sig_obj(f"dst-pe-m-{ch}", "*~ 0.45", 2, 1, x=cx_pos + 60.0, y=2346.0)
        sig_obj(f"dst-pe-s-{ch}", "+~", 2, 1, x=cx_pos, y=2372.0)
        sig_obj(f"dst-in-g-{ch}", "*~ 1.", 2, 1, x=cx_pos, y=2398.0)
        sig_obj(f"dst-ovd-{ch}", "overdrive~ 1.6", 2, 1, x=cx_pos, y=2424.0)
        sig_obj(f"dst-th-{ch}", "tanh~", 1, 1, x=cx_pos, y=2450.0)
        sig_obj(f"dst-cab-{ch}", "svf~ 4800. 0.2", 3, 4, x=cx_pos, y=2476.0)
        sig_obj(f"dst-tr-{ch}", "*~ 1.", 2, 1, x=cx_pos, y=2502.0)
        sig_obj(f"dst-rec-{ch}", "+~", 2, 1, x=cx_pos, y=2528.0)
        sig_obj(f"dst-wg-{ch}", "*~ 0.", 2, 1, x=cx_pos, y=2554.0)
        sig_obj(f"dst-dg-{ch}", "*~ 1.", 2, 1, x=cx_pos + 60.0, y=2554.0)
        sig_obj(f"dst-out-{ch}", "+~", 2, 1, x=cx_pos, y=2580.0)

        line(f"sat-out-{ch}", 0, f"dst-x-{ch}", 0)
        line(f"dst-x-{ch}", 1, f"dst-pre-{ch}", 0)
        line(f"dst-pre-{ch}", 2, f"dst-pe-m-{ch}", 0)   # warm mid-band pre-emphasis before clipping
        line(f"dst-x-{ch}", 1, f"dst-pe-s-{ch}", 0)
        line(f"dst-pe-m-{ch}", 0, f"dst-pe-s-{ch}", 1)
        line(f"dst-pe-s-{ch}", 0, f"dst-in-g-{ch}", 0)
        line(dst_drv_ln, 0, f"dst-in-g-{ch}", 1)
        line(f"dst-in-g-{ch}", 0, f"dst-ovd-{ch}", 0)
        line(f"dst-ovd-{ch}", 0, f"dst-th-{ch}", 0)
        line(f"dst-th-{ch}", 0, f"dst-cab-{ch}", 0)
        line(dst_cab_ln, 0, f"dst-cab-{ch}", 1)
        line(f"dst-cab-{ch}", 0, f"dst-tr-{ch}", 0)
        line(dst_trm_ln, 0, f"dst-tr-{ch}", 1)
        line(f"dst-x-{ch}", 0, f"dst-rec-{ch}", 0)      # clean <130 Hz sub recombines untouched
        line(f"dst-tr-{ch}", 0, f"dst-rec-{ch}", 1)
        line(f"dst-rec-{ch}", 0, f"dst-wg-{ch}", 0)
        line(dst_wet_ln, 0, f"dst-wg-{ch}", 1)
        line(f"sat-out-{ch}", 0, f"dst-dg-{ch}", 0)
        line(dst_dry_ln, 0, f"dst-dg-{ch}", 1)
        line(f"dst-wg-{ch}", 0, f"dst-out-{ch}", 0)
        line(f"dst-dg-{ch}", 0, f"dst-out-{ch}", 1)

    # ------------------------------------------------------------------ Stage 5: Quadrature Phaser + M/S Stereo Width
    # Quadrature LFO: Left phase 0.0, Right phase 0.25 (90 deg quadrature), sweeping 0.45..3.65 ms across 2/4/8 allpass~ stages
    obj("ph-rate-ex", "expr $f1 / 204.", 1, ["float"], x=20.0, y=2630.0)
    sig_obj("ph-lfo-l", "cycle~ 0.22", 2, 1, x=20.0, y=2656.0)
    sig_obj("ph-lfo-r", "cycle~ 0.22", 2, 1, x=140.0, y=2656.0)
    msg("ph-quad-ph", "0.25", x=220.0, y=2630.0, w=38.0)
    line("bpm-clip", 0, "ph-rate-ex", 0)
    line("ph-rate-ex", 0, "ph-lfo-l", 0)
    line("ph-rate-ex", 0, "ph-lfo-r", 0)
    line("e-lb", 0, "ph-quad-ph", 0)
    line("ph-quad-ph", 0, "ph-lfo-r", 1)

    for ch, cx_pos in (("l", 20.0), ("r", 140.0)):
        sig_obj(f"ph-dl-m-{ch}", "*~ 1.6", 2, 1, x=cx_pos, y=2682.0)
        sig_obj(f"ph-dl-ms-{ch}", "+~ 2.05", 2, 1, x=cx_pos, y=2708.0)
        line(f"ph-lfo-{ch}", 0, f"ph-dl-m-{ch}", 0)
        line(f"ph-dl-m-{ch}", 0, f"ph-dl-ms-{ch}", 0)

    # Phaser Stages: ctrl_out["phaser_stages"] emits 2, 4, or 8 -> map to selector~ index 1, 2, 3 and feedback 0.50, 0.64, 0.74
    obj("ph-stg-sel", "sel 2 4 8", 1, ["bang", "bang", "bang", ""], x=300.0, y=2630.0)
    line(ctrl_out["phaser_stages"], 0, "ph-stg-sel", 0)
    for idx_s, (s_num, g_num) in enumerate(((1, 0.50), (2, 0.64), (3, 0.74))):
        ms_i = msg(f"ph-si-{idx_s}", str(s_num), x=300.0 + idx_s * 38.0, y=2658.0, w=32.0)
        mg_i = msg(f"ph-sg-{idx_s}", str(g_num), x=430.0 + idx_s * 42.0, y=2658.0, w=38.0)
        line("ph-stg-sel", idx_s, ms_i, 0)
        line("ph-stg-sel", idx_s, mg_i, 0)
    ph_fb_pk, ph_fb_ln = smooth("ph-fb", 0.64, ramp_ms=15, x=430.0, y=2686.0)
    for idx_s in range(3):
        line(f"ph-sg-{idx_s}", 0, ph_fb_pk, 0)

    obj("ph-wet-sc", "* 0.65", 2, ["float"], x=580.0, y=2630.0)
    obj("ph-dry-ex", "expr 1. - 0.35 * $f1", 1, ["float"], x=660.0, y=2630.0)
    ph_wet_pk, ph_wet_ln = smooth("ph-wet", 0.065, ramp_ms=15, x=580.0, y=2658.0)
    ph_dry_pk, ph_dry_ln = smooth("ph-dry", 0.965, ramp_ms=15, x=660.0, y=2658.0)
    line(ctrl_out["phaser_mix"], 0, "ph-wet-sc", 0)
    line(ctrl_out["phaser_mix"], 0, "ph-dry-ex", 0)
    line("ph-wet-sc", 0, ph_wet_pk, 0)
    line("ph-dry-ex", 0, ph_dry_pk, 0)

    for ch, cx_pos in (("l", 20.0), ("r", 160.0)):
        prev_ap = f"dst-out-{ch}"
        for stg in range(1, 9):
            ap_id = sig_obj(f"ph-ap{stg}-{ch}", "allpass~ 20. 2.0 0.64", 3, 1, x=cx_pos, y=2740.0 + stg * 26.0)
            line(prev_ap, 0, ap_id, 0)
            line(f"ph-dl-ms-{ch}", 0, ap_id, 1)
            line(ph_fb_ln, 0, ap_id, 2)
            prev_ap = ap_id
        sel_ap = sig_obj(f"ph-sel-{ch}", "selector~ 3 2", 4, 1, x=cx_pos, y=2960.0)
        for idx_s in range(3):
            line(f"ph-si-{idx_s}", 0, sel_ap, 0)
        line(f"ph-ap2-{ch}", 0, sel_ap, 1)
        line(f"ph-ap4-{ch}", 0, sel_ap, 2)
        line(f"ph-ap8-{ch}", 0, sel_ap, 3)

        sig_obj(f"ph-wg-{ch}", "*~ 0.065", 2, 1, x=cx_pos, y=2988.0)
        sig_obj(f"ph-dg-{ch}", "*~ 0.965", 2, 1, x=cx_pos + 60.0, y=2988.0)
        sig_obj(f"ph-out-{ch}", "+~", 2, 1, x=cx_pos, y=3014.0)
        line(sel_ap, 0, f"ph-wg-{ch}", 0)
        line(ph_wet_ln, 0, f"ph-wg-{ch}", 1)
        line(f"dst-out-{ch}", 0, f"ph-dg-{ch}", 0)
        line(ph_dry_ln, 0, f"ph-dg-{ch}", 1)
        line(f"ph-wg-{ch}", 0, f"ph-out-{ch}", 0)
        line(f"ph-dg-{ch}", 0, f"ph-out-{ch}", 1)

    # Bidirectional M/S Stereo Width Imager (0% Mono, 15% Natural 1.0, 100% Super-Wide 2.15 + Bass Mono below 120 Hz)
    obj("wid-ex", "expr if($f1 <= 0.15, $f1 / 0.15, 1. + (($f1 - 0.15) / 0.85) * 1.15)", 1, ["float"], x=320.0, y=2960.0)
    wid_pk, wid_ln = smooth("wid-sg", 1.0, ramp_ms=20, x=320.0, y=2988.0)
    line(ctrl_out["width_mod"], 0, "wid-ex", 0)
    line("wid-ex", 0, wid_pk, 0)

    wid_breathe = enum_map("wid-br", ctrl_out["width_mode"], 0, [0.16, 0.0, 0.10], x=520.0, y=2960.0)
    wbr_pk, wbr_ln = smooth("wid-brs", 0.16, ramp_ms=20, x=520.0, y=3018.0)
    for m_id in wid_breathe:
        line(m_id, 0, wbr_pk, 0)
    sig_obj("wid-lfo", "cycle~ 0.035", 2, 1, x=640.0, y=2960.0)
    sig_obj("wid-lfo-m", "*~ 0.16", 2, 1, x=640.0, y=2988.0)
    sig_obj("wid-lfo-b", "+~ 1.", 2, 1, x=640.0, y=3014.0)
    sig_obj("wid-sg-tot", "*~", 2, 1, x=520.0, y=3050.0)
    line("wid-lfo", 0, "wid-lfo-m", 0)
    line(wbr_ln, 0, "wid-lfo-m", 1)
    line("wid-lfo-m", 0, "wid-lfo-b", 0)
    line(wid_ln, 0, "wid-sg-tot", 0)
    line("wid-lfo-b", 0, "wid-sg-tot", 1)

    # Split <120 Hz so Keep Lows keeps sub bass centered while widening highs/mids
    sig_obj("wid-x-l", "cross~ 120.", 2, 2, x=20.0, y=3050.0)
    sig_obj("wid-x-r", "cross~ 120.", 2, 2, x=140.0, y=3050.0)
    line("ph-out-l", 0, "wid-x-l", 0)
    line("ph-out-r", 0, "wid-x-r", 0)

    sig_obj("wid-sub-sum", "+~", 2, 1, x=20.0, y=3080.0)
    sig_obj("wid-sub-mono", "*~ 0.5", 2, 1, x=20.0, y=3106.0)
    line("wid-x-l", 0, "wid-sub-sum", 0)
    line("wid-x-r", 0, "wid-sub-sum", 1)
    line("wid-sub-sum", 0, "wid-sub-mono", 0)

    sig_obj("wid-mid-s", "+~", 2, 1, x=140.0, y=3080.0)
    sig_obj("wid-mid", "*~ 0.5", 2, 1, x=140.0, y=3106.0)
    sig_obj("wid-sid-s", "-~", 2, 1, x=230.0, y=3080.0)
    sig_obj("wid-sid-h", "*~ 0.5", 2, 1, x=230.0, y=3106.0)
    sig_obj("wid-sid", "*~ 1.", 2, 1, x=230.0, y=3132.0)
    line("wid-x-l", 1, "wid-mid-s", 0)
    line("wid-x-r", 1, "wid-mid-s", 1)
    line("wid-mid-s", 0, "wid-mid", 0)
    line("wid-x-l", 1, "wid-sid-s", 0)
    line("wid-x-r", 1, "wid-sid-s", 1)
    line("wid-sid-s", 0, "wid-sid-h", 0)
    line("wid-sid-h", 0, "wid-sid", 0)
    line("wid-sg-tot", 0, "wid-sid", 1)

    sig_obj("wid-hi-l", "+~", 2, 1, x=140.0, y=3160.0)
    sig_obj("wid-hi-r", "-~", 2, 1, x=230.0, y=3160.0)
    sig_obj("wid-out-l", "+~", 2, 1, x=20.0, y=3190.0)
    sig_obj("wid-out-r", "+~", 2, 1, x=140.0, y=3190.0)
    line("wid-mid", 0, "wid-hi-l", 0)
    line("wid-sid", 0, "wid-hi-l", 1)
    line("wid-mid", 0, "wid-hi-r", 0)
    line("wid-sid", 0, "wid-hi-r", 1)
    line("wid-sub-mono", 0, "wid-out-l", 0)
    line("wid-hi-l", 0, "wid-out-l", 1)
    line("wid-sub-mono", 0, "wid-out-r", 0)
    line("wid-hi-r", 0, "wid-out-r", 1)

    # Clean FX Send (>120 Hz when Keep Lows is on so sub never muddies Reverb & Delay tanks)
    sig_obj("fx-kl-inv1", "*~ -0.85", 2, 1, x=320.0, y=3132.0)
    sig_obj("fx-kl-inv2", "+~ 1.", 2, 1, x=320.0, y=3160.0)
    line(kl_ln, 0, "fx-kl-inv1", 0)
    line("fx-kl-inv1", 0, "fx-kl-inv2", 0)
    for ch, cx_pos in (("l", 20.0), ("r", 140.0)):
        sig_obj(f"fx-subg-{ch}", "*~", 2, 1, x=cx_pos, y=3220.0)
        sig_obj(f"fx-send-{ch}", "+~", 2, 1, x=cx_pos, y=3248.0)
        line("wid-sub-mono", 0, f"fx-subg-{ch}", 0)
        line("fx-kl-inv2", 0, f"fx-subg-{ch}", 1)
        line(f"wid-hi-{ch}", 0, f"fx-send-{ch}", 0)
        line(f"fx-subg-{ch}", 0, f"fx-send-{ch}", 1)

    # ------------------------------------------------------------------ Stage 6: Modulated 4-Tap Reverb + Dual-Window +12st Shimmer
    rev_tones = enum_map("rv-tn", ctrl_out["reverb_tone"], 0, [4800.0, 6800.0, 10500.0, 3400.0], x=20.0, y=3300.0)
    rev_mscale = enum_map("rv-ms", ctrl_out["reverb_mode"], 0, [1.0, 0.74, 1.14], x=220.0, y=3300.0)
    rev_shfloor = enum_map("rv-sf", ctrl_out["reverb_mode"], 0, [0.0, 0.0, 0.65], x=380.0, y=3300.0)
    shm_tones = enum_map("sh-tn", ctrl_out["shimmer_mode"], 0, [6200.0, 7800.0, 4200.0], x=540.0, y=3300.0)
    shm_gains = enum_map("sh-gn", ctrl_out["shimmer_mode"], 0, [0.65, 0.82, 0.58], x=680.0, y=3300.0)

    rv_damp_pk, rv_damp_ln = smooth("rv-damp", 6800.0, ramp_ms=20, x=20.0, y=3362.0)
    for m_id in rev_tones:
        line(m_id, 0, rv_damp_pk, 0)

    obj("rv-sz-pak", "pak 0.7 1.0", 2, [""], x=160.0, y=3362.0)
    obj("rv-fb-ex", "expr 0.62 + 0.25 * $f1", 1, ["float"], x=160.0, y=3388.0)
    obj("rv-sc-ex", "expr (0.65 + 0.65 * $f1) * $f2", 2, ["float"], x=280.0, y=3388.0)
    rv_fb_pk, rv_fb_ln = smooth("rv-fb", 0.795, ramp_ms=25, x=160.0, y=3416.0)
    rv_sc_pk, rv_sc_ln = smooth("rv-sc", 1.105, ramp_ms=25, x=280.0, y=3416.0)
    line(ctrl_out["reverb_size"], 0, "rv-sz-pak", 0)
    line(ctrl_out["reverb_size"], 0, "rv-fb-ex", 0)
    for m_id in rev_mscale:
        line(m_id, 0, "rv-sz-pak", 1)
    line("rv-fb-ex", 0, rv_fb_pk, 0)
    line("rv-sz-pak", 0, "rv-sc-ex", 0)
    line("rv-sc-ex", 0, rv_sc_pk, 0)

    # Effective Shimmer = max(shimmer_dial, reverb_mode == Shimmer ? 0.65 : 0.0) * shimmer_mode_gain
    obj("sh-pak", "pak 0. 0. 0.65", 3, [""], x=440.0, y=3362.0)
    obj("sh-eff-ex", "expr max($f1, $f2) * $f3", 3, ["float"], x=440.0, y=3388.0)
    sh_eff_pk, sh_eff_ln = smooth("sh-eff", 0.0, ramp_ms=25, x=440.0, y=3416.0)
    sh_lp_pk, sh_lp_ln = smooth("sh-lp", 6200.0, ramp_ms=20, x=600.0, y=3416.0)
    line(ctrl_out["shimmer"], 0, "sh-pak", 0)
    for m_id in rev_shfloor:
        line(m_id, 0, "sh-pak", 1)
    for m_id in shm_gains:
        line(m_id, 0, "sh-pak", 2)
    for m_id in shm_tones:
        line(m_id, 0, sh_lp_pk, 0)
    line("sh-pak", 0, "sh-eff-ex", 0)
    line("sh-eff-ex", 0, sh_eff_pk, 0)

    # Reverb Mix + Washout swell -> rv_gain~
    obj("rv-mix-pak", "pak 0.2 0.", 2, [""], x=20.0, y=3460.0)
    obj("rv-mix-ex", "expr min(1., $f1 + 0.60 * $f2 * (1. - 0.45 * $f1)) * 1.15", 2, ["float"], x=20.0, y=3486.0)
    rv_gain_pk, rv_gain_ln = smooth("rv-gain", 0.23, ramp_ms=20, x=20.0, y=3512.0)
    line(ctrl_out["reverb_mix"], 0, "rv-mix-pak", 0)
    line(ctrl_out["washout"], 0, "rv-mix-pak", 1)
    line("rv-mix-pak", 0, "rv-mix-ex", 0)
    line("rv-mix-ex", 0, rv_gain_pk, 0)

    # 2-stage Schroeder input diffusion + 4-tap chorus-modulated tank (L & R cross-diffused via tapin~/tapout~)
    base_taps_l = (31.7, 43.3, 57.1, 71.9)
    base_taps_r = (35.9, 47.9, 61.7, 76.1)
    mod_rates = (0.23, 0.31, 0.37, 0.43)
    for t_i, rate in enumerate(mod_rates):
        sig_obj(f"rv-mlfo-{t_i}", f"cycle~ {rate}", 2, 1, x=300.0 + t_i * 95.0, y=3460.0)
        sig_obj(f"rv-mspan-{t_i}", "*~ 0.85", 2, 1, x=300.0 + t_i * 95.0, y=3486.0)
        line(f"rv-mlfo-{t_i}", 0, f"rv-mspan-{t_i}", 0)

    for ch, taps, ap_d1, ap_d2, cx_pos in (
        ("l", base_taps_l, 4.7, 8.3, 20.0),
        ("r", base_taps_r, 5.1, 8.9, 220.0),
    ):
        sig_obj(f"rv-ap1-{ch}", f"allpass~ 25. {ap_d1} 0.62", 3, 1, x=cx_pos, y=3560.0)
        sig_obj(f"rv-ap2-{ch}", f"allpass~ 25. {ap_d2} 0.60", 3, 1, x=cx_pos, y=3586.0)
        sig_obj(f"rv-tin-sum-{ch}", "+~", 2, 1, x=cx_pos, y=3612.0)
        obj(f"rv-tapin-{ch}", "tapin~ 6000", 1, ["tapconnect"], x=cx_pos, y=3638.0)
        tap_arg = " ".join(str(t) for t in taps)
        sig_obj(f"rv-tapout-{ch}", f"tapout~ {tap_arg}", 4, 4, x=cx_pos, y=3666.0)

        line(f"fx-send-{ch}", 0, f"rv-ap1-{ch}", 0)
        line(f"rv-ap1-{ch}", 0, f"rv-ap2-{ch}", 0)
        line(f"rv-ap2-{ch}", 0, f"rv-tin-sum-{ch}", 0)
        line(f"rv-tin-sum-{ch}", 0, f"rv-tapin-{ch}", 0)
        line(f"rv-tapin-{ch}", 0, f"rv-tapout-{ch}", 0)

        for t_i, bt in enumerate(taps):
            sig_obj(f"rv-tbase-{ch}-{t_i}", f"*~ {bt}", 2, 1, x=cx_pos + t_i * 44.0, y=3700.0)
            sig_obj(f"rv-tdly-{ch}-{t_i}", "+~", 2, 1, x=cx_pos + t_i * 44.0, y=3726.0)
            line(rv_sc_ln, 0, f"rv-tbase-{ch}-{t_i}", 0)
            line(f"rv-tbase-{ch}-{t_i}", 0, f"rv-tdly-{ch}-{t_i}", 0)
            line(f"rv-mspan-{t_i}", 0, f"rv-tdly-{ch}-{t_i}", 1)
            line(f"rv-tdly-{ch}-{t_i}", 0, f"rv-tapout-{ch}", t_i)

        sig_obj(f"rv-ts1-{ch}", "+~", 2, 1, x=cx_pos, y=3756.0)
        sig_obj(f"rv-ts2-{ch}", "+~", 2, 1, x=cx_pos + 60.0, y=3756.0)
        sig_obj(f"rv-tsum-{ch}", "+~", 2, 1, x=cx_pos, y=3782.0)
        sig_obj(f"rv-tnorm-{ch}", "*~ 0.42", 2, 1, x=cx_pos, y=3808.0)
        sig_obj(f"rv-damp-{ch}", "onepole~ 6800.", 2, 1, x=cx_pos, y=3834.0)
        sig_obj(f"rv-hp-{ch}", "svf~ 115. 0.15", 3, 4, x=cx_pos, y=3860.0)

        line(f"rv-tapout-{ch}", 0, f"rv-ts1-{ch}", 0)
        line(f"rv-tapout-{ch}", 1, f"rv-ts1-{ch}", 1)
        line(f"rv-tapout-{ch}", 2, f"rv-ts2-{ch}", 0)
        line(f"rv-tapout-{ch}", 3, f"rv-ts2-{ch}", 1)
        line(f"rv-ts1-{ch}", 0, f"rv-tsum-{ch}", 0)
        line(f"rv-ts2-{ch}", 0, f"rv-tsum-{ch}", 1)
        line(f"rv-tsum-{ch}", 0, f"rv-tnorm-{ch}", 0)
        line(f"rv-tnorm-{ch}", 0, f"rv-damp-{ch}", 0)
        line(rv_damp_ln, 0, f"rv-damp-{ch}", 1)
        line(f"rv-damp-{ch}", 0, f"rv-hp-{ch}", 0)

    # Dual-Window 110ms Hann +12st Shimmer Pitch Shifter (phasor~ 9.09 + cos~ complementary Hann windows)
    sig_obj("sh-phs-a", "phasor~ 9.0909", 2, 1, x=460.0, y=3560.0)
    sig_obj("sh-phs-b0", "+~ 0.5", 2, 1, x=560.0, y=3560.0)
    sig_obj("sh-phs-b", "%~ 1.", 2, 1, x=560.0, y=3586.0)
    sig_obj("sh-da-m", "*~ -110.", 2, 1, x=460.0, y=3612.0)
    sig_obj("sh-da", "+~ 115.", 2, 1, x=460.0, y=3638.0)
    sig_obj("sh-db-m", "*~ -110.", 2, 1, x=560.0, y=3612.0)
    sig_obj("sh-db", "+~ 115.", 2, 1, x=560.0, y=3638.0)

    sig_obj("sh-cos", "cos~", 1, 1, x=660.0, y=3560.0)
    sig_obj("sh-wa-m", "*~ -0.5", 2, 1, x=660.0, y=3586.0)
    sig_obj("sh-wa", "+~ 0.5", 2, 1, x=660.0, y=3612.0)
    sig_obj("sh-wb-m", "*~ -1.", 2, 1, x=660.0, y=3638.0)
    sig_obj("sh-wb", "+~ 1.", 2, 1, x=660.0, y=3664.0)

    line("sh-phs-a", 0, "sh-phs-b0", 0)
    line("sh-phs-b0", 0, "sh-phs-b", 0)
    line("sh-phs-a", 0, "sh-da-m", 0)
    line("sh-da-m", 0, "sh-da", 0)
    line("sh-phs-b", 0, "sh-db-m", 0)
    line("sh-db-m", 0, "sh-db", 0)
    line("sh-phs-a", 0, "sh-cos", 0)
    line("sh-cos", 0, "sh-wa-m", 0)
    line("sh-wa-m", 0, "sh-wa", 0)
    line("sh-wa", 0, "sh-wb-m", 0)
    line("sh-wb-m", 0, "sh-wb", 0)

    for ch, opp, cx_pos in (("l", "r", 460.0), ("r", "l", 600.0)):
        sig_obj(f"sh-src-sum-{ch}", "+~", 2, 1, x=cx_pos, y=3688.0)
        sig_obj(f"sh-pre-{ch}", "onepole~ 3200.", 2, 1, x=cx_pos, y=3710.0)
        obj(f"sh-tapin-{ch}", "tapin~ 500", 1, ["tapconnect"], x=cx_pos, y=3734.0)
        sig_obj(f"sh-tapout-{ch}", "tapout~ 60. 60.", 2, 2, x=cx_pos, y=3758.0)
        sig_obj(f"sh-ga-{ch}", "*~", 2, 1, x=cx_pos, y=3782.0)
        sig_obj(f"sh-gb-{ch}", "*~", 2, 1, x=cx_pos + 60.0, y=3782.0)
        sig_obj(f"sh-raw-{ch}", "+~", 2, 1, x=cx_pos, y=3806.0)
        sig_obj(f"sh-hp-{ch}", "svf~ 240. 0.15", 3, 4, x=cx_pos, y=3830.0)
        sig_obj(f"sh-lp-{ch}", "onepole~ 6200.", 2, 1, x=cx_pos, y=3856.0)
        sig_obj(f"sh-halo-{ch}", "*~ 0.", 2, 1, x=cx_pos, y=3882.0)

        line(f"rv-hp-{ch}", 1, f"sh-src-sum-{ch}", 0)
        line(f"sh-src-sum-{ch}", 0, f"sh-pre-{ch}", 0)
        line(f"sh-pre-{ch}", 0, f"sh-tapin-{ch}", 0)
        line(f"sh-tapin-{ch}", 0, f"sh-tapout-{ch}", 0)
        line("sh-da", 0, f"sh-tapout-{ch}", 0)
        line("sh-db", 0, f"sh-tapout-{ch}", 1)
        line(f"sh-tapout-{ch}", 0, f"sh-ga-{ch}", 0)
        line("sh-wa", 0, f"sh-ga-{ch}", 1)
        line(f"sh-tapout-{ch}", 1, f"sh-gb-{ch}", 0)
        line("sh-wb", 0, f"sh-gb-{ch}", 1)
        line(f"sh-ga-{ch}", 0, f"sh-raw-{ch}", 0)
        line(f"sh-gb-{ch}", 0, f"sh-raw-{ch}", 1)
        line(f"sh-raw-{ch}", 0, f"sh-hp-{ch}", 0)
        line(f"sh-hp-{ch}", 1, f"sh-lp-{ch}", 0)
        line(sh_lp_ln, 0, f"sh-lp-{ch}", 1)
        line(f"sh-lp-{ch}", 0, f"sh-halo-{ch}", 0)
        line(sh_eff_ln, 0, f"sh-halo-{ch}", 1)

    # Cross-coupled tank feedback (L <-> R orthogonal cross-mix + subtle shimmer regeneration + tanh~ safety)
    for ch, opp, cx_pos in (("l", "r", 20.0), ("r", "l", 220.0)):
        sig_obj(f"rv-xself-{ch}", "*~ 0.72", 2, 1, x=cx_pos, y=3912.0)
        sig_obj(f"rv-xopp-{ch}", "*~ 0.28", 2, 1, x=cx_pos + 60.0, y=3912.0)
        sig_obj(f"rv-xsum-{ch}", "+~", 2, 1, x=cx_pos, y=3938.0)
        sig_obj(f"rv-shfb-{ch}", "*~ 0.26", 2, 1, x=cx_pos + 110.0, y=3912.0)
        sig_obj(f"rv-fbpre-{ch}", "+~", 2, 1, x=cx_pos, y=3964.0)
        sig_obj(f"rv-fbg-{ch}", "*~ 0.795", 2, 1, x=cx_pos, y=3990.0)
        sig_obj(f"rv-fbth-{ch}", "tanh~", 1, 1, x=cx_pos, y=4016.0)

        line(f"rv-hp-{ch}", 1, f"rv-xself-{ch}", 0)
        line(f"rv-hp-{opp}", 1, f"rv-xopp-{ch}", 0)
        line(f"rv-xself-{ch}", 0, f"rv-xsum-{ch}", 0)
        line(f"rv-xopp-{ch}", 0, f"rv-xsum-{ch}", 1)
        line(f"sh-halo-{ch}", 0, f"rv-shfb-{ch}", 0)
        line(f"rv-xsum-{ch}", 0, f"rv-fbpre-{ch}", 0)
        line(f"rv-shfb-{ch}", 0, f"rv-fbpre-{ch}", 1)
        line(f"rv-fbpre-{ch}", 0, f"rv-fbg-{ch}", 0)
        line(rv_fb_ln, 0, f"rv-fbg-{ch}", 1)
        line(f"rv-fbg-{ch}", 0, f"rv-fbth-{ch}", 0)
        line(f"rv-fbth-{ch}", 0, f"rv-tin-sum-{ch}", 1)

        sig_obj(f"rv-comb-{ch}", "+~", 2, 1, x=cx_pos, y=4044.0)
        sig_obj(f"rv-out-{ch}", "*~ 0.23", 2, 1, x=cx_pos, y=4070.0)
        line(f"rv-hp-{ch}", 1, f"rv-comb-{ch}", 0)
        line(f"sh-halo-{ch}", 0, f"rv-comb-{ch}", 1)
        line(f"rv-comb-{ch}", 0, f"rv-out-{ch}", 0)
        line(rv_gain_ln, 0, f"rv-out-{ch}", 1)

    # ------------------------------------------------------------------ Stage 7: Tempo-Synced Stereo Delay + Bidirectional Delay FB
    # Delay time ms = (15000. / bpm) * delay_div (where delay_div is 1/16th steps: 2=1/8, 3=3/16, 4=1/4, 1.333333=1/8T, 8=1/2)
    obj("dly-t-pak", "pak 120. 3.", 2, [""], x=20.0, y=4120.0)
    obj("dly-t-ex", "expr (15000. / $f1) * $f2", 2, ["float"], x=20.0, y=4146.0)
    obj("dly-t-cl", "clip 25. 5500.", 3, ["float"], x=20.0, y=4172.0)
    dly_ms_pk, dly_ms_ln = smooth("dly-ms", 375.0, ramp_ms=25, x=20.0, y=4198.0)
    line("bpm-clip", 0, "dly-t-pak", 0)
    line(ctrl_out["delay_div"], 0, "dly-t-pak", 1)
    line("dly-t-pak", 0, "dly-t-ex", 0)
    line("dly-t-ex", 0, "dly-t-cl", 0)
    line("dly-t-cl", 0, dly_ms_pk, 0)

    # Delay Mode: 0=Ping-Pong, 1=Tape, 2=Dub, 3=Shimmer
    dly_lps = enum_map("dl-lp", ctrl_out["delay_mode"], 0, [5600.0, 3200.0, 2300.0, 6800.0], x=180.0, y=4120.0)
    dly_hps = enum_map("dl-hp", ctrl_out["delay_mode"], 0, [95.0, 110.0, 200.0, 130.0], x=360.0, y=4120.0)
    dly_pp = enum_map("dl-pp", ctrl_out["delay_mode"], 0, [1.0, 0.16, 0.22, 0.18], x=540.0, y=4120.0)
    dly_self = enum_map("dl-sf", ctrl_out["delay_mode"], 0, [0.0, 0.84, 0.78, 0.82], x=680.0, y=4120.0)
    dly_sh = enum_map("dl-shm", ctrl_out["delay_mode"], 0, [0.0, 0.0, 0.0, 0.58], x=820.0, y=4120.0)

    dl_lp_pk, dl_lp_ln = smooth("dl-lpf", 5600.0, ramp_ms=20, x=180.0, y=4180.0)
    dl_hp_pk, dl_hp_ln = smooth("dl-hpf", 95.0, ramp_ms=20, x=360.0, y=4180.0)
    dl_pp_pk, dl_pp_ln = smooth("dl-ppf", 1.0, ramp_ms=15, x=540.0, y=4180.0)
    dl_sf_pk, dl_sf_ln = smooth("dl-sff", 0.0, ramp_ms=15, x=680.0, y=4180.0)
    dl_sh_pk, dl_sh_ln = smooth("dl-shf", 0.0, ramp_ms=15, x=820.0, y=4180.0)
    for m_id in dly_lps:
        line(m_id, 0, dl_lp_pk, 0)
    for m_id in dly_hps:
        line(m_id, 0, dl_hp_pk, 0)
    for m_id in dly_pp:
        line(m_id, 0, dl_pp_pk, 0)
    for m_id in dly_self:
        line(m_id, 0, dl_sf_pk, 0)
    for m_id in dly_sh:
        line(m_id, 0, dl_sh_pk, 0)

    obj("dly-fb-pak", "pak 0.45 0.", 2, [""], x=180.0, y=4240.0)
    obj("dly-fb-ex", "expr min(0.88, $f1 + 0.18 * $f2)", 2, ["float"], x=180.0, y=4266.0)
    dly_fb_pk, dly_fb_ln = smooth("dly-fb", 0.45, ramp_ms=20, x=180.0, y=4292.0)
    line(ctrl_out["delay_fb"], 0, "dly-fb-pak", 0)
    line(ctrl_out["washout"], 0, "dly-fb-pak", 1)
    line("dly-fb-pak", 0, "dly-fb-ex", 0)
    line("dly-fb-ex", 0, dly_fb_pk, 0)

    obj("dly-mx-pak", "pak 0.15 0. 0.45", 3, [""], x=380.0, y=4240.0)
    obj("dly-mx-ex", "expr min(1., $f1 + 0.42 * $f2 * (1. - 0.5 * $f1) + if($f1 > 0.005, max(0., ($f3 - 0.5) * 0.45), 0.)) * 1.08",
        3, ["float"], x=380.0, y=4266.0)
    dly_gain_pk, dly_gain_ln = smooth("dly-gain", 0.162, ramp_ms=20, x=380.0, y=4292.0)
    line(ctrl_out["delay_mix"], 0, "dly-mx-pak", 0)
    line(ctrl_out["washout"], 0, "dly-mx-pak", 1)
    line(ctrl_out["delay_fb"], 0, "dly-mx-pak", 2)
    line("dly-mx-pak", 0, "dly-mx-ex", 0)
    line("dly-mx-ex", 0, dly_gain_pk, 0)

    # Ping-Pong vs Stereo input feed: L always gets input; R input is scaled by dl_sf_ln (0 in Ping-Pong so L bounces cleanly into R!)
    sig_obj("dly-in-r-sc", "*~ 0.", 2, 1, x=220.0, y=4340.0)
    line("fx-send-r", 0, "dly-in-r-sc", 0)
    line(dl_sf_ln, 0, "dly-in-r-sc", 1)

    for ch, in_src, cx_pos in (("l", "fx-send-l", 20.0), ("r", "dly-in-r-sc", 220.0)):
        sig_obj(f"dly-tin-sum-{ch}", "+~", 2, 1, x=cx_pos, y=4368.0)
        obj(f"dly-tapin-{ch}", "tapin~ 6000", 1, ["tapconnect"], x=cx_pos, y=4394.0)
        sig_obj(f"dly-tapout-{ch}", "tapout~ 375.", 1, 1, x=cx_pos, y=4420.0)
        sig_obj(f"dly-lp-{ch}", "onepole~ 5600.", 2, 1, x=cx_pos, y=4446.0)
        sig_obj(f"dly-hp-{ch}", "svf~ 95. 0.15", 3, 4, x=cx_pos, y=4472.0)
        sig_obj(f"dly-th-{ch}", "tanh~", 1, 1, x=cx_pos, y=4498.0)

        line(in_src, 0, f"dly-tin-sum-{ch}", 0)
        line(f"dly-tin-sum-{ch}", 0, f"dly-tapin-{ch}", 0)
        line(f"dly-tapin-{ch}", 0, f"dly-tapout-{ch}", 0)
        line(dly_ms_ln, 0, f"dly-tapout-{ch}", 0)
        line(f"dly-tapout-{ch}", 0, f"dly-lp-{ch}", 0)
        line(dl_lp_ln, 0, f"dly-lp-{ch}", 1)
        line(f"dly-lp-{ch}", 0, f"dly-hp-{ch}", 0)
        line(dl_hp_ln, 0, f"dly-hp-{ch}", 1)
        line(f"dly-hp-{ch}", 1, f"dly-th-{ch}", 0)

    for ch, opp, cx_pos in (("l", "r", 20.0), ("r", "l", 220.0)):
        sig_obj(f"dly-shsend-{ch}", "*~ 0.", 2, 1, x=cx_pos + 130.0, y=4498.0)
        sig_obj(f"dly-shret-{ch}", "*~ 0.", 2, 1, x=cx_pos + 130.0, y=4526.0)
        sig_obj(f"dly-fbsf-{ch}", "*~ 0.", 2, 1, x=cx_pos, y=4526.0)
        sig_obj(f"dly-fbpp-{ch}", "*~ 1.", 2, 1, x=cx_pos + 65.0, y=4526.0)
        sig_obj(f"dly-fbmix-{ch}", "+~", 2, 1, x=cx_pos, y=4552.0)
        sig_obj(f"dly-fbsh-{ch}", "+~", 2, 1, x=cx_pos, y=4576.0)
        sig_obj(f"dly-fbg-{ch}", "*~ 0.45", 2, 1, x=cx_pos, y=4600.0)
        sig_obj(f"dly-wetp-{ch}", "+~", 2, 1, x=cx_pos + 75.0, y=4552.0)
        sig_obj(f"dly-out-{ch}", "*~ 0.162", 2, 1, x=cx_pos + 75.0, y=4600.0)

        line(f"dly-th-{ch}", 0, f"dly-shsend-{ch}", 0)
        line(dl_sh_ln, 0, f"dly-shsend-{ch}", 1)
        line(f"dly-shsend-{ch}", 0, f"sh-src-sum-{ch}", 1)
        line(f"sh-lp-{ch}", 0, f"dly-shret-{ch}", 0)
        line(dl_sh_ln, 0, f"dly-shret-{ch}", 1)

        line(f"dly-th-{ch}", 0, f"dly-fbsf-{ch}", 0)
        line(dl_sf_ln, 0, f"dly-fbsf-{ch}", 1)
        line(f"dly-th-{opp}", 0, f"dly-fbpp-{ch}", 0)
        line(dl_pp_ln, 0, f"dly-fbpp-{ch}", 1)
        line(f"dly-fbsf-{ch}", 0, f"dly-fbmix-{ch}", 0)
        line(f"dly-fbpp-{ch}", 0, f"dly-fbmix-{ch}", 1)
        line(f"dly-fbmix-{ch}", 0, f"dly-fbsh-{ch}", 0)
        line(f"dly-shret-{ch}", 0, f"dly-fbsh-{ch}", 1)
        line(f"dly-fbsh-{ch}", 0, f"dly-fbg-{ch}", 0)
        line(dly_fb_ln, 0, f"dly-fbg-{ch}", 1)
        line(f"dly-fbg-{ch}", 0, f"dly-tin-sum-{ch}", 1)
        line(f"dly-th-{ch}", 0, f"dly-wetp-{ch}", 0)
        line(f"dly-shret-{ch}", 0, f"dly-wetp-{ch}", 1)
        line(f"dly-wetp-{ch}", 0, f"dly-out-{ch}", 0)
        line(dly_gain_ln, 0, f"dly-out-{ch}", 1)

    # ------------------------------------------------------------------ Stage 8: Bus Sum + Rhythmic Pump + Warmth + Dry/Wet
    # Unity-loudness Washout & high-reverb dry body pad
    obj("bus-pad-pak", "pak 0.2 0.", 2, [""], x=20.0, y=4630.0)
    obj("bus-pad-ex", "expr max(0.12, (1. - 0.65 * $f2) * (1. - max(0., ($f1 - 0.30) * 0.45)))", 2, ["float"], x=20.0, y=4656.0)
    bus_pad_pk, bus_pad_ln = smooth("bus-pad", 1.0, ramp_ms=20, x=20.0, y=4682.0)
    line(ctrl_out["reverb_mix"], 0, "bus-pad-pak", 0)
    line(ctrl_out["washout"], 0, "bus-pad-pak", 1)
    line("bus-pad-pak", 0, "bus-pad-ex", 0)
    line("bus-pad-ex", 0, bus_pad_pk, 0)

    # Tempo-locked sidechain Pump (1/4 = 4n, 1/8 = 8n, 1/2 = 2n @lock 1) smoothed by onepole~ 35. (zero clicks!)
    sig_obj("pmp-ph-4n", "phasor~ 4n @lock 1", 2, 1, x=260.0, y=4630.0)
    sig_obj("pmp-ph-8n", "phasor~ 8n @lock 1", 2, 1, x=380.0, y=4630.0)
    sig_obj("pmp-ph-2n", "phasor~ 2n @lock 1", 2, 1, x=500.0, y=4630.0)
    obj("pmp-rt-idx", "+ 1", 2, ["int"], x=620.0, y=4630.0)
    sig_obj("pmp-ph", "selector~ 3 1", 4, 1, x=260.0, y=4660.0)
    line(ctrl_out["pump_rate"], 0, "pmp-rt-idx", 0)
    line("pmp-rt-idx", 0, "pmp-ph", 0)
    line("pmp-ph-4n", 0, "pmp-ph", 1)
    line("pmp-ph-8n", 0, "pmp-ph", 2)
    line("pmp-ph-2n", 0, "pmp-ph", 3)

    # Sidechain curve: 0.5 - 0.5 * cos~(ph) ducks cleanly to 0 at beat 0.0, peaks at offbeat 0.5, smoothed by onepole~ 35.
    sig_obj("pmp-cos", "cos~", 1, 1, x=260.0, y=4688.0)
    sig_obj("pmp-cm", "*~ -0.5", 2, 1, x=260.0, y=4714.0)
    sig_obj("pmp-sw", "+~ 0.5", 2, 1, x=260.0, y=4740.0)
    sig_obj("pmp-sm", "onepole~ 35.", 2, 1, x=260.0, y=4766.0)
    # Ducking amount = (1 - swell) * pump_depth; envelope = 1 - ducking_amount
    sig_obj("pmp-inv1", "*~ -1.", 2, 1, x=260.0, y=4792.0)
    sig_obj("pmp-duck0", "+~ 1.", 2, 1, x=260.0, y=4818.0)
    pmp_dep_pk, pmp_dep_ln = smooth("pmp-dep", 0.0, ramp_ms=15, x=380.0, y=4766.0)
    sig_obj("pmp-duck", "*~ 0.", 2, 1, x=260.0, y=4844.0)
    sig_obj("pmp-dneg", "*~ -1.", 2, 1, x=260.0, y=4870.0)
    sig_obj("pmp-env", "+~ 1.", 2, 1, x=260.0, y=4896.0)

    line("pmp-ph", 0, "pmp-cos", 0)
    line("pmp-cos", 0, "pmp-cm", 0)
    line("pmp-cm", 0, "pmp-sw", 0)
    line("pmp-sw", 0, "pmp-sm", 0)
    line("pmp-sm", 0, "pmp-inv1", 0)
    line("pmp-inv1", 0, "pmp-duck0", 0)
    line(ctrl_out["pump_depth"], 0, pmp_dep_pk, 0)
    line("pmp-duck0", 0, "pmp-duck", 0)
    line(pmp_dep_ln, 0, "pmp-duck", 1)
    line("pmp-duck", 0, "pmp-dneg", 0)
    line("pmp-dneg", 0, "pmp-env", 0)

    # Bus Warmth Glue + Ceiling Mode + Master Dry/Wet
    wrm_scales = enum_map("wrm-sc", ctrl_out["warmth_mode"], 0, [1.8, 2.3, 1.5], x=500.0, y=4740.0)
    obj("wrm-pak", "pak 0. 1.8", 2, [""], x=500.0, y=4800.0)
    obj("wrm-drv-ex", "expr 1. + $f1 * $f2", 2, ["float"], x=500.0, y=4826.0)
    obj("wrm-trm-ex", "expr 1. / (1. + 0.42 * ($f1 - 1.))", 1, ["float"], x=640.0, y=4826.0)
    wrm_drv_pk, wrm_drv_ln = smooth("wrm-drv", 1.0, ramp_ms=15, x=500.0, y=4852.0)
    wrm_trm_pk, wrm_trm_ln = smooth("wrm-trm", 1.0, ramp_ms=15, x=640.0, y=4852.0)
    wrm_wet_pk, wrm_wet_ln = smooth("wrm-wet", 0.0, ramp_ms=15, x=500.0, y=4906.0)
    obj("wrm-dry-inv", "!- 1.", 2, ["float"], x=640.0, y=4880.0)
    wrm_dry_pk, wrm_dry_ln = smooth("wrm-dry", 1.0, ramp_ms=15, x=640.0, y=4906.0)

    line(ctrl_out["warmth"], 0, "wrm-pak", 0)
    for m_id in wrm_scales:
        line(m_id, 0, "wrm-pak", 1)
    line("wrm-pak", 0, "wrm-drv-ex", 0)
    line("wrm-drv-ex", 0, wrm_drv_pk, 0)
    line("wrm-drv-ex", 0, "wrm-trm-ex", 0)
    line("wrm-trm-ex", 0, wrm_trm_pk, 0)
    line(ctrl_out["warmth"], 0, wrm_wet_pk, 0)
    line(ctrl_out["warmth"], 0, "wrm-dry-inv", 0)
    line("wrm-dry-inv", 0, wrm_dry_pk, 0)

    ceil_soft = enum_map("ceil-w", ctrl_out["out_mode"], 0, [0.55, 1.0, 0.0], x=500.0, y=4964.0)
    ceil_w_pk, ceil_w_ln = smooth("ceil-ws", 0.55, ramp_ms=15, x=500.0, y=5020.0)
    obj("ceil-d-inv", "!- 1.", 2, ["float"], x=640.0, y=4994.0)
    ceil_d_pk, ceil_d_ln = smooth("ceil-ds", 0.45, ramp_ms=15, x=640.0, y=5020.0)
    for m_id in ceil_soft:
        line(m_id, 0, ceil_w_pk, 0)
        line(m_id, 0, "ceil-d-inv", 0)
    line("ceil-d-inv", 0, ceil_d_pk, 0)

    wet_pk, wet_ln = smooth("mst-wet", 1.0, ramp_ms=15, x=500.0, y=5078.0)
    obj("mst-dry-inv", "!- 1.", 2, ["float"], x=640.0, y=5052.0)
    dry_pk, dry_ln = smooth("mst-dry", 0.0, ramp_ms=15, x=640.0, y=5078.0)
    line(ctrl_out["wet"], 0, wet_pk, 0)
    line(ctrl_out["wet"], 0, "mst-dry-inv", 0)
    line("mst-dry-inv", 0, dry_pk, 0)

    wrm_x2 = twice_flag("wrm-x2", "warmth", 0.0, x=900.0, y=4740.0)

    for ch_idx, (ch, cx_pos) in enumerate((("l", 20.0), ("r", 160.0))):
        sig_obj(f"bus-dryp-{ch}", "*~ 1.", 2, 1, x=cx_pos, y=4940.0)
        sig_obj(f"bus-s1-{ch}", "+~", 2, 1, x=cx_pos, y=4966.0)
        sig_obj(f"bus-s2-{ch}", "+~", 2, 1, x=cx_pos, y=4992.0)
        sig_obj(f"bus-pmp-{ch}", "*~ 1.", 2, 1, x=cx_pos, y=5018.0)

        sig_obj(f"wrm-in-{ch}", "*~ 1.", 2, 1, x=cx_pos, y=5044.0)
        sig_obj(f"wrm-th-{ch}", "tanh~", 1, 1, x=cx_pos, y=5070.0)
        sig_obj(f"wrm-tr-{ch}", "*~ 1.", 2, 1, x=cx_pos, y=5096.0)
        sig_obj(f"wrm-wg-{ch}", "*~ 0.", 2, 1, x=cx_pos, y=5122.0)
        sig_obj(f"wrm-dg-{ch}", "*~ 1.", 2, 1, x=cx_pos + 60.0, y=5122.0)
        sig_obj(f"wrm-out-{ch}", "+~", 2, 1, x=cx_pos, y=5148.0)

        sig_obj(f"mst-wg-{ch}", "*~ 1.", 2, 1, x=cx_pos, y=5174.0)
        sig_obj(f"mst-dg-{ch}", "*~ 0.", 2, 1, x=cx_pos + 60.0, y=5174.0)
        sig_obj(f"mst-mix-{ch}", "+~", 2, 1, x=cx_pos, y=5200.0)

        sig_obj(f"ceil-th-{ch}", "tanh~", 1, 1, x=cx_pos, y=5226.0)
        sig_obj(f"ceil-wg-{ch}", "*~ 0.55", 2, 1, x=cx_pos, y=5252.0)
        sig_obj(f"ceil-dg-{ch}", "*~ 0.45", 2, 1, x=cx_pos + 60.0, y=5252.0)
        sig_obj(f"ceil-sum-{ch}", "+~", 2, 1, x=cx_pos, y=5278.0)
        sig_obj(f"ceil-out-{ch}", "clip~ -1.25 1.25", 3, 1, x=cx_pos, y=5304.0)

        line(f"wid-out-{ch}", 0, f"bus-dryp-{ch}", 0)
        line(bus_pad_ln, 0, f"bus-dryp-{ch}", 1)
        line(f"bus-dryp-{ch}", 0, f"bus-s1-{ch}", 0)
        line(f"rv-out-{ch}", 0, f"bus-s1-{ch}", 1)
        line(f"bus-s1-{ch}", 0, f"bus-s2-{ch}", 0)
        line(f"dly-out-{ch}", 0, f"bus-s2-{ch}", 1)
        line(f"bus-s2-{ch}", 0, f"bus-pmp-{ch}", 0)
        line("pmp-env", 0, f"bus-pmp-{ch}", 1)

        line(f"bus-pmp-{ch}", 0, f"wrm-in-{ch}", 0)
        line(wrm_drv_ln, 0, f"wrm-in-{ch}", 1)
        line(f"wrm-in-{ch}", 0, f"wrm-th-{ch}", 0)

        def wrm_curve(tag, src):
            sig_obj(f"{tag}-th", "tanh~", 1, 1, x=900.0, y=5070.0)
            line(src[0], src[1], f"{tag}-th", 0)
            return (f"{tag}-th", 0)

        warmed_2x = twice(f"wrm-2x-{ch}", (f"wrm-in-{ch}", 0), wrm_curve, x=900.0, y=5044.0)
        warmed = pick(f"wrm-sh-{ch}", (f"wrm-th-{ch}", 0), warmed_2x, wrm_x2, x=900.0, y=5226.0)
        line(warmed[0], 0, f"wrm-tr-{ch}", 0)
        line(wrm_trm_ln, 0, f"wrm-tr-{ch}", 1)
        line(f"wrm-tr-{ch}", 0, f"wrm-wg-{ch}", 0)
        line(wrm_wet_ln, 0, f"wrm-wg-{ch}", 1)
        wrm_dry = pick(f"wrm-dr-{ch}", (f"bus-pmp-{ch}", 0),
                       as_resampled(f"wrm-ap-{ch}", (f"bus-pmp-{ch}", 0), x=1040.0, y=5044.0), wrm_x2,
                       x=1040.0, y=5226.0)
        line(wrm_dry[0], 0, f"wrm-dg-{ch}", 0)
        line(wrm_dry_ln, 0, f"wrm-dg-{ch}", 1)
        line(f"wrm-wg-{ch}", 0, f"wrm-out-{ch}", 0)
        line(f"wrm-dg-{ch}", 0, f"wrm-out-{ch}", 1)

        line(f"wrm-out-{ch}", 0, f"mst-wg-{ch}", 0)
        line(wet_ln, 0, f"mst-wg-{ch}", 1)
        dry = (plugin, ch_idx)
        for stage, flag, x in (("sat", sat_x2, 1180.0), ("wrm", wrm_x2, 1320.0)):
            dry = pick(f"mst-{stage}-{ch}", dry, as_resampled(f"mst-{stage}ap-{ch}", dry, x=x, y=5044.0), flag,
                       x=x, y=5226.0)
        line(dry[0], dry[1], f"mst-dg-{ch}", 0)
        line(dry_ln, 0, f"mst-dg-{ch}", 1)
        line(f"mst-wg-{ch}", 0, f"mst-mix-{ch}", 0)
        line(f"mst-dg-{ch}", 0, f"mst-mix-{ch}", 1)

        line(f"mst-mix-{ch}", 0, f"ceil-th-{ch}", 0)
        line(f"ceil-th-{ch}", 0, f"ceil-wg-{ch}", 0)
        line(ceil_w_ln, 0, f"ceil-wg-{ch}", 1)
        line(f"mst-mix-{ch}", 0, f"ceil-dg-{ch}", 0)
        line(ceil_d_ln, 0, f"ceil-dg-{ch}", 1)
        line(f"ceil-wg-{ch}", 0, f"ceil-sum-{ch}", 0)
        line(f"ceil-dg-{ch}", 0, f"ceil-sum-{ch}", 1)
        line(f"ceil-sum-{ch}", 0, f"ceil-out-{ch}", 0)
        line(f"ceil-out-{ch}", 0, plugout, ch_idx)

    p["boxes"] = boxes
    p["lines"] = lines
    p["openinpresentation"] = 1
    p["devicewidth"] = float(W)
    p["description"] = ("HypnoMix Entrancer: native MSP 4-pole DJ filter (70% default wet), shimmer/hall/plate reverb, "
                        "tempo delay, quadrature phaser, width, bus pump, saturation, cabinet distortion, 3-band isolator "
                        "and Unfold Chain rack builder")
    return patch


def build_amxd_bytes(tpl=None):
    """Build and return the complete binary .amxd payload (falls back to embedded blank header if Live is absent)."""
    tpl_path = Path(tpl) if tpl else D.template()
    if tpl_path and tpl_path.exists():
        head, patch = D.read_amxd(tpl_path)
    elif tpl is not None:
        raise FileNotFoundError(f"template not found: {tpl}")
    else:
        head, patch = FALLBACK_AMXD_HEAD, _fallback_base_patch()
    built = build_patch(patch)
    body = json.dumps(built, indent="\t").encode("utf-8") + b"\n\x00"
    return head + b"ptch" + struct.pack("<I", len(body)) + body


def is_entrancer_device(name):
    """Return True if *name* refers to the Entrancer device under either its current or legacy name."""
    s = str(name).strip()
    if s.lower().endswith(".amxd"):
        s = s[:-5]
    return s in DEVICE_NAMES


def find_entrancer_device(base):
    """Find the Entrancer .amxd under *base* (a Max Audio Effect folder, User Library, or direct folder).

    Matches the HypnoMix Entrancer device name.
    Returns the Path to the .amxd file, or None if not found.
    """
    base = Path(base).expanduser()
    roots = [base, base / "Presets" / "Audio Effects" / "Max Audio Effect"]
    for root in roots:
        for dname in DEVICE_NAMES:
            for fname in (f"{dname}.amxd", DEVICE_FILE):
                cand = root / dname / fname
                if cand.is_file():
                    return cand
        for fname in (DEVICE_FILE,):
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
    if OLD_DEVICE_NAME and out.name == DEVICE_NAME:
        old_dir = out.parent / OLD_DEVICE_NAME
        if old_dir.exists():
            if _same_path(old_dir, out):
                _rename_case_in_place(old_dir, out)
                if OLD_DEVICE_FILE:
                    old_file = out / OLD_DEVICE_FILE
                    new_file = out / DEVICE_FILE
                    if _same_path(old_file, new_file):
                        _rename_case_in_place(old_file, new_file)
                return None
            return old_dir
    if OLD_DEVICE_FILE:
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
    out.mkdir(parents=True, exist_ok=True)
    (out / CHAIN_JS_FILE).write_text(chain_script(), encoding="utf-8")
    D.write_amxd(out / DEVICE_FILE, head, build_patch(patch))
    return out


def main():
    ap = argparse.ArgumentParser(prog="hypnomix entrancerdevice", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
    # Remove any bare duplicate HypnoMix Entrancer.amxd outside the subfolder so sidecar .js is always found
    if not a.out and out.parent.is_dir():
        bare = out.parent / DEVICE_FILE
        if bare.is_file():
            try:
                bare.unlink()
            except OSError:
                pass
    old_left = _legacy_copy(out)
    print(f"wrote {od / DEVICE_FILE}\n      {od / CHAIN_JS_FILE}   (keep the two together)")
    if old_left is not None:
        print(f"left existing {old_left} in place so saved Live sets still open.")
    print(f"In Live: drag {DEVICE_NAME} onto a group or master track, and press play.")


if __name__ == "__main__":
    main()
