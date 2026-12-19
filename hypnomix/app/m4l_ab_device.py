#!/usr/bin/env python3
"""Make the HypnoMix Snapshot A-B Max for Live device: standalone whole-set A/B/C/D mix snapshots in Live.

  python -m hypnomix.app.m4l_ab_device                 write into your Live User Library
  python -m hypnomix.app.m4l_ab_device --out FOLDER    write into a custom folder

Drag "HypnoMix Snapshot A-B" (User Library -> Presets -> Audio Effects -> Max Audio Effect -> HypnoMix Snapshot A-B)
onto Master or any track in Ableton Live. Works 100% standalone inside Live with zero external server required:
capture up to 4 whole-set snapshots (A, B, C, D) across every track, return, send, and device (plus up to 16 key
parameters per device), flip A <-> B, copy A -> B, and trim post-output gain (-12 to +12 dB) for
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
autowatch = 0;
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
var VALUE_TOL = 1e-4;

var st = {
    ready: false,
    selfId: "",
    activeSlot: "A",
    prevSlot: "B",
    trimDb: 0.0,
    slotTrim: {A: 0.0, B: 0.0, C: 0.0, D: 0.0},
    snapshots: {A: null, B: null, C: null, D: null},
    lastSwitchMs: 0,
    flash: "Press Store A / Store B to save the mix",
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

function readName(api) {
    try {
        var v = api.get("name");
        return (v instanceof Array) ? v.join(" ") : String(v || "");
    } catch (e) { return ""; }
}

function validId(api) {
    return !!(api && api.id && String(api.id) !== "0");
}

// Two LiveAPI objects are reused for the whole capture (pointing them at each path with goto) instead of
// building one per parameter, which would be thousands of objects on a big set.
var probes = [null, null];
function point(which, path) {
    if (!probes[which]) probes[which] = new LiveAPI(path);
    else probes[which].goto(path);
    return probes[which];
}

function readParam(path, fallback) {
    var pa = point(1, path);
    if (!validId(pa)) return null;
    return {id: String(pa.id), val: readNum(pa, "value", fallback)};
}

function captureDevices(basePath) {
    var devs = [];
    try {
        var nd = Math.min(24, point(0, basePath).getcount("devices"));
        for (var d = 0; d < nd; d++) {
            var dp = basePath + " devices " + d;
            var dev = point(0, dp);
            if (!validId(dev)) continue;
            if (st.selfId && String(dev.id) === st.selfId) continue;
            var devId = String(dev.id);
            var devName = readName(dev);
            var np = dev.getcount("parameters");
            var on = null;
            if (np > 0) on = readParam(dp + " parameters 0", 1.0);
            var params = [];
            var limit = Math.min(np, MAX_PARAMS_PER_DEV + 1);
            for (var pi = 1; pi < limit; pi++) {
                var pa = point(1, dp + " parameters " + pi);
                if (!validId(pa)) continue;
                var enabled = 1;
                try { enabled = readBool(pa, "is_enabled"); } catch (eEn) { enabled = 1; }
                if (!enabled) continue;
                params.push({id: String(pa.id), val: readNum(pa, "value", 0.0)});
            }
            devs.push({id: devId, name: devName, on: on, params: params});
        }
    } catch (e) { }
    return devs;
}

function captureTrack(basePath, isMaster) {
    var t = point(0, basePath);
    if (!validId(t)) return null;
    var out = {
        id: String(t.id),
        name: readName(t),
        isMaster: isMaster ? true : false,
        mute: isMaster ? 0 : readBool(t, "mute"),
        solo: isMaster ? 0 : readBool(t, "solo"),
        vol: null,
        pan: null,
        sends: [],
        devices: []
    };
    out.vol = readParam(basePath + " mixer_device volume", 0.85);
    if (!isMaster) {
        out.pan = readParam(basePath + " mixer_device panning", 0.0);
        try {
            var ns = Math.min(16, point(1, basePath + " mixer_device").getcount("sends"));
            for (var si = 0; si < ns; si++) {
                var sp = readParam(basePath + " mixer_device sends " + si, 0.0);
                if (sp) out.sends.push(sp);
            }
        } catch (e2) { }
    }
    out.devices = captureDevices(basePath);
    return out;
}

function captureSnapshot() {
    var song = point(0, "live_set");
    if (!validId(song)) return null;
    var tracks = [];
    var nt = Math.min(64, song.getcount("tracks"));
    for (var i = 0; i < nt; i++) {
        var tr = captureTrack("live_set tracks " + i, false);
        if (tr) tracks.push(tr);
    }
    var returns = [];
    var nr = Math.min(16, point(0, "live_set").getcount("return_tracks"));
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
    st.activeSlot = slot;
    st.lastSwitchMs = Math.max(1, nowMs() - t0);
    var devCnt = 0;
    for (var i = 0; i < snap.tracks.length; i++) devCnt += snap.tracks[i].devices.length;
    for (var j = 0; j < snap.returns.length; j++) devCnt += snap.returns[j].devices.length;
    if (snap.master) devCnt += snap.master.devices.length;
    flash("Stored " + slot + " (" + snap.tracks.length + " tracks, " + devCnt + " devices)");
}

// Recall works by object id, not by position, and compares with what Live holds right now.
var recallApi = null;
function byId(id) {
    if (!recallApi) recallApi = new LiveAPI("id " + id);
    else recallApi.goto("id " + id);
    if (!validId(recallApi) || String(recallApi.id) !== String(id)) return null;
    return recallApi;
}

function restoreValue(entry, ctx) {
    if (!entry) return;
    var api = byId(entry.id);
    if (!api) { ctx.skipped++; return; }
    var cur = readNum(api, "value", NaN);
    if (isNaN(cur) || Math.abs(cur - entry.val) > VALUE_TOL) {
        try { api.set("value", entry.val); ctx.writes++; } catch (e) { ctx.skipped++; }
    }
}

function restoreFlag(trackId, prop, want, ctx) {
    var api = byId(trackId);
    if (!api) return;
    if (readBool(api, prop) !== (want ? 1 : 0)) {
        try { api.set(prop, want ? 1 : 0); ctx.writes++; } catch (e) { ctx.skipped++; }
    }
}

function restoreTrack(target, ctx) {
    var t = byId(target.id);
    // Skip a track that was deleted, or whose name changed (its id may now mean something else to the user).
    if (!t || (!target.isMaster && readName(t) !== target.name)) { ctx.skipped++; return; }
    if (!target.isMaster) {
        restoreFlag(target.id, "mute", target.mute, ctx);
        restoreFlag(target.id, "solo", target.solo, ctx);
    }
    restoreValue(target.vol, ctx);
    restoreValue(target.pan, ctx);
    for (var si = 0; si < target.sends.length; si++) restoreValue(target.sends[si], ctx);
    for (var di = 0; di < target.devices.length; di++) {
        var dev = target.devices[di];
        if (!byId(dev.id)) { ctx.skipped++; continue; }
        restoreValue(dev.on, ctx);
        for (var pi = 0; pi < dev.params.length; pi++) restoreValue(dev.params[pi], ctx);
    }
}

function recallSlot(slot) {
    if (!st.ready) { flash("Live API initializing..."); return; }
    var snap = st.snapshots[slot];
    if (!snap) {
        flash("Slot " + slot + " is empty: press Store " + slot + " first");
        return;
    }
    var t0 = nowMs();
    var ctx = {writes: 0, skipped: 0};
    for (var i = 0; i < snap.tracks.length; i++) restoreTrack(snap.tracks[i], ctx);
    for (var r = 0; r < snap.returns.length; r++) restoreTrack(snap.returns[r], ctx);
    if (snap.master) restoreTrack(snap.master, ctx);
    if (st.activeSlot !== slot) st.prevSlot = st.activeSlot;
    st.activeSlot = slot;
    // Drive the Trim dial itself: it is the one place the gain value lives, and it passes it on to the gain stage.
    var tdb = st.slotTrim[slot] || 0.0;
    st.trimDb = tdb;
    outlet(0, "dial", tdb);
    st.lastSwitchMs = Math.max(0, nowMs() - t0);
    var msg = "Recalled " + slot + ": " + ctx.writes + (ctx.writes === 1 ? " change" : " changes");
    if (ctx.skipped > 0) msg += ", " + ctx.skipped + " skipped (tracks moved or deleted)";
    flash(msg);
}

function flipAB() {
    var next = (st.activeSlot === "A") ? "B" : "A";
    if (!st.snapshots[next]) {
        flash("Slot " + next + " is empty: press Store " + next + " first");
        return;
    }
    recallSlot(next);
}

function copyAtoB() {
    if (!st.snapshots.A) {
        flash("Slot A is empty: press Store A first");
        return;
    }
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
        drawButton("Store " + csl, cx, 72, sw, 26, [0.18, 0.16, 0.14, 1], amber, ink, "cap:" + csl);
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
        ? ("Active: " + st.activeSlot + " · " + activeSnap.tracks.length + " tracks, " + activeSnap.returns.length + " returns")
        : ("Active: " + st.activeSlot + " (empty: press Store " + st.activeSlot + ")");
    drawText(infoLine, 18, 122, ink, 10, true);
    drawText(st.flash, 18, 135, okCol, 9, false);
    drawText("Snapshots last until this Live set is closed.", 18, 148, mute, 8.5, false);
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
        box("obj-45", "route trim_amp dial", [250.0, 260.0, 110.0, 22.0], 1, ["", "", ""]),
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
        line("obj-45", 1, "obj-50", 0),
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
