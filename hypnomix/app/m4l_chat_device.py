#!/usr/bin/env python3
"""Make the HypnoMix AI Chat Max for Live device: a floating AI mixing assistant inside Live.

  python -m hypnomix.app.m4l_chat_device                 write into your Live User Library
  python -m hypnomix.app.m4l_chat_device --out FOLDER    write into a custom folder

Drag "HypnoMix AI Chat" (User Library -> Presets -> Audio Effects -> Max Audio Effect -> HypnoMix AI Chat)
onto Master or any audio/return track in Ableton Live. Audio passes through bit-transparently (`plugin~` ->
`plugout~`), and a floating, resizable `jweb` window opens automatically to host the HypnoMix AI Assistant
with live read/write access to your open Live Set via `LiveAPI`.
"""
import argparse
import json
import sys
from pathlib import Path

from hypnomix.app import device as D

W, H = 250, 169
WIN_X, WIN_Y, WIN_W, WIN_H = 860, 140, 420, 620
DEFAULT_PORT = D.DEFAULT_PORT
DEVICE_NAME = "HypnoMix AI Chat"
AMXD_NAME = "HypnoMix AI Chat.amxd"
JS_NAME = "hypnomix_ai_chat.js"


def app_port():
    """Port the HypnoMix app listens on (HYPNOMIX_PORT if set, else 8791)."""
    return D.app_port()


PORT = app_port()


JS = r"""// HypnoMix AI Chat (jsui strip + js floating-window helper) for Max for Live.
autowatch = 1;
immediate = 0;
var IS_WIN = typeof jsarguments != "undefined" && jsarguments.length > 1 && jsarguments[1] == "window";
inlets = 1;
outlets = 2;

var BASE = "http://127.0.0.1:__PORT__";
var W = __W__, H = __H__;
var WIN_W = __WIN_W__, WIN_H = __WIN_H__;

// ---------------------------------------------------------------- shared lifecycle / cleanup
var dead = false;
var pending = [];

function now() { return new Date().getTime(); }

function abortPending() {
    for (var i = 0; i < pending.length; i++) {
        try { pending[i].onreadystatechange = null; pending[i].abort(); } catch (e) { }
    }
    pending = [];
}

// ================================================================ floating window helper (js window)
var winRect = {left: __WIN_X__, top: __WIN_Y__, width: WIN_W, height: WIN_H};
var lastJwebSize = {width: WIN_W, height: WIN_H};
var winSizeTask = null;

function winApplyFlags(bringFront) {
    if (dead || !IS_WIN) return;
    outlet(0, "window", "flags", "float");
    outlet(0, "window", "flags", "grow");
    outlet(0, "window", "flags", "nozoom");
    outlet(0, "window", "flags", "close");
    outlet(0, "title", "HypnoMix AI Assistant");
    outlet(0, "window", "exec");
    if (bringFront) outlet(0, "front");
}

function winPollSize() {
    if (dead || !IS_WIN) return;
    outlet(0, "window", "getsize");
}

function winStart() {
    if (!IS_WIN || dead) return;
    winApplyFlags(false);
    if (!winSizeTask) {
        winSizeTask = new Task(winPollSize, this);
        winSizeTask.interval = 900;
    }
    winSizeTask.repeat();
}

function resize(w, h) {
    if (!IS_WIN || dead) return;
    var nw = Math.max(260, Math.min(1400, parseInt(w, 10) || WIN_W));
    var nh = Math.max(300, Math.min(1200, parseInt(h, 10) || WIN_H));
    winRect.width = nw;
    winRect.height = nh;
    outlet(0, "window", "size", winRect.left, winRect.top, winRect.left + nw, winRect.top + nh);
    outlet(0, "window", "exec");
    if (nw != lastJwebSize.width || nh != lastJwebSize.height) {
        lastJwebSize.width = nw;
        lastJwebSize.height = nh;
        outlet(0, "script", "size", "jweb1", nw, nh);
        outlet(0, "script", "move", "jweb1", 0, 0);
    }
}

function window(sub) {
    if (!IS_WIN || dead) return;
    if (sub == "size" && arguments.length >= 5) {
        var l = parseInt(arguments[1], 10);
        var t = parseInt(arguments[2], 10);
        var r = parseInt(arguments[3], 10);
        var b = parseInt(arguments[4], 10);
        if (!isNaN(l) && !isNaN(t) && !isNaN(r) && !isNaN(b)) {
            winRect.left = l;
            winRect.top = t;
            var nw = Math.max(260, r - l);
            var nh = Math.max(300, b - t);
            winRect.width = nw;
            winRect.height = nh;
            if (nw != lastJwebSize.width || nh != lastJwebSize.height) {
                lastJwebSize.width = nw;
                lastJwebSize.height = nh;
                outlet(0, "script", "size", "jweb1", nw, nh);
                outlet(0, "script", "move", "jweb1", 0, 0);
            }
        }
    }
}

function reload(urlStr) {
    if (!IS_WIN || dead) return;
    outlet(1, "read", urlStr ? String(urlStr) : (BASE + "/m4l-chat"));
}

function front() {
    if (!IS_WIN || dead) return;
    winApplyFlags(true);
}

// jweb status outlet no-op handlers so Max never logs "js: no function ..."
function onloadstart() {}
function onloadend() {}
function url() {}
function title() {}
function anything() {}

// ================================================================ device strip + LiveAPI bridge (jsui)
var st = {
    ready: false,
    lastOk: 0,
    wasConnected: false,
    standalone: false,
    seq: -1,
    busy: false,
    busyAt: 0,
    syncBusy: false,
    tickCount: 0,
    lastSnapSig: "",
    snap: null,
    flash: "",
    flashUntil: 0
};
var buttons = [];
var pollTask = null;

if (!IS_WIN && typeof mgraphics != "undefined") {
    mgraphics.init();
    mgraphics.relative_coords = 0;
    mgraphics.autofill = 0;
}

function redraw() {
    if (!dead && !IS_WIN && typeof mgraphics != "undefined") mgraphics.redraw();
}

function flash(msg) {
    st.flash = String(msg || "");
    st.flashUntil = now() + 4000;
    redraw();
}

function connected() {
    return st.lastOk > 0 && (now() - st.lastOk < 3500);
}

function scheduleTick() {
    if (dead || IS_WIN) return;
    outlet(0, "poll_tick");
}

function poll_tick() {
    tick();
}

function bang() {
    if (IS_WIN) { winStart(); return; }
    st.ready = true;
    syncLiveSet(true);
    if (!pollTask) {
        pollTask = new Task(scheduleTick, this);
        pollTask.interval = 850;
    }
    pollTask.repeat();
    redraw();
}

function loadbang() {
    if (IS_WIN) { winStart(); return; }
    redraw();
}

function notifydeleted() {
    dead = true;
    if (pollTask) pollTask.cancel();
    if (winSizeTask) winSizeTask.cancel();
    abortPending();
}

function request(method, path, body, done) {
    if (dead) return;
    var r = new XMLHttpRequest();
    pending.push(r);
    r.open(method, BASE + path);
    r.onreadystatechange = function () {
        if (this.readyState != 4) return;
        var k = pending.indexOf(this);
        if (k >= 0) pending.splice(k, 1);
        if (dead) return;
        var data = null;
        try { data = JSON.parse(this.responseText); } catch (e) { data = null; }
        if (data && this.status >= 200 && this.status < 300) {
            var prev = connected();
            st.lastOk = now();
            if (!prev && !st.wasConnected) {
                st.wasConnected = true;
                outlet(1, "reload", BASE + "/m4l-chat");
            }
            st.wasConnected = true;
        }
        if (done) done(data, this.status);
    };
    if (body !== null && body !== undefined) {
        r.setRequestHeader("Content-Type", "application/json");
        r.send(JSON.stringify(body));
    } else {
        r.send();
    }
}

function tick() {
    if (dead || IS_WIN) return;
    st.tickCount++;
    if (!connected()) st.wasConnected = false;
    // the app is closed: ask every 5th tick (4.5 s) instead of every 0.9 s, so Max's log is not one refused
    // connection after another; once it answers, every tick again
    var due = connected() || st.tickCount % 5 === 1;
    if (due && !(st.busy && now() - st.busyAt < 3000)) {
        st.busy = true;
        st.busyAt = now();
        request("GET", "/api/m4l/poll?since=" + st.seq, null, function (d) {
            st.busy = false;
            if (!d) { redraw(); return; }
            st.standalone = !!d.engine_stopped;
            var first = st.seq < 0;
            var ranCmd = false;
            if (typeof d.seq == "number" && first) {
                st.seq = d.seq;
            } else if (d.cmds && d.cmds.length) {
                for (var i = 0; i < d.cmds.length; i++) {
                    var cmd = d.cmds[i];
                    if (typeof cmd.id == "number" && cmd.id > st.seq) {
                        execCmd(cmd);
                        st.seq = cmd.id;
                        ranCmd = true;
                    }
                }
            } else if (typeof d.seq == "number" && d.seq > st.seq) {
                st.seq = d.seq;
            }
            if (ranCmd || d.need_sync) {
                syncLiveSet(true);
            }
            redraw();
        });
    }
    if (st.ready && (st.tickCount % 7 === 0)) {
        quickCheckLiveSet();
    }
}

// ---------------------------------------------------------------- LiveAPI reading
function nameOf(api) {
    try {
        var v = api.get("name");
        return (v instanceof Array) ? v.join(" ") : String(v || "");
    } catch (e) {
        return "";
    }
}

function readNum(api, prop, fallback) {
    try {
        var v = parseFloat(api.get(prop));
        return isNaN(v) ? fallback : v;
    } catch (e) {
        return fallback;
    }
}

function readBool(api, prop) {
    try {
        return parseInt(api.get(prop), 10) ? true : false;
    } catch (e) {
        return false;
    }
}

function readParamDisplay(api, val) {
    try {
        var s = api.call("str_for_value", val);
        return (s instanceof Array) ? s.join(" ") : String(s || "");
    } catch (e) {
        return "";
    }
}

function readDevices(basePath) {
    var out = [];
    try {
        var parent = new LiveAPI(basePath);
        var nd = Math.min(24, parent.getcount("devices"));
        for (var i = 0; i < nd; i++) {
            try {
                var dp = basePath + " devices " + i;
                var dev = new LiveAPI(dp);
                if (!dev || !dev.id || dev.id == "0") continue;
                var cls = "";
                try { cls = String(dev.get("class_name") || ""); } catch (e0) { cls = ""; }
                var on = true;
                try {
                    var p0 = new LiveAPI(dp + " parameters 0");
                    if (p0 && p0.id && p0.id != "0") on = parseInt(p0.get("value"), 10) ? true : false;
                } catch (e1) { on = true; }
                out.push({index: i, name: nameOf(dev), class_name: cls, on: on});
            } catch (e2) { }
        }
    } catch (e3) { }
    return out;
}

function readTrack(basePath, idx, kind) {
    var t = new LiveAPI(basePath);
    if (!t || !t.id || t.id == "0") return null;
    var canArm = (kind == "track") ? readBool(t, "can_be_armed") : false;
    var isGroup = (kind == "track") ? readBool(t, "is_foldable") : false;
    var vol = 0.85, volDisp = "0.0 dB", pan = 0.0, panDisp = "C";
    try {
        var va = new LiveAPI(basePath + " mixer_device volume");
        if (va && va.id && va.id != "0") {
            vol = readNum(va, "value", 0.85);
            volDisp = readParamDisplay(va, vol);
        }
    } catch (e0) { }
    if (kind != "master") {
        try {
            var pa = new LiveAPI(basePath + " mixer_device panning");
            if (pa && pa.id && pa.id != "0") {
                pan = readNum(pa, "value", 0.0);
                panDisp = readParamDisplay(pa, pan);
            }
        } catch (e1) { }
    }
    return {
        index: idx,
        kind: kind,
        name: nameOf(t),
        is_group: isGroup,
        mute: kind == "master" ? false : readBool(t, "mute"),
        solo: kind == "master" ? false : readBool(t, "solo"),
        arm: (canArm && !isGroup) ? readBool(t, "arm") : false,
        volume: Math.round(vol * 10000) / 10000,
        volume_display: volDisp,
        panning: Math.round(pan * 1000) / 1000,
        panning_display: panDisp,
        devices: readDevices(basePath)
    };
}

function quickCheckLiveSet() {
    if (dead || IS_WIN || !st.ready) return;
    try {
        var song = new LiveAPI("live_set");
        if (!song || !song.id || song.id == "0") return;
        var tempo = Math.round(readNum(song, "tempo", 120.0) * 100) / 100;
        var playing = readBool(song, "is_playing");
        var nt = Math.min(64, song.getcount("tracks"));
        var selName = "";
        try {
            var sel = new LiveAPI("live_set view selected_track");
            if (sel && sel.id && sel.id != "0") selName = nameOf(sel);
        } catch (e0) { }
        if (!st.snap || nt !== st.snap.track_count || selName !== st.snap.selected_track) {
            syncLiveSet(false);
            return;
        }
        if (st.snap.tempo !== tempo || st.snap.is_playing !== playing) {
            st.snap.tempo = tempo;
            st.snap.is_playing = playing;
            redraw();
        }
    } catch (e) { }
}

function readLiveSet() {
    if (!st.ready) return null;
    try {
        var song = new LiveAPI("live_set");
        if (!song || !song.id || song.id == "0") return null;
        var tempo = readNum(song, "tempo", 120.0);
        var sigNum = parseInt(readNum(song, "signature_numerator", 4), 10) || 4;
        var sigDen = parseInt(readNum(song, "signature_denominator", 4), 10) || 4;
        var playing = readBool(song, "is_playing");
        var beat = readNum(song, "current_song_time", 0.0);
        var loopOn = readBool(song, "loop");
        var loopStart = readNum(song, "loop_start", 0.0);
        var loopLength = readNum(song, "loop_length", 16.0);
        var songLen = readNum(song, "song_length", 0.0);

        var selName = "";
        try {
            var sel = new LiveAPI("live_set view selected_track");
            if (sel && sel.id && sel.id != "0") selName = nameOf(sel);
        } catch (e0) { }

        var tracks = [];
        var nt = Math.min(64, song.getcount("tracks"));
        for (var i = 0; i < nt; i++) {
            var tr = readTrack("live_set tracks " + i, i, "track");
            if (tr) tracks.push(tr);
        }
        var returns = [];
        var nr = Math.min(16, song.getcount("return_tracks"));
        for (var j = 0; j < nr; j++) {
            var rt = readTrack("live_set return_tracks " + j, j, "return");
            if (rt) returns.push(rt);
        }
        var master = readTrack("live_set master_track", 0, "master");
        return {
            tempo: Math.round(tempo * 100) / 100,
            signature_numerator: sigNum,
            signature_denominator: sigDen,
            time_signature: sigNum + "/" + sigDen,
            is_playing: playing,
            current_song_time: Math.round(beat * 1000) / 1000,
            loop: loopOn,
            loop_start: Math.round(loopStart * 10000) / 10000,
            loop_length: Math.round(loopLength * 10000) / 10000,
            song_length: Math.round(songLen * 10000) / 10000,
            selected_track: selName,
            track_count: tracks.length,
            tracks: tracks,
            return_tracks: returns,
            master_track: master
        };
    } catch (e) {
        return null;
    }
}

function syncLiveSet(force) {
    if (dead || IS_WIN || !st.ready) return;
    var snap = readLiveSet();
    if (!snap) return;
    st.snap = snap;
    var sig = JSON.stringify(snap);
    if (!force && sig == st.lastSnapSig) return;
    if (st.syncBusy && !force) return;
    st.lastSnapSig = sig;
    st.syncBusy = true;
    request("POST", "/api/m4l/context", snap, function (d) {
        st.syncBusy = false;
        if (force && d && d.ok) flash("Synced " + snap.tracks.length + " tracks (" + snap.tempo + " BPM)");
        redraw();
    });
}

// ---------------------------------------------------------------- LiveAPI command execution
function findTrackApi(target, indexHint) {
    var song = new LiveAPI("live_set");
    var name = String(target || "").trim();
    if (name.toLowerCase() == "master" || name.toLowerCase() == "main") {
        return new LiveAPI("live_set master_track");
    }
    var n = song.getcount("tracks");
    if (name) {
        for (var i = 0; i < n; i++) {
            var t = new LiveAPI("live_set tracks " + i);
            if (nameOf(t) == name) return t;
        }
        var nr = song.getcount("return_tracks");
        for (var r = 0; r < nr; r++) {
            var rt = new LiveAPI("live_set return_tracks " + r);
            if (nameOf(rt) == name) return rt;
        }
        var low = name.toLowerCase();
        for (var k = 0; k < n; k++) {
            var tk = new LiveAPI("live_set tracks " + k);
            if (nameOf(tk).toLowerCase() == low) return tk;
        }
    }
    if (typeof indexHint == "number" && indexHint >= 0 && indexHint < n) {
        return new LiveAPI("live_set tracks " + indexHint);
    }
    return null;
}

function findDeviceApi(trackApi, devName, devIdx) {
    var nd = trackApi.getcount("devices");
    if (typeof devIdx == "number" && devIdx >= 0 && devIdx < nd) {
        return new LiveAPI(trackApi.unquotedpath + " devices " + devIdx);
    }
    var want = String(devName || "").trim().toLowerCase();
    for (var i = 0; i < nd; i++) {
        var d = new LiveAPI(trackApi.unquotedpath + " devices " + i);
        if (nameOf(d).toLowerCase() == want) return d;
    }
    for (var j = 0; j < nd; j++) {
        var dj = new LiveAPI(trackApi.unquotedpath + " devices " + j);
        if (nameOf(dj).toLowerCase().indexOf(want) >= 0) return dj;
    }
    return null;
}

function parseDbText(txt) {
    var s = String(txt || "").trim().toLowerCase();
    if (s.indexOf("-inf") >= 0) return -70.0;
    var m = s.match(/-?\d+(?:\.\d+)?/);
    return m ? parseFloat(m[0]) : NaN;
}

function dbToSlider(volApi, targetDb) {
    var lo = 0.0, hi = 1.0, mid = 0.85;
    for (var it = 0; it < 14; it++) {
        mid = (lo + hi) * 0.5;
        var d = parseDbText(readParamDisplay(volApi, mid));
        if (isNaN(d)) break;
        if (d < targetDb) lo = mid; else hi = mid;
    }
    return Math.max(0.0, Math.min(1.0, mid));
}

var prevTurnUndo = [];
var lastExecTurnId = "";

function resetTurnUndoIfNeeded(turnId) {
    var tid = String(turnId || "");
    if (tid && tid !== lastExecTurnId) {
        prevTurnUndo = [];
        lastExecTurnId = tid;
    }
}

function recordTurnUndo(entry) {
    if (!entry) return;
    prevTurnUndo.push(entry);
    if (prevTurnUndo.length > 64) prevTurnUndo.shift();
}

function findTrackIndex(song, target, indexHint) {
    var n = song.getcount("tracks");
    var name = String(target || "").trim();
    if (name) {
        for (var i = 0; i < n; i++) {
            var t = new LiveAPI("live_set tracks " + i);
            if (nameOf(t) == name) return i;
        }
        var low = name.toLowerCase();
        for (var k = 0; k < n; k++) {
            var tk = new LiveAPI("live_set tracks " + k);
            if (nameOf(tk).toLowerCase() == low) return k;
        }
    }
    if (typeof indexHint == "number" && indexHint >= 0 && indexHint < n) {
        return indexHint;
    }
    return -1;
}

function trackIdList(song) {
    var ids = [];
    var n = song.getcount("tracks");
    for (var i = 0; i < n; i++) {
        ids.push(String(new LiveAPI("live_set tracks " + i).id));
    }
    return ids;
}

function firstNewId(before, after) {
    for (var i = 0; i < after.length; i++) {
        if (before.indexOf(after[i]) < 0) return after[i];
    }
    return "";
}

function findTrackIndexById(song, id) {
    var ids = trackIdList(song);
    return ids.indexOf(String(id));
}

function idListOf(api, prop) {
    var out = [];
    try {
        var v = api.get(prop);
        if (v instanceof Array) {
            for (var i = 0; i < v.length; i++) {
                if (String(v[i]) != "id") out.push(String(v[i]));
            }
        }
    } catch (e) {}
    return out;
}

function findSendApi(trackApi, sendSpec, sendIndex) {
    var ns = trackApi.getcount("sends");
    if (ns <= 0) {
        var mix = new LiveAPI(trackApi.unquotedpath + " mixer_device");
        ns = mix.getcount("sends");
    }
    if (typeof sendIndex == "number" && sendIndex >= 0 && sendIndex < ns) {
        return new LiveAPI(trackApi.unquotedpath + " mixer_device sends " + sendIndex);
    }
    var want = String(sendSpec || "").trim().toLowerCase();
    if (want) {
        for (var i = 0; i < ns; i++) {
            var s = new LiveAPI(trackApi.unquotedpath + " mixer_device sends " + i);
            var sn = nameOf(s).toLowerCase();
            if (sn == want || sn.indexOf(want) === 0) return s;
        }
        var code = want.charCodeAt(0);
        if (want.length === 1 && code >= 97 && code <= 122) {
            var letterIdx = code - 97;
            if (letterIdx >= 0 && letterIdx < ns) {
                return new LiveAPI(trackApi.unquotedpath + " mixer_device sends " + letterIdx);
            }
        }
    }
    if (ns > 0) return new LiveAPI(trackApi.unquotedpath + " mixer_device sends 0");
    return null;
}

function writeMidiNotes(clipApi, notes) {
    var clean = [];
    for (var i = 0; i < notes.length; i++) {
        var n = notes[i];
        if (!n) continue;
        var pitch = Math.max(0, Math.min(127, Math.round(parseFloat(n.pitch))));
        if (isNaN(pitch)) continue;
        var stTime = Math.max(0.0, Math.round((parseFloat(n.start_time !== undefined ? n.start_time : n.start_beat) || 0.0) * 10000) / 10000);
        var dur = Math.max(0.02, Math.round((parseFloat(n.duration !== undefined ? n.duration : n.length_beats) || 0.25) * 10000) / 10000);
        var vel = Math.max(1, Math.min(127, Math.round(parseFloat(n.velocity !== undefined ? n.velocity : 96) || 96)));
        var mt = n.mute ? 1 : 0;
        clean.push({pitch: pitch, start_time: stTime, duration: dur, velocity: vel, mute: mt});
    }
    var payload = {notes: clean};
    try {
        clipApi.call("add_new_notes", payload);
        return clean.length;
    } catch (e1) { }
    try {
        clipApi.call("add_new_notes", JSON.stringify(payload));
        return clean.length;
    } catch (e2) { }
    clipApi.call("set_notes");
    clipApi.call("notes", clean.length);
    for (var j = 0; j < clean.length; j++) {
        var m = clean[j];
        clipApi.call("note", m.pitch, m.start_time.toFixed(4), m.duration.toFixed(4), m.velocity, m.mute);
    }
    clipApi.call("done");
    return clean.length;
}

function applyLoopRange(song, lStart, lLen, lOn) {
    if (lStart !== undefined && lStart !== null && lLen !== undefined && lLen !== null) {
        var curStart = readNum(song, "loop_start", 0.0);
        if (lStart < curStart) {
            song.set("loop_start", lStart);
            song.set("loop_length", lLen);
        } else {
            song.set("loop_length", lLen);
            song.set("loop_start", lStart);
        }
    } else if (lStart !== undefined && lStart !== null) {
        song.set("loop_start", lStart);
    } else if (lLen !== undefined && lLen !== null) {
        song.set("loop_length", lLen);
    }
    if (lOn !== undefined && lOn !== null) {
        song.set("loop", lOn ? 1 : 0);
    }
}

function undoTurnInLive() {
    if (!prevTurnUndo.length) {
        return {ok: false, detail: "Nothing from previous turn to undo"};
    }
    // Each change is reverted by what it touched (never song.undo, which would also undo the
    // producer's own hand edits made after the turn).
    var song = new LiveAPI("live_set");
    var reverted = 0;
    var skipped = [];
    for (var i = prevTurnUndo.length - 1; i >= 0; i--) {
        var ent = prevTurnUndo[i];
        try {
            if (ent.kind == "created_track") {
                var tIdx = findTrackIndexById(song, ent.id);
                if (tIdx < 0) {
                    skipped.push(ent.label + ": track was deleted");
                    continue;
                }
                song.call("delete_track", tIdx);
                reverted++;
            } else if (ent.kind == "created_clip") {
                var cTi = findTrackIndexById(song, ent.trackId);
                if (cTi < 0) {
                    skipped.push(ent.label + ": track was deleted");
                    continue;
                }
                var cSlot = new LiveAPI("live_set tracks " + cTi + " clip_slots " + ent.slotIdx);
                var cClip = new LiveAPI("live_set tracks " + cTi + " clip_slots " + ent.slotIdx + " clip");
                if (!cSlot.id || cSlot.id == "0" || !readBool(cSlot, "has_clip") || String(cClip.id) != String(ent.clipId)) {
                    skipped.push(ent.label + ": clip was deleted or replaced");
                    continue;
                }
                cSlot.call("delete_clip");
                reverted++;
            } else if (ent.kind == "created_arr_clip") {
                var aTi = findTrackIndexById(song, ent.trackId);
                if (aTi < 0) {
                    skipped.push(ent.label + ": track was deleted");
                    continue;
                }
                var aTrk = new LiveAPI("live_set tracks " + aTi);
                if (idListOf(aTrk, "arrangement_clips").indexOf(String(ent.clipId)) < 0) {
                    skipped.push(ent.label + ": clip was deleted");
                    continue;
                }
                aTrk.call("delete_clip", "id", ent.clipId);
                reverted++;
            } else if (ent.kind == "created_scene") {
                var scN = song.getcount("scenes");
                var scIdx = -1;
                for (var sk = 0; sk < scN; sk++) {
                    if (String(new LiveAPI("live_set scenes " + sk).id) == String(ent.id)) { scIdx = sk; break; }
                }
                if (scIdx < 0) {
                    skipped.push(ent.label + ": scene was deleted");
                    continue;
                }
                var sceneBusy = false;
                var nTr = song.getcount("tracks");
                for (var tk = 0; tk < nTr; tk++) {
                    var tr2 = new LiveAPI("live_set tracks " + tk);
                    if (scIdx < tr2.getcount("clip_slots") && readBool(new LiveAPI("live_set tracks " + tk + " clip_slots " + scIdx), "has_clip")) {
                        sceneBusy = true;
                        break;
                    }
                }
                if (sceneBusy) {
                    skipped.push(ent.label + ": scene now holds clips");
                    continue;
                }
                song.call("delete_scene", scIdx);
                reverted++;
            } else if (ent.kind == "unrevertable") {
                skipped.push(ent.label);
            } else if (ent.kind == "param") {
                var pApi = new LiveAPI(ent.path);
                if (!pApi || !pApi.id || pApi.id == "0") {
                    skipped.push(ent.label + " (missing)");
                    continue;
                }
                var curV = readNum(pApi, "value", NaN);
                var tol = ent.tol || 0.005;
                if (isNaN(curV) || Math.abs(curV - ent.after) > tol) {
                    skipped.push(ent.label + " (hand-edited)");
                    continue;
                }
                pApi.set("value", ent.prev);
                reverted++;
            } else if (ent.kind == "prop") {
                var tPath = ent.path;
                if (ent.trackId) {
                    var rIdx = findTrackIndexById(song, ent.trackId);
                    if (rIdx < 0) {
                        skipped.push(ent.label + ": track was deleted");
                        continue;
                    }
                    tPath = "live_set tracks " + rIdx;
                }
                var tApi = new LiveAPI(tPath);
                if (!tApi || !tApi.id || tApi.id == "0") {
                    skipped.push(ent.label + " (missing)");
                    continue;
                }
                if (ent.isNum) {
                    var curN = readNum(tApi, ent.prop, NaN);
                    if (isNaN(curN) || Math.abs(curN - ent.after) > (ent.tol || 0.02)) {
                        skipped.push(ent.label + " (hand-edited)");
                        continue;
                    }
                    tApi.set(ent.prop, ent.prev);
                } else if (ent.isBool) {
                    var curB = readBool(tApi, ent.prop) ? 1 : 0;
                    if (curB !== ent.after) {
                        skipped.push(ent.label + " (hand-edited)");
                        continue;
                    }
                    tApi.set(ent.prop, ent.prev);
                } else {
                    var curS = nameOf(tApi);
                    if (curS !== ent.after) {
                        skipped.push(ent.label + " (hand-edited)");
                        continue;
                    }
                    tApi.set(ent.prop, ent.prev);
                }
                reverted++;
            } else if (ent.kind == "loop") {
                var curLS = readNum(song, "loop_start", 0.0);
                var curLL = readNum(song, "loop_length", 16.0);
                if (Math.abs(curLS - ent.afterStart) > 0.02 || Math.abs(curLL - ent.afterLen) > 0.02) {
                    skipped.push("Loop range (hand-edited)");
                    continue;
                }
                applyLoopRange(song, ent.prevStart, ent.prevLen, ent.prevLoop);
                reverted++;
            }
        } catch (eU) {
            skipped.push(ent.label + " (" + eU + ")");
        }
    }
    prevTurnUndo = [];
    var head = "Undid " + reverted + " change" + (reverted == 1 ? "" : "s");
    if (skipped.length > 0) {
        return {ok: reverted > 0, detail: head + "; " + skipped.length + " skipped: " + skipped.join(", ")};
    }
    return {ok: true, detail: head};
}

function execCmd(c) {
    if (!st.ready || !c) return;
    var act = String(c.action || c.type || "");
    var ok = true;
    var detail = "";
    if (act != "undo_turn") {
        resetTurnUndoIfNeeded(c.turn_id || c.id);
    }
    try {
        var song = new LiveAPI("live_set");
        if (act == "undo_turn") {
            var uRes = undoTurnInLive();
            ok = uRes.ok;
            detail = uRes.detail;
            lastExecTurnId = "";
        } else if (act == "play") {
            song.call("start_playing");
            detail = "Playing";
        } else if (act == "stop") {
            song.call("stop_playing");
            detail = "Stopped";
        } else if (act == "set_tempo") {
            var bpm = Math.max(20.0, Math.min(999.0, parseFloat(c.bpm !== undefined ? c.bpm : c.tempo)));
            if (isNaN(bpm)) throw "invalid bpm";
            var prevBpm = readNum(song, "tempo", 120.0);
            song.set("tempo", bpm);
            recordTurnUndo({kind: "prop", path: "live_set", prop: "tempo", isNum: true, tol: 0.05, prev: prevBpm, after: bpm, label: "Tempo"});
            detail = "Tempo " + bpm + " BPM";
        } else if (act == "select_track") {
            var stTrk = findTrackApi(c.track, c.index);
            if (!stTrk) throw "track not found: " + c.track;
            var view = new LiveAPI("live_set view");
            view.set("selected_track", "id", stTrk.id);
            detail = "Selected " + nameOf(stTrk);
        } else if (act == "jump") {
            var jTrk = c.track ? findTrackApi(c.track, c.index) : null;
            var jView = new LiveAPI("live_set view");
            if (jTrk) jView.set("selected_track", "id", jTrk.id);
            var appView = new LiveAPI("live_app view");
            appView.call("show_view", "Arranger");
            var beat = c.beat !== undefined ? c.beat : c.start;
            if (beat !== undefined && beat !== null) {
                var bVal = Math.max(0.0, parseFloat(beat));
                song.set("current_song_time", bVal);
                if (c.end !== undefined && c.end !== null) {
                    var lLen = Math.max(1.0, parseFloat(c.end) - bVal);
                    applyLoopRange(song, bVal, lLen, null);
                }
            }
            detail = "Jumped" + (jTrk ? " to " + nameOf(jTrk) : "");
        } else if (act == "set_track_mute") {
            var mTrk = findTrackApi(c.track, c.index);
            if (!mTrk) throw "track not found: " + c.track;
            var prevMute = readBool(mTrk, "mute") ? 1 : 0;
            var nextMute = c.mute ? 1 : 0;
            mTrk.set("mute", nextMute);
            recordTurnUndo({kind: "prop", path: mTrk.unquotedpath, prop: "mute", isBool: true, prev: prevMute, after: nextMute, label: nameOf(mTrk) + " mute"});
            detail = nameOf(mTrk) + (c.mute ? " muted" : " unmuted");
        } else if (act == "set_track_solo") {
            var sTrk = findTrackApi(c.track, c.index);
            if (!sTrk) throw "track not found: " + c.track;
            var prevSolo = readBool(sTrk, "solo") ? 1 : 0;
            var nextSolo = c.solo ? 1 : 0;
            sTrk.set("solo", nextSolo);
            recordTurnUndo({kind: "prop", path: sTrk.unquotedpath, prop: "solo", isBool: true, prev: prevSolo, after: nextSolo, label: nameOf(sTrk) + " solo"});
            detail = nameOf(sTrk) + (c.solo ? " soloed" : " unsoloed");
        } else if (act == "set_track_arm") {
            var aTrk = findTrackApi(c.track, c.index);
            if (!aTrk) throw "track not found: " + c.track;
            var isGrp = readBool(aTrk, "is_foldable");
            var canArm = readBool(aTrk, "can_be_armed");
            if (isGrp || !canArm) throw nameOf(aTrk) + " cannot be armed";
            var prevArm = readBool(aTrk, "arm") ? 1 : 0;
            var nextArm = c.arm ? 1 : 0;
            aTrk.set("arm", nextArm);
            recordTurnUndo({kind: "prop", path: aTrk.unquotedpath, prop: "arm", isBool: true, prev: prevArm, after: nextArm, label: nameOf(aTrk) + " arm"});
            detail = nameOf(aTrk) + (c.arm ? " armed" : " disarmed");
        } else if (act == "set_track_volume") {
            var vTrk = findTrackApi(c.track, c.index);
            if (!vTrk) throw "track not found: " + c.track;
            var volApi = new LiveAPI(vTrk.unquotedpath + " mixer_device volume");
            var prevVol = readNum(volApi, "value", 0.85);
            var vNorm = (c.db !== undefined && c.db !== null)
                ? dbToSlider(volApi, Math.max(-70.0, Math.min(6.0, parseFloat(c.db))))
                : Math.max(0.0, Math.min(1.0, parseFloat(c.value)));
            if (isNaN(vNorm)) throw "invalid volume";
            volApi.set("value", vNorm);
            recordTurnUndo({kind: "param", path: volApi.unquotedpath, prev: prevVol, after: vNorm, tol: 0.008, label: nameOf(vTrk) + " vol"});
            detail = nameOf(vTrk) + " vol " + readParamDisplay(volApi, vNorm);
        } else if (act == "set_track_pan") {
            var pTrk = findTrackApi(c.track, c.index);
            if (!pTrk) throw "track not found: " + c.track;
            var panApi = new LiveAPI(pTrk.unquotedpath + " mixer_device panning");
            var prevPan = readNum(panApi, "value", 0.0);
            var pVal = Math.max(-1.0, Math.min(1.0, parseFloat(c.pan !== undefined ? c.pan : c.value)));
            if (isNaN(pVal)) throw "invalid pan";
            panApi.set("value", pVal);
            recordTurnUndo({kind: "param", path: panApi.unquotedpath, prev: prevPan, after: pVal, tol: 0.008, label: nameOf(pTrk) + " pan"});
            detail = nameOf(pTrk) + " pan " + readParamDisplay(panApi, pVal);
        } else if (act == "set_send_level") {
            var sndTrk = findTrackApi(c.track, c.index);
            if (!sndTrk) throw "track not found: " + c.track;
            var sndApi = findSendApi(sndTrk, c.send, c.send_index);
            if (!sndApi) throw "send not found on " + nameOf(sndTrk);
            var prevSnd = readNum(sndApi, "value", 0.0);
            var sNorm = (c.db !== undefined && c.db !== null)
                ? dbToSlider(sndApi, Math.max(-70.0, Math.min(0.0, parseFloat(c.db))))
                : Math.max(0.0, Math.min(1.0, parseFloat(c.value)));
            if (isNaN(sNorm)) throw "invalid send value";
            sndApi.set("value", sNorm);
            recordTurnUndo({kind: "param", path: sndApi.unquotedpath, prev: prevSnd, after: sNorm, tol: 0.008, label: nameOf(sndTrk) + " send"});
            detail = nameOf(sndTrk) + " send " + readParamDisplay(sndApi, sNorm);
        } else if (act == "set_device_on") {
            var dTrk = findTrackApi(c.track, c.index);
            if (!dTrk) throw "track not found: " + c.track;
            var dev = findDeviceApi(dTrk, c.device, c.device_index);
            if (!dev) throw "device not found";
            var p0 = new LiveAPI(dev.unquotedpath + " parameters 0");
            var prevOn = readNum(p0, "value", 1.0);
            var nextOn = c.on ? 1 : 0;
            p0.set("value", nextOn);
            recordTurnUndo({kind: "param", path: p0.unquotedpath, prev: prevOn, after: nextOn, tol: 0.05, label: nameOf(dev) + " power"});
            detail = nameOf(dev) + (c.on ? " on" : " off");
        } else if (act == "set_device_param") {
            var dpTrk = findTrackApi(c.track, c.index);
            if (!dpTrk) throw "track not found: " + c.track;
            var dpDev = findDeviceApi(dpTrk, c.device, c.device_index);
            if (!dpDev) throw "device not found";
            var np = dpDev.getcount("parameters");
            var paramApi = null;
            if (typeof c.param_index == "number" && c.param_index >= 0 && c.param_index < np) {
                paramApi = new LiveAPI(dpDev.unquotedpath + " parameters " + c.param_index);
            } else {
                var pw = String(c.param || "").trim().toLowerCase();
                for (var pi = 0; pi < np; pi++) {
                    var pa = new LiveAPI(dpDev.unquotedpath + " parameters " + pi);
                    if (nameOf(pa).toLowerCase() == pw) { paramApi = pa; break; }
                }
            }
            if (!paramApi) throw "parameter not found: " + c.param;
            var pmin = readNum(paramApi, "min", 0.0);
            var pmax = readNum(paramApi, "max", 1.0);
            var prevVal = readNum(paramApi, "value", pmin);
            var targetVal = Math.max(pmin, Math.min(pmax, parseFloat(c.value)));
            if (isNaN(targetVal)) throw "invalid parameter value";
            paramApi.set("value", targetVal);
            recordTurnUndo({
                kind: "param",
                path: paramApi.unquotedpath,
                prev: prevVal,
                after: targetVal,
                tol: Math.max(0.005, Math.abs(pmax - pmin) * 0.008),
                label: nameOf(dpDev) + " " + nameOf(paramApi)
            });
            detail = nameOf(dpDev) + " · " + nameOf(paramApi) + " = " + readParamDisplay(paramApi, targetVal);
        } else if (act == "create_midi_track" || act == "create_audio_track") {
            var insIdx = (typeof c.insert_index == "number") ? c.insert_index : -1;
            var idsBefore = trackIdList(song);
            var beforeCnt = idsBefore.length;
            song.call(act, insIdx);
            var idsAfter = trackIdList(song);
            var afterCnt = idsAfter.length;
            var newTrkId = firstNewId(idsBefore, idsAfter);
            var createdIdx = newTrkId ? idsAfter.indexOf(newTrkId) : ((insIdx >= 0 && insIdx < afterCnt) ? insIdx : Math.max(0, afterCnt - 1));
            var newTrk = new LiveAPI("live_set tracks " + createdIdx);
            if (c.name && newTrk && newTrk.id && newTrk.id != "0") {
                newTrk.set("name", String(c.name));
            }
            if (newTrkId) {
                recordTurnUndo({kind: "created_track", id: newTrkId, label: "Created track " + (c.name || nameOf(newTrk))});
            } else {
                recordTurnUndo({kind: "unrevertable", label: "Created track (could not tell which track is new)"});
            }
            detail = "Created " + (act == "create_midi_track" ? "MIDI" : "Audio") + " track " + (c.name || nameOf(newTrk) || ("#" + afterCnt));
            if (beforeCnt == afterCnt) detail = "Track created";
        } else if (act == "duplicate_track") {
            var dIdx = findTrackIndex(song, c.track, c.index);
            if (dIdx < 0) throw "track not found: " + c.track;
            var dupBefore = trackIdList(song);
            song.call("duplicate_track", dIdx);
            var dupAfter = trackIdList(song);
            // The copy is whichever track id is new (a group's copy is not always at index + 1).
            var dupId = firstNewId(dupBefore, dupAfter);
            var dupTrk = new LiveAPI("live_set tracks " + (dupId ? dupAfter.indexOf(dupId) : (dIdx + 1)));
            if (dupId && c.name && dupTrk && dupTrk.id && dupTrk.id != "0") {
                dupTrk.set("name", String(c.name));
            }
            if (dupId) {
                recordTurnUndo({kind: "created_track", id: dupId, label: "Duplicated track " + (c.name || nameOf(dupTrk))});
            } else {
                recordTurnUndo({kind: "unrevertable", label: "Duplicated track (could not tell which track is new)"});
            }
            detail = "Duplicated track -> " + (c.name || nameOf(dupTrk));
        } else if (act == "rename_track") {
            var rTrk = findTrackApi(c.track, c.index);
            if (!rTrk) throw "track not found: " + c.track;
            var prevNm = nameOf(rTrk);
            var nextNm = String(c.name || "").trim();
            if (!nextNm) throw "missing name";
            rTrk.set("name", nextNm);
            recordTurnUndo({kind: "prop", path: rTrk.unquotedpath, trackId: String(rTrk.id), prop: "name", prev: prevNm, after: nextNm, label: "Rename " + prevNm});
            detail = "Renamed " + prevNm + " -> " + nextNm;
        } else if (act == "create_midi_clip") {
            var mcTrk = findTrackApi(c.track, c.index);
            if (!mcTrk) throw "track not found: " + c.track;
            var nSlots = mcTrk.getcount("clip_slots");
            var slotIdx = (typeof c.slot_index == "number" && c.slot_index >= 0) ? c.slot_index : -1;
            var createdExtraScene = false;
            var extraSceneId = "";
            if (slotIdx < 0) {
                for (var si = 0; si < nSlots; si++) {
                    var csCheck = new LiveAPI(mcTrk.unquotedpath + " clip_slots " + si);
                    if (!readBool(csCheck, "has_clip")) { slotIdx = si; break; }
                }
            }
            var slotApi = (slotIdx >= 0) ? new LiveAPI(mcTrk.unquotedpath + " clip_slots " + slotIdx) : null;
            if (slotIdx < 0 || !slotApi || !slotApi.id || slotApi.id == "0") {
                new LiveAPI("live_set").call("create_scene", -1);
                createdExtraScene = true;
                extraSceneId = new LiveAPI("live_set scenes " + Math.max(0, song.getcount("scenes") - 1)).id;
                slotIdx = Math.max(0, mcTrk.getcount("clip_slots") - 1);
                slotApi = new LiveAPI(mcTrk.unquotedpath + " clip_slots " + slotIdx);
            }
            if (!slotApi || !slotApi.id || slotApi.id == "0") throw "clip slot unavailable";
            if (readBool(slotApi, "has_clip")) {
                if (c.overwrite === true) {
                    slotApi.call("delete_clip");
                } else {
                    var emptyIdx = -1;
                    var curSlots = mcTrk.getcount("clip_slots");
                    for (var ei = 0; ei < curSlots; ei++) {
                        var csEmpty = new LiveAPI(mcTrk.unquotedpath + " clip_slots " + ei);
                        if (!readBool(csEmpty, "has_clip")) { emptyIdx = ei; break; }
                    }
                    if (emptyIdx < 0) {
                        new LiveAPI("live_set").call("create_scene", -1);
                        createdExtraScene = true;
                        extraSceneId = new LiveAPI("live_set scenes " + Math.max(0, song.getcount("scenes") - 1)).id;
                        emptyIdx = Math.max(0, mcTrk.getcount("clip_slots") - 1);
                    }
                    slotIdx = emptyIdx;
                    slotApi = new LiveAPI(mcTrk.unquotedpath + " clip_slots " + slotIdx);
                    if (!slotApi || !slotApi.id || slotApi.id == "0" || readBool(slotApi, "has_clip")) {
                        throw "clip slot occupied";
                    }
                }
            }
            var lenBeats = Math.max(0.25, parseFloat(c.length_beats) || 16.0);
            slotApi.call("create_clip", lenBeats);
            var clipApi = new LiveAPI(slotApi.unquotedpath + " clip");
            if (c.clip_name) clipApi.set("name", String(c.clip_name));
            var wrote = (c.notes && c.notes.length) ? writeMidiNotes(clipApi, c.notes) : 0;
            if (createdExtraScene) {
                recordTurnUndo({kind: "created_scene", id: String(extraSceneId), label: "Created scene"});
            }
            recordTurnUndo({kind: "created_clip", trackId: String(mcTrk.id), slotIdx: slotIdx, clipId: String(clipApi.id), label: "Created clip on " + nameOf(mcTrk)});
            detail = nameOf(mcTrk) + " slot " + slotIdx + " clip (" + wrote + " notes)";
        } else if (act == "create_audio_clip") {
            var acTrk = findTrackApi(c.track, c.index);
            if (!acTrk) throw "track not found: " + c.track;
            var posB = Math.max(0.0, parseFloat(c.position_beats) || 0.0);
            var arrBefore = idListOf(acTrk, "arrangement_clips");
            acTrk.call("create_audio_clip", String(c.wav_path), posB);
            var arrNew = firstNewId(arrBefore, idListOf(acTrk, "arrangement_clips"));
            if (arrNew) {
                recordTurnUndo({kind: "created_arr_clip", trackId: String(acTrk.id), clipId: arrNew, label: "Loaded WAV onto " + nameOf(acTrk)});
            } else {
                recordTurnUndo({kind: "unrevertable", label: "Loaded WAV onto " + nameOf(acTrk) + " (could not tell which clip is new)"});
            }
            detail = "Loaded WAV onto " + nameOf(acTrk);
        } else if (act == "fire_clip_slot") {
            var fcTrk = findTrackApi(c.track, c.index);
            if (!fcTrk) throw "track not found: " + c.track;
            var fSlotIdx = Math.max(0, parseInt(c.slot_index, 10) || 0);
            var fSlot = new LiveAPI(fcTrk.unquotedpath + " clip_slots " + fSlotIdx);
            if (!fSlot || !fSlot.id || fSlot.id == "0") throw "clip slot not found";
            fSlot.call("fire");
            detail = "Fired " + nameOf(fcTrk) + " slot " + fSlotIdx;
        } else if (act == "fire_scene") {
            var nSc = song.getcount("scenes");
            var scApi = null;
            if (typeof c.scene_index == "number" && c.scene_index >= 0 && c.scene_index < nSc) {
                scApi = new LiveAPI("live_set scenes " + c.scene_index);
            } else if (c.scene) {
                var sw = String(c.scene).trim().toLowerCase();
                for (var sci = 0; sci < nSc; sci++) {
                    var scCand = new LiveAPI("live_set scenes " + sci);
                    if (nameOf(scCand).toLowerCase() == sw) { scApi = scCand; break; }
                }
            }
            if (!scApi || !scApi.id || scApi.id == "0") throw "scene not found";
            scApi.call("fire");
            detail = "Fired scene " + (nameOf(scApi) || "");
        } else if (act == "create_scene") {
            var scIdx = (typeof c.insert_index == "number") ? c.insert_index : -1;
            song.call("create_scene", scIdx);
            var scCount = song.getcount("scenes");
            var newScIdx = (scIdx >= 0 && scIdx < scCount) ? scIdx : Math.max(0, scCount - 1);
            var newSc = new LiveAPI("live_set scenes " + newScIdx);
            if (c.name && newSc && newSc.id && newSc.id != "0") newSc.set("name", String(c.name));
            recordTurnUndo({kind: "created_scene", id: String(newSc.id), label: "Created scene"});
            detail = "Created scene " + (c.name || nameOf(newSc) || ("#" + scCount));
        } else if (act == "set_loop_range") {
            var prevLS = readNum(song, "loop_start", 0.0);
            var prevLL = readNum(song, "loop_length", 16.0);
            var prevLP = readBool(song, "loop") ? 1 : 0;
            var nLS = c.loop_start !== undefined ? Math.max(0.0, parseFloat(c.loop_start)) : prevLS;
            var nLL = c.loop_length !== undefined ? Math.max(0.25, parseFloat(c.loop_length)) : prevLL;
            var nLP = c.loop !== undefined ? (c.loop ? 1 : 0) : null;
            applyLoopRange(song, c.loop_start !== undefined ? nLS : null, c.loop_length !== undefined ? nLL : null, nLP);
            recordTurnUndo({
                kind: "loop",
                prevStart: prevLS,
                prevLen: prevLL,
                prevLoop: prevLP,
                afterStart: nLS,
                afterLen: nLL,
                label: "Loop range"
            });
            detail = "Loop " + nLS + " + " + nLL + " beats";
        } else {
            ok = false;
            detail = "unknown action: " + act;
        }
    } catch (e) {
        ok = false;
        detail = String(e);
    }
    flash(ok ? detail : "Error: " + detail);
    if (c.id !== undefined) {
        request("POST", "/api/m4l/ack", {id: c.id, ok: ok, detail: detail}, null);
    }
}

// ---------------------------------------------------------------- drawing (250 x 169 strip)
function clipText(str, maxW, size) {
    mgraphics.set_font_size(size);
    var s = String(str || "");
    while (s.length > 1 && mgraphics.text_measure(s)[0] > maxW) {
        s = s.slice(0, -2) + "…";
    }
    return s;
}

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
    drawText(label, x + Math.max(4, (w - tw) / 2), y + 14, fg, 10, true);
    buttons.push({x: x, y: y, w: w, h: h, act: act});
}

function paint() {
    if (dead || IS_WIN) return;
    buttons = [];
    // #181715 Studio Dark surface
    mgraphics.set_source_rgba(0.094, 0.090, 0.082, 1);
    mgraphics.rectangle(0, 0, W, H);
    mgraphics.fill();

    // Subtle top accent stripe (violet -> amber)
    mgraphics.set_source_rgba(0.690, 0.596, 0.941, 0.9);
    mgraphics.rectangle(0, 0, W * 0.55, 2);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.878, 0.537, 0.365, 0.9);
    mgraphics.rectangle(W * 0.55, 0, W * 0.45, 2);
    mgraphics.fill();

    var ink = [0.933, 0.902, 0.855, 1];
    var mute = [0.604, 0.569, 0.525, 1];
    var violet = [0.690, 0.596, 0.941, 1];
    var amber = [0.878, 0.537, 0.365, 1];
    var okCol = [0.486, 0.749, 0.557, 1];
    var isConn = connected();

    // Header (leaves [182, 4, 64, 15] clear for live.text "Float Chat")
    drawText("HYPNOMIX AI", 10, 17, ink, 10.5, true);

    // Status row with live connection dot
    mgraphics.set_source_rgba(isConn ? okCol[0] : amber[0], isConn ? okCol[1] : amber[1], isConn ? okCol[2] : amber[2], 1);
    mgraphics.arc(14, 30, 3.5, 0, Math.PI * 2);
    mgraphics.fill();
    drawText(isConn ? "Connected · Live 12" : "Start HypnoMix App", 22, 34, isConn ? okCol : amber, 9.5, false);

    // Live Set summary card
    mgraphics.set_source_rgba(0.125, 0.118, 0.110, 1);
    mgraphics.rectangle_rounded(8, 43, W - 16, 58, 6, 6);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.20, 0.18, 0.16, 1);
    mgraphics.set_line_width(1);
    mgraphics.rectangle_rounded(8.5, 43.5, W - 17, 57, 6, 6);
    mgraphics.stroke();

    var sn = st.snap;
    if (sn) {
        var playLbl = sn.is_playing ? "▶ Playing" : "■ Stopped";
        var topLine = sn.track_count + " tracks · " + sn.tempo.toFixed(1) + " BPM · " + playLbl;
        drawText(clipText(topLine, W - 30, 10), 15, 60, ink, 10, true);
        var selLine = "Selected: " + (sn.selected_track || "(none)");
        drawText(clipText(selLine, W - 30, 9.5), 15, 76, mute, 9.5, false);
        var subLine = (now() < st.flashUntil && st.flash) ? st.flash : (isConn ? "Synced · AI ready" : "Run hypnomix app to connect");
        drawText(clipText(subLine, W - 30, 9), 15, 92, (now() < st.flashUntil && st.flash) ? okCol : violet, 9, false);
    } else {
        drawText("Reading Live Set…", 15, 62, ink, 10, true);
        drawText("Drop on Master or any track", 15, 78, mute, 9.5, false);
        if (now() < st.flashUntil && st.flash) drawText(clipText(st.flash, W - 30, 9), 15, 92, okCol, 9, false);
    }

    // Buttons: Row 1 Pop Out AI Chat; Row 2 Sync Live Set + Open Full App
    drawButton("Pop Out AI Chat", 8, 109, W - 16, 22, [0.36, 0.29, 0.56, 1], violet, [0.97, 0.96, 1, 1], "popout");
    var bw = Math.floor((W - 22) / 2);
    drawButton("Sync Live Set", 8, 137, bw, 22, [0.18, 0.16, 0.14, 1], amber, ink, "sync");
    drawButton("Open Full App", 8 + bw + 6, 137, W - 16 - bw - 6, 22, [0.16, 0.15, 0.14, 1], [0.27, 0.24, 0.21, 1], ink, "app");
}

function onclick(x, y) {
    if (dead || IS_WIN) return;
    for (var i = 0; i < buttons.length; i++) {
        var b = buttons[i];
        if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) {
            act(b.act);
            return;
        }
    }
}

function act(a) {
    if (a == "popout") {
        outlet(0, "popout");
        outlet(1, "front");
        flash("Opened AI Chat window");
    } else if (a == "sync") {
        syncLiveSet(true);
    } else if (a == "app") {
        max.launchbrowser(BASE + "/");
    }
}
"""


def render_js(port=None):
    """Render `hypnomix_ai_chat.js` with the active local app port and geometry."""
    p = app_port() if port is None else int(port)
    return (
        JS.replace("__PORT__", str(p))
        .replace("__W__", str(W))
        .replace("__H__", str(H))
        .replace("__WIN_X__", str(WIN_X))
        .replace("__WIN_Y__", str(WIN_Y))
        .replace("__WIN_W__", str(WIN_W))
        .replace("__WIN_H__", str(WIN_H))
    )


def build_patch(patch, port=None):
    """Transform a blank Max Audio Effect patcher dict into HypnoMix AI Chat."""
    p = patch["patcher"]
    use_port = app_port() if port is None else int(port)
    url = f"http://127.0.0.1:{use_port}/m4l-chat"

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
        if b["box"].get("text") in ("plugin~", "plugout~", "Device vertical limit")
    ]
    keep.append(
        box("obj-20", "live.thisdevice", [160.0, 34.0, 83.0, 22.0], 1, ["bang", "int", "int"])
    )
    keep.append(
        {
            "box": {
                "id": "obj-21",
                "maxclass": "jsui",
                "filename": JS_NAME,
                "border": 0,
                "numinlets": 1,
                "numoutlets": 2,
                "outlettype": ["", ""],
                "parameter_enable": 0,
                "patching_rect": [160.0, 70.0, float(W), float(H)],
                "presentation": 1,
                "presentation_rect": [0.0, 0.0, float(W), float(H)],
            }
        }
    )

    toggle = {
        "box": {
            "id": "obj-22",
            "maxclass": "live.text",
            "mode": 1,
            "text": "Float Chat",
            "texton": "Float Chat",
            "fontsize": 9.0,
            "numinlets": 1,
            "numoutlets": 2,
            "outlettype": ["", ""],
            "parameter_enable": 1,
            "patching_rect": [520.0, 34.0, 64.0, 15.0],
            "presentation": 1,
            "presentation_rect": [float(W - 68), 4.0, 64.0, 15.0],
            "saved_attribute_attributes": {
                "valueof": {
                    "parameter_enum": ["off", "on"],
                    "parameter_longname": "Float Chat",
                    "parameter_shortname": "Float Chat",
                    "parameter_type": 2,
                    "parameter_mmax": 1,
                    "parameter_initial_enable": 1,
                    "parameter_initial": [1],
                }
            },
            "varname": "Float Chat",
        }
    }

    sub = {
        "fileversion": 1,
        "appversion": p.get("appversion", {}),
        "classnamespace": "box",
        "rect": [float(WIN_X), float(WIN_Y), float(WIN_W), float(WIN_H)],
        "toolbarvisible": 0,
        "enablehscroll": 0,
        "enablevscroll": 0,
        "gridonopen": 2,
        "statusbarvisible": 0,
        "default_fontsize": 12.0,
        "autosave": 0,
        "boxes": [
            {
                "box": {
                    "id": "obj-1",
                    "varname": "jweb1",
                    "maxclass": "jweb",
                    "disablefind": 0,
                    "rendermode": 0,
                    "url": url,
                    "numinlets": 1,
                    "numoutlets": 1,
                    "outlettype": [""],
                    "patching_rect": [0.0, 0.0, float(WIN_W), float(WIN_H)],
                }
            },
            box("obj-2", f"js {JS_NAME} window", [20.0, 650.0, 160.0, 22.0], 1, ["", ""]),
            box(
                "obj-3",
                "thispatcher",
                [20.0, 720.0, 69.0, 22.0],
                1,
                ["", ""],
                save=["#N", "thispatcher", ";", "#Q", "end", ";"],
            ),
            box("obj-4", "loadbang", [210.0, 650.0, 58.0, 22.0], 1, ["bang"]),
            {
                "box": {
                    "id": "obj-5",
                    "maxclass": "message",
                    "numinlets": 2,
                    "numoutlets": 1,
                    "outlettype": [""],
                    "patching_rect": [210.0, 685.0, 480.0, 22.0],
                    "text": (
                        "window flags float, window flags grow, window flags nozoom, "
                        'title "HypnoMix AI Assistant", window exec'
                    ),
                }
            },
            box("obj-6", "r ---hypnomix_ai_win", [400.0, 650.0, 128.0, 22.0], 0, [""]),
            box("obj-7", "live.thisdevice", [20.0, 618.0, 83.0, 22.0], 1, ["bang", "int", "int"]),
            {
                "box": {
                    "id": "obj-8",
                    "maxclass": "inlet",
                    "comment": "",
                    "index": 1,
                    "numinlets": 0,
                    "numoutlets": 1,
                    "outlettype": [""],
                    "patching_rect": [550.0, 650.0, 30.0, 30.0],
                }
            },
            box("obj-9", "deferlow", [112.0, 618.0, 56.0, 22.0], 1, [""]),
        ],
        "lines": [
            line("obj-4", 0, "obj-5"),
            line("obj-5", 0, "obj-3"),
            line("obj-4", 0, "obj-9"),
            line("obj-7", 0, "obj-9"),
            line("obj-9", 0, "obj-2"),
            line("obj-1", 0, "obj-2"),
            line("obj-3", 0, "obj-2"),
            line("obj-6", 0, "obj-2"),
            line("obj-2", 0, "obj-3"),
            line("obj-2", 1, "obj-1"),
        ],
    }

    extra = [
        toggle,
        box("obj-23", "sel 1 0", [520.0, 66.0, 46.0, 22.0], 3, ["bang", "bang", ""]),
        {
            "box": {
                "id": "obj-24",
                "maxclass": "message",
                "numinlets": 2,
                "numoutlets": 1,
                "outlettype": [""],
                "patching_rect": [520.0, 98.0, 37.0, 22.0],
                "text": "open",
            }
        },
        {
            "box": {
                "id": "obj-25",
                "maxclass": "message",
                "numinlets": 2,
                "numoutlets": 1,
                "outlettype": [""],
                "patching_rect": [565.0, 98.0, 39.0, 22.0],
                "text": "close",
            }
        },
        box("obj-26", "pcontrol", [520.0, 130.0, 55.0, 22.0], 1, [""]),
        box("obj-27", "p hypnomix_ai_window", [520.0, 162.0, 132.0, 22.0], 1, [], patcher=sub),
        box("obj-28", "route popout poll_tick", [160.0, 255.0, 128.0, 22.0], 1, ["", "", ""]),
        {
            "box": {
                "id": "obj-29",
                "maxclass": "message",
                "numinlets": 2,
                "numoutlets": 1,
                "outlettype": [""],
                "patching_rect": [160.0, 285.0, 29.5, 22.0],
                "text": "1",
            }
        },
        box("obj-30", "s ---hypnomix_ai_win", [310.0, 255.0, 128.0, 22.0], 1, []),
        box("obj-31", "deferlow", [250.0, 34.0, 56.0, 22.0], 1, [""]),
        box("obj-32", "deferlow", [215.0, 285.0, 56.0, 22.0], 1, [""]),
        {
            "box": {
                "id": "obj-33",
                "maxclass": "message",
                "numinlets": 2,
                "numoutlets": 1,
                "outlettype": [""],
                "patching_rect": [215.0, 315.0, 56.0, 22.0],
                "text": "poll_tick",
            }
        },
    ]

    p["boxes"] = extra + keep
    p["lines"] = list(p["lines"]) + [
        line("obj-20", 0, "obj-31"),
        line("obj-31", 0, "obj-21"),
        line("obj-22", 0, "obj-23"),
        line("obj-23", 0, "obj-24"),
        line("obj-23", 1, "obj-25"),
        line("obj-24", 0, "obj-26"),
        line("obj-25", 0, "obj-26"),
        line("obj-26", 0, "obj-27"),
        line("obj-21", 0, "obj-28"),
        line("obj-28", 0, "obj-29"),
        line("obj-29", 0, "obj-22"),
        line("obj-28", 0, "obj-24"),
        line("obj-28", 1, "obj-32"),
        line("obj-32", 0, "obj-33"),
        line("obj-33", 0, "obj-21"),
        line("obj-21", 1, "obj-30"),
    ]
    p["openinpresentation"] = 1
    p["devicewidth"] = float(W)
    p["autosave"] = 0
    p["description"] = "HypnoMix AI Chat: floating AI mixing assistant and live Ableton Set bridge"
    return patch


def build(out, tpl=None, port=None):
    """Build `HypnoMix AI Chat.amxd` and `hypnomix_ai_chat.js` into `out`."""
    tpl_path = Path(tpl) if tpl else D.template()
    if not tpl_path or not tpl_path.exists():
        raise FileNotFoundError(
            "could not find Live's blank Max Audio Effect (is Ableton Live with Max for Live installed?); "
            "pass --template PATH to a 'Max Audio Effect.amxd'"
        )
    head, patch = D.read_amxd(tpl_path)
    out_dir = Path(out).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    use_port = app_port() if port is None else int(port)
    (out_dir / JS_NAME).write_text(render_js(use_port), encoding="utf-8")
    D.write_amxd(out_dir / AMXD_NAME, head, build_patch(patch, port=use_port))
    return out_dir


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="hypnomix aichatdevice",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--out", help="folder to write into (default: your Live User Library)")
    ap.add_argument("--template", help="a blank 'Max Audio Effect.amxd' (default: the one inside your Live)")
    ap.add_argument("--port", type=int, help="HypnoMix app port (default: HYPNOMIX_PORT or 8791)")
    a = ap.parse_args(argv)
    from hypnomix.install import user_library, user_library_words

    lib = user_library()
    max_fx_dir = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
    out = a.out or (max_fx_dir / DEVICE_NAME)
    if not a.out and not lib.is_dir():
        sys.exit(f"no Live User Library at {user_library_words()}: say where to write with --out FOLDER")
    try:
        od = build(out, a.template, port=a.port)
    except (FileNotFoundError, ValueError) as e:   # ValueError: the template is not a blank Max device (read_amxd)
        sys.exit(str(e))
    if not a.out and max_fx_dir.is_dir():
        for stray_name in (AMXD_NAME, JS_NAME):
            stray = max_fx_dir / stray_name
            if stray.is_file():
                try:
                    stray.unlink()
                except OSError:
                    pass
    print(f"wrote {od / AMXD_NAME}\n      {od / JS_NAME}   (keep the two together)")
    print("In Live: drag HypnoMix AI Chat from the browser onto Master or any track, and start the HypnoMix app.")


if __name__ == "__main__":
    main()
