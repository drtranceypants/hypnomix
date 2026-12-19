#!/usr/bin/env python3
"""Make the HypnoMix Snapshot A-B Max for Live device: standalone whole-set A/B/C/D mix snapshots in Live.

  python -m hypnomix.app.m4l_ab_device                 write into your Live User Library
  python -m hypnomix.app.m4l_ab_device --out FOLDER    write into a custom folder

Drag "HypnoMix Snapshot A-B" (User Library -> Presets -> Audio Effects -> Max Audio Effect -> HypnoMix Snapshot A-B)
onto Master or any track in Ableton Live. Works 100% standalone inside Live with zero external server required:
capture up to 4 whole-set snapshots (A, B, C, D) across every track, return, send, and device (plus up to 16 key
parameters per device), flip A <-> B in < 30 ms, copy A -> B, and trim post-output gain (-12 to +12 dB) for
loudness-matched comparison.
"""
import argparse
import sys
from pathlib import Path

from hypnomix.app import device as D

W, H = 460, 169
JSUI_W = 386
DEVICE_NAME = "HypnoMix Snapshot A-B"
AMXD_NAME = "HypnoMix Snapshot A-B.amxd"
JS_NAME = "hypnomix_snapshot_ab.js"


JS = r"""// HypnoMix Snapshot A-B (jsui, strict ES5): standalone whole-set A/B/C/D mix snapshots inside Live.
autowatch = 1;
inlets = 1;
outlets = 1;

if (typeof mgraphics != "undefined") {
    mgraphics.init();
    mgraphics.relative_coords = 0;
    mgraphics.autofill = 0;
}

var W = __JSUI_W__, H = __H__;
var SLOTS = ["A", "B", "C", "D"];
var MAX_PARAMS_PER_DEV = 16;

var st = {
    ready: false,
    selfId: "",
    activeSlot: "A",
    prevSlot: "B",
    trimDb: 0.0,
    slotTrim: {A: 0.0, B: 0.0, C: 0.0, D: 0.0},
    snapshots: {A: null, B: null, C: null, D: null},
    lastApplied: null,
    lastSwitchMs: 0,
    flash: "Standalone · Click Cap A / Cap B to snapshot mix",
    flashUntil: 0
};
var buttons = [];
var dead = false;

function nowMs() { return new Date().getTime(); }
function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
function redraw() { if (!dead && typeof mgraphics != "undefined") mgraphics.redraw(); }

function flash(msg) {
    st.flash = String(msg || "");
    st.flashUntil = nowMs() + 5000;
    redraw();
}

function sendTrimAmp(db) {
    var clamped = clamp(parseFloat(db) || 0.0, -12.0, 12.0);
    st.trimDb = clamped;
    var amp = Math.pow(10.0, clamped / 20.0);
    outlet(0, "trim_amp", amp);
}

function bang() {
    st.ready = true;
    try {
        var me = new LiveAPI("this_device");
        if (me && me.id) st.selfId = String(me.id);
    } catch (e) { }
    sendTrimAmp(st.trimDb);
    redraw();
}

function loadbang() {
    sendTrimAmp(st.trimDb);
    redraw();
}

function notifydeleted() {
    dead = true;
}

function trim_db(val) {
    var db = clamp(parseFloat(val) || 0.0, -12.0, 12.0);
    st.slotTrim[st.activeSlot] = db;
    sendTrimAmp(db);
    redraw();
}

function flip_ab() {
    flipAB();
}

function readNum(api, prop, fallback) {
    try {
        var v = parseFloat(api.get(prop));
        return isNaN(v) ? fallback : v;
    } catch (e) { return fallback; }
}

function readBool(api, prop) {
    try {
        return parseInt(api.get(prop), 10) ? 1 : 0;
    } catch (e) { return 0; }
}

function captureDevices(basePath) {
    var devs = [];
    try {
        var parent = new LiveAPI(basePath);
        var nd = Math.min(24, parent.getcount("devices"));
        for (var d = 0; d < nd; d++) {
            var dp = basePath + " devices " + d;
            var dev = new LiveAPI(dp);
            if (!dev || !dev.id || dev.id == "0") continue;
            if (st.selfId && String(dev.id) === st.selfId) continue;
            var np = dev.getcount("parameters");
            var onVal = 1.0;
            if (np > 0) {
                var p0 = new LiveAPI(dp + " parameters 0");
                if (p0 && p0.id && p0.id != "0") onVal = readNum(p0, "value", 1.0);
            }
            var params = [];
            var limit = Math.min(np, MAX_PARAMS_PER_DEV + 1);
            for (var pi = 1; pi < limit; pi++) {
                var pa = new LiveAPI(dp + " parameters " + pi);
                if (!pa || !pa.id || pa.id == "0") continue;
                var enabled = 1;
                try { enabled = readBool(pa, "is_enabled"); } catch (eEn) { enabled = 1; }
                if (!enabled) continue;
                params.push({idx: pi, val: readNum(pa, "value", 0.0)});
            }
            devs.push({index: d, on: onVal, params: params});
        }
    } catch (e) { }
    return devs;
}

function captureTrack(basePath, isMaster) {
    var t = new LiveAPI(basePath);
    if (!t || !t.id || t.id == "0") return null;
    var vol = 0.85;
    var pan = 0.0;
    var sends = [];
    try {
        var va = new LiveAPI(basePath + " mixer_device volume");
        if (va && va.id && va.id != "0") vol = readNum(va, "value", 0.85);
    } catch (e0) { }
    if (!isMaster) {
        try {
            var pa = new LiveAPI(basePath + " mixer_device panning");
            if (pa && pa.id && pa.id != "0") pan = readNum(pa, "value", 0.0);
        } catch (e1) { }
        try {
            var mix = new LiveAPI(basePath + " mixer_device");
            var ns = Math.min(16, mix.getcount("sends"));
            for (var si = 0; si < ns; si++) {
                var sa = new LiveAPI(basePath + " mixer_device sends " + si);
                if (sa && sa.id && sa.id != "0") sends.push(readNum(sa, "value", 0.0));
            }
        } catch (e2) { }
    }
    return {
        path: basePath,
        isMaster: isMaster ? true : false,
        vol: vol,
        pan: pan,
        mute: isMaster ? 0 : readBool(t, "mute"),
        solo: isMaster ? 0 : readBool(t, "solo"),
        sends: sends,
        devices: captureDevices(basePath)
    };
}

function captureSnapshot() {
    var song = new LiveAPI("live_set");
    if (!song || !song.id || song.id == "0") return null;
    var tracks = [];
    var nt = Math.min(64, song.getcount("tracks"));
    for (var i = 0; i < nt; i++) {
        var tr = captureTrack("live_set tracks " + i, false);
        if (tr) tracks.push(tr);
    }
    var returns = [];
    var nr = Math.min(16, song.getcount("return_tracks"));
    for (var r = 0; r < nr; r++) {
        var rt = captureTrack("live_set return_tracks " + r, false);
        if (rt) returns.push(rt);
    }
    var master = captureTrack("live_set master_track", true);
    return {
        capturedAt: nowMs(),
        tracks: tracks,
        returns: returns,
        master: master
    };
}

function cloneObj(o) {
    return JSON.parse(JSON.stringify(o));
}

function captureSlot(slot) {
    if (!st.ready) { flash("Live API initializing..."); return; }
    var t0 = nowMs();
    var snap = captureSnapshot();
    if (!snap) { flash("Could not read Live Set"); return; }
    st.snapshots[slot] = snap;
    st.lastApplied = cloneObj(snap);
    st.activeSlot = slot;
    st.lastSwitchMs = Math.max(1, nowMs() - t0);
    var devCnt = 0;
    for (var i = 0; i < snap.tracks.length; i++) devCnt += snap.tracks[i].devices.length;
    for (var j = 0; j < snap.returns.length; j++) devCnt += snap.returns[j].devices.length;
    if (snap.master) devCnt += snap.master.devices.length;
    flash("Captured " + slot + " (" + snap.tracks.length + " trk, " + devCnt + " dev, " + st.lastSwitchMs + " ms)");
}

function applyTrackDiff(target, prev) {
    var bp = target.path;
    var t = new LiveAPI(bp);
    if (!t || !t.id || t.id == "0") return 0;
    var writes = 0;

    if (!prev || Math.abs(target.vol - prev.vol) > 1e-5) {
        try { new LiveAPI(bp + " mixer_device volume").set("value", target.vol); writes++; } catch (e0) { }
    }
    if (!target.isMaster) {
        if (!prev || Math.abs(target.pan - prev.pan) > 1e-5) {
            try { new LiveAPI(bp + " mixer_device panning").set("value", target.pan); writes++; } catch (e1) { }
        }
        if (!prev || target.mute !== prev.mute) {
            try { t.set("mute", target.mute ? 1 : 0); writes++; } catch (e2) { }
        }
        if (!prev || target.solo !== prev.solo) {
            try { t.set("solo", target.solo ? 1 : 0); writes++; } catch (e3) { }
        }
        for (var si = 0; si < target.sends.length; si++) {
            var pv = (prev && prev.sends && prev.sends.length > si) ? prev.sends[si] : NaN;
            if (isNaN(pv) || Math.abs(target.sends[si] - pv) > 1e-5) {
                try { new LiveAPI(bp + " mixer_device sends " + si).set("value", target.sends[si]); writes++; } catch (e4) { }
            }
        }
    }
    for (var di = 0; di < target.devices.length; di++) {
        var dev = target.devices[di];
        var pDev = (prev && prev.devices && prev.devices.length > di) ? prev.devices[di] : null;
        var dp = bp + " devices " + dev.index;
        if (!pDev || Math.abs(dev.on - pDev.on) > 0.1) {
            try { new LiveAPI(dp + " parameters 0").set("value", dev.on); writes++; } catch (e5) { }
        }
        for (var pi = 0; pi < dev.params.length; pi++) {
            var pr = dev.params[pi];
            var pVal = (pDev && pDev.params && pDev.params[pi] && pDev.params[pi].idx === pr.idx) ? pDev.params[pi].val : NaN;
            if (isNaN(pVal) || Math.abs(pr.val - pVal) > 1e-5) {
                try { new LiveAPI(dp + " parameters " + pr.idx).set("value", pr.val); writes++; } catch (e6) { }
            }
        }
    }
    return writes;
}

function recallSlot(slot) {
    if (!st.ready) { flash("Live API initializing..."); return; }
    var snap = st.snapshots[slot];
    if (!snap) {
        captureSlot(slot);
        return;
    }
    var t0 = nowMs();
    var prev = st.lastApplied;
    var writes = 0;
    for (var i = 0; i < snap.tracks.length; i++) {
        var pTr = (prev && prev.tracks && prev.tracks.length > i) ? prev.tracks[i] : null;
        writes += applyTrackDiff(snap.tracks[i], pTr);
    }
    for (var r = 0; r < snap.returns.length; r++) {
        var pRt = (prev && prev.returns && prev.returns.length > r) ? prev.returns[r] : null;
        writes += applyTrackDiff(snap.returns[r], pRt);
    }
    if (snap.master) {
        writes += applyTrackDiff(snap.master, prev ? prev.master : null);
    }
    if (st.activeSlot !== slot) st.prevSlot = st.activeSlot;
    st.activeSlot = slot;
    st.lastApplied = snap;
    sendTrimAmp(st.slotTrim[slot] || 0.0);
    st.lastSwitchMs = Math.max(0, nowMs() - t0);
    flash("Active " + slot + " (" + writes + " updates in " + st.lastSwitchMs + " ms)");
}

function flipAB() {
    var next = (st.activeSlot === "A") ? "B" : "A";
    recallSlot(next);
}

function copyAtoB() {
    if (!st.snapshots.A) {
        captureSlot("A");
    }
    if (!st.snapshots.A) return;
    st.snapshots.B = cloneObj(st.snapshots.A);
    st.slotTrim.B = st.slotTrim.A;
    flash("Copied Snapshot A -> B");
}

// ---------------------------------------------------------------- drawing (386 x 169 jsui surface)
function drawText(str, x, y, rgba, size, bold) {
    mgraphics.select_font_face(bold ? "Arial Bold" : "Arial");
    mgraphics.set_font_size(size);
    mgraphics.set_source_rgba(rgba[0], rgba[1], rgba[2], rgba[3]);
    mgraphics.move_to(x, y);
    mgraphics.show_text(String(str));
}

function drawButton(label, x, y, w, h, bg, border, fg, act) {
    mgraphics.set_source_rgba(bg[0], bg[1], bg[2], bg[3]);
    mgraphics.rectangle_rounded(x, y, w, h, 5, 5);
    mgraphics.fill();
    if (border) {
        mgraphics.set_source_rgba(border[0], border[1], border[2], border[3]);
        mgraphics.set_line_width(1);
        mgraphics.rectangle_rounded(x + 0.5, y + 0.5, w - 1, h - 1, 5, 5);
        mgraphics.stroke();
    }
    mgraphics.select_font_face("Arial Bold");
    mgraphics.set_font_size(10);
    var tw = mgraphics.text_measure(label)[0];
    drawText(label, x + Math.max(4, (w - tw) / 2), y + Math.floor(h * 0.65), fg, 10, true);
    buttons.push({x: x, y: y, w: w, h: h, act: act});
}

function paint() {
    if (dead) return;
    buttons = [];
    mgraphics.set_source_rgba(0.094, 0.090, 0.082, 1);
    mgraphics.rectangle(0, 0, W, H);
    mgraphics.fill();

    mgraphics.set_source_rgba(0.486, 0.749, 0.557, 0.9);
    mgraphics.rectangle(0, 0, W * 0.5, 2);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.690, 0.596, 0.941, 0.9);
    mgraphics.rectangle(W * 0.5, 0, W * 0.5, 2);
    mgraphics.fill();

    var ink = [0.933, 0.902, 0.855, 1];
    var mute = [0.604, 0.569, 0.525, 1];
    var okCol = [0.486, 0.749, 0.557, 1];
    var violet = [0.690, 0.596, 0.941, 1];
    var amber = [0.878, 0.537, 0.365, 1];

    drawText("HYPNOMIX SNAPSHOT A-B", 10, 18, ink, 10.5, true);
    drawText("Trim: " + (st.trimDb >= 0 ? "+" : "") + st.trimDb.toFixed(1) + " dB", 275, 18, okCol, 10, true);

    // Row 1: Recall A / B / C / D + A <-> B
    var sx = 10;
    var sw = 62;
    for (var i = 0; i < SLOTS.length; i++) {
        var sl = SLOTS[i];
        var has = !!st.snapshots[sl];
        var isAct = (st.activeSlot === sl);
        var bg = isAct ? [0.24, 0.38, 0.28, 1] : (has ? [0.16, 0.15, 0.14, 1] : [0.12, 0.11, 0.10, 1]);
        var brd = isAct ? okCol : (has ? violet : [0.24, 0.22, 0.20, 1]);
        var lbl = sl + (has ? " ●" : " ○");
        drawButton(lbl, sx, 30, sw, 32, bg, brd, ink, "recall:" + sl);
        sx += sw + 6;
    }
    drawButton("A <-> B", sx, 30, 96, 32, [0.32, 0.26, 0.48, 1], violet, ink, "flip");

    // Row 2: Capture A/B/C/D + Copy A->B
    var cx = 10;
    for (var j = 0; j < SLOTS.length; j++) {
        var csl = SLOTS[j];
        drawButton("Cap " + csl, cx, 72, sw, 26, [0.18, 0.16, 0.14, 1], amber, ink, "cap:" + csl);
        cx += sw + 6;
    }
    drawButton("Copy A -> B", cx, 72, 96, 26, [0.18, 0.16, 0.14, 1], [0.32, 0.29, 0.26, 1], ink, "copyAB");

    // Status box
    mgraphics.set_source_rgba(0.125, 0.118, 0.110, 1);
    mgraphics.rectangle_rounded(10, 108, W - 20, 50, 6, 6);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.20, 0.18, 0.16, 1);
    mgraphics.set_line_width(1);
    mgraphics.rectangle_rounded(10.5, 108.5, W - 21, 49, 6, 6);
    mgraphics.stroke();

    var activeSnap = st.snapshots[st.activeSlot];
    var infoLine = activeSnap
        ? ("Active: " + st.activeSlot + " · " + activeSnap.tracks.length + " tracks, " + activeSnap.returns.length + " returns · " + st.lastSwitchMs + " ms")
        : ("Active: " + st.activeSlot + " (empty — click Cap " + st.activeSlot + " to capture mix)");
    drawText(infoLine, 18, 128, ink, 10, true);
    drawText(st.flash, 18, 146, okCol, 9.5, false);
}

function onclick(x, y) {
    if (dead) return;
    for (var i = 0; i < buttons.length; i++) {
        var b = buttons[i];
        if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) {
            var a = b.act;
            if (a.indexOf("recall:") === 0) recallSlot(a.slice(7));
            else if (a.indexOf("cap:") === 0) captureSlot(a.slice(4));
            else if (a === "flip") flipAB();
            else if (a === "copyAB") copyAtoB();
            redraw();
            return;
        }
    }
}
"""


def render_js():
    """Render `hypnomix_snapshot_ab.js` with geometry constants."""
    return JS.replace("__JSUI_W__", str(JSUI_W)).replace("__H__", str(H))


def build_patch(patch):
    """Transform a blank Max Audio Effect patcher dict into HypnoMix Snapshot A-B."""
    p = patch["patcher"]

    def box(bid, text, rect, nin, outs, **kw):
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

    def line(a, ao, b, bi=0):
        return {"patchline": {"source": [a, ao], "destination": [b, bi]}}

    keep = [
        b
        for b in p["boxes"]
        if b["box"].get("text") in ("Device vertical limit",)
    ]
    plugin_box = next(
        (b for b in p["boxes"] if b["box"].get("text") == "plugin~"),
        {"box": {"id": "obj-1", "maxclass": "newobj", "numinlets": 2, "numoutlets": 2, "outlettype": ["signal", "signal"], "patching_rect": [48.0, 34.0, 53.0, 20.0], "text": "plugin~"}},
    )
    plugout_box = next(
        (b for b in p["boxes"] if b["box"].get("text") == "plugout~"),
        {"box": {"id": "obj-2", "maxclass": "newobj", "numinlets": 2, "numoutlets": 0, "outlettype": [], "patching_rect": [48.0, 220.0, 53.0, 20.0], "text": "plugout~"}},
    )
    pin_id = plugin_box["box"]["id"]
    pout_id = plugout_box["box"]["id"]

    dsp_boxes = [
        plugin_box,
        plugout_box,
        box("obj-40", "*~ 1.", [48.0, 145.0, 34.0, 22.0], 2, ["signal"]),
        box("obj-41", "*~ 1.", [98.0, 145.0, 34.0, 22.0], 2, ["signal"]),
        box("obj-42", "line~ 1.", [160.0, 110.0, 44.0, 22.0], 2, ["signal", "bang"]),
        box("obj-43", "loadbang", [160.0, 34.0, 58.0, 22.0], 1, ["bang"]),
        {"box": {"id": "obj-44", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""], "patching_rect": [160.0, 68.0, 34.0, 22.0], "text": "1. 0"}},
        box("obj-45", "route trim_amp", [250.0, 260.0, 88.0, 22.0], 1, ["", ""]),
        {"box": {"id": "obj-46", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""], "patching_rect": [250.0, 290.0, 46.0, 22.0], "text": "$1 15."}},
    ]

    ui_boxes = [
        box("obj-20", "live.thisdevice", [250.0, 34.0, 83.0, 22.0], 1, ["bang", "int", "int"]),
        box("obj-31", "deferlow", [345.0, 34.0, 56.0, 22.0], 1, [""]),
        {
            "box": {
                "id": "obj-21",
                "maxclass": "jsui",
                "filename": JS_NAME,
                "border": 0,
                "numinlets": 1,
                "numoutlets": 1,
                "outlettype": [""],
                "parameter_enable": 0,
                "patching_rect": [250.0, 74.0, float(JSUI_W), float(H)],
                "presentation": 1,
                "presentation_rect": [0.0, 0.0, float(JSUI_W), float(H)],
            }
        },
        {
            "box": {
                "id": "obj-50",
                "maxclass": "live.dial",
                "numinlets": 1,
                "numoutlets": 2,
                "outlettype": ["", "float"],
                "parameter_enable": 1,
                "patching_rect": [660.0, 34.0, 60.0, 52.0],
                "presentation": 1,
                "presentation_rect": [392.0, 18.0, 60.0, 52.0],
                "saved_attribute_attributes": {
                    "valueof": {
                        "parameter_longname": "Trim dB",
                        "parameter_shortname": "Trim dB",
                        "parameter_type": 0,
                        "parameter_mmin": -12.0,
                        "parameter_mmax": 12.0,
                        "parameter_initial_enable": 1,
                        "parameter_initial": [0.0],
                        "parameter_unitstyle": 4,
                    }
                },
                "varname": "Trim dB",
            }
        },
        box("obj-51", "prepend trim_db", [660.0, 96.0, 96.0, 22.0], 1, [""]),
        {
            "box": {
                "id": "obj-52",
                "maxclass": "live.text",
                "mode": 0,
                "text": "Flip A/B",
                "texton": "Flip A/B",
                "fontsize": 9.5,
                "numinlets": 1,
                "numoutlets": 2,
                "outlettype": ["", ""],
                "parameter_enable": 0,
                "patching_rect": [770.0, 34.0, 60.0, 22.0],
                "presentation": 1,
                "presentation_rect": [392.0, 80.0, 60.0, 22.0],
            }
        },
        {"box": {"id": "obj-53", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""], "patching_rect": [770.0, 68.0, 50.0, 22.0], "text": "flip_ab"}},
        {
            "box": {
                "id": "obj-54",
                "maxclass": "live.text",
                "mode": 0,
                "text": "0 dB",
                "texton": "0 dB",
                "fontsize": 9.5,
                "numinlets": 1,
                "numoutlets": 2,
                "outlettype": ["", ""],
                "parameter_enable": 0,
                "patching_rect": [660.0, 130.0, 60.0, 20.0],
                "presentation": 1,
                "presentation_rect": [392.0, 110.0, 60.0, 20.0],
            }
        },
        {"box": {"id": "obj-55", "maxclass": "message", "numinlets": 2, "numoutlets": 1, "outlettype": [""], "patching_rect": [660.0, 160.0, 29.5, 22.0], "text": "0."}},
    ]

    p["boxes"] = ui_boxes + dsp_boxes + keep
    p["lines"] = [
        line(pin_id, 0, "obj-40", 0),
        line(pin_id, 1, "obj-41", 0),
        line("obj-40", 0, pout_id, 0),
        line("obj-41", 0, pout_id, 1),
        line("obj-42", 0, "obj-40", 1),
        line("obj-42", 0, "obj-41", 1),
        line("obj-43", 0, "obj-44", 0),
        line("obj-44", 0, "obj-42", 0),
        line("obj-20", 0, "obj-31", 0),
        line("obj-31", 0, "obj-21", 0),
        line("obj-21", 0, "obj-45", 0),
        line("obj-45", 0, "obj-46", 0),
        line("obj-46", 0, "obj-42", 0),
        line("obj-50", 0, "obj-51", 0),
        line("obj-51", 0, "obj-21", 0),
        line("obj-52", 0, "obj-53", 0),
        line("obj-53", 0, "obj-21", 0),
        line("obj-54", 0, "obj-55", 0),
        line("obj-55", 0, "obj-50", 0),
    ]
    p["openinpresentation"] = 1
    p["devicewidth"] = float(W)
    p["autosave"] = 0
    p["description"] = "HypnoMix Snapshot A-B: whole-set A/B/C/D mix snapshots and loudness-matched switching inside Live"
    return patch


def build(out, tpl=None):
    """Build `HypnoMix Snapshot A-B.amxd` and `hypnomix_snapshot_ab.js` into `out`."""
    tpl_path = Path(tpl) if tpl else D.template()
    if not tpl_path or not tpl_path.exists():
        raise FileNotFoundError(
            "could not find Live's blank Max Audio Effect (is Ableton Live with Max for Live installed?); "
            "pass --template PATH to a 'Max Audio Effect.amxd'"
        )
    head, patch = D.read_amxd(tpl_path)
    out_dir = Path(out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / JS_NAME).write_text(render_js(), encoding="utf-8")
    D.write_amxd(out_dir / AMXD_NAME, head, build_patch(patch))
    return out_dir


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="hypnomix abdevice",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--out", help="folder to write into (default: your Live User Library)")
    ap.add_argument("--template", help="a blank 'Max Audio Effect.amxd' (default: the one inside your Live)")
    a = ap.parse_args(argv)
    from hypnomix.install import user_library, user_library_words

    lib = user_library()
    max_fx_dir = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
    out = a.out or (max_fx_dir / DEVICE_NAME)
    if not a.out and not lib.is_dir():
        sys.exit(f"no Live User Library at {user_library_words()}: say where to write with --out FOLDER")
    try:
        od = build(out, a.template)
    except (FileNotFoundError, ValueError) as e:
        sys.exit(str(e))
    print(f"wrote {od / AMXD_NAME}\n      {od / JS_NAME}   (keep the two together)")
    print("In Live: drag HypnoMix Snapshot A-B from the browser onto Master or any track.")


if __name__ == "__main__":
    main()
