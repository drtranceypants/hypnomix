#!/usr/bin/env python3
"""Make the HypnoMix AI Arranger Max for Live device: AI part generation and loop redo inside Live.

  python -m hypnomix.app.m4l_arranger_device                 write into your Live User Library
  python -m hypnomix.app.m4l_arranger_device --out FOLDER    write into a custom folder

Drag "HypnoMix AI Arranger" (User Library -> Presets -> Audio Effects -> Max Audio Effect -> HypnoMix AI Arranger)
onto Master or any track in Ableton Live. Audio passes through bit-transparently (`plugin~` -> `plugout~`), while a
floating resizable `jweb` window hosts the AI Arranger synced to Live's tempo, time signature, loop brace, and audio
clip paths.
"""
import argparse
import sys
from pathlib import Path

from hypnomix.app import device as D

W, H = 250, 169
WIN_X, WIN_Y, WIN_W, WIN_H = 820, 120, 460, 660
DEFAULT_PORT = D.DEFAULT_PORT
DEVICE_NAME = "HypnoMix AI Arranger"
AMXD_NAME = "HypnoMix AI Arranger.amxd"
JS_NAME = "hypnomix_ai_arranger.js"


def app_port():
    """Port the HypnoMix app listens on (HYPNOMIX_PORT if set, else 8791)."""
    return D.app_port()


PORT = app_port()


JS = r"""// HypnoMix AI Arranger (jsui strip + js floating-window helper) for Max for Live (strict ES5).
autowatch = 1;
immediate = 0;
var IS_WIN = typeof jsarguments != "undefined" && jsarguments.length > 1 && jsarguments[1] == "window";
inlets = 1;
outlets = 2;

var BASE = "http://127.0.0.1:__PORT__";
var W = __W__, H = __H__;
var WIN_W = __WIN_W__, WIN_H = __WIN_H__;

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
    outlet(0, "title", "HypnoMix AI Arranger");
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
    var nw = Math.max(300, Math.min(1400, parseInt(w, 10) || WIN_W));
    var nh = Math.max(360, Math.min(1200, parseInt(h, 10) || WIN_H));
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
            var nw = Math.max(300, r - l);
            var nh = Math.max(360, b - t);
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
    outlet(1, "read", urlStr ? String(urlStr) : (BASE + "/m4l-arranger"));
}

function front() {
    if (!IS_WIN || dead) return;
    winApplyFlags(true);
}

function onloadstart() {}
function onloadend() {}
function url() {}
function title() {}
function anything() {}

// ================================================================ device strip + LiveAPI sync (jsui)
var st = {
    ready: false,
    lastOk: 0,
    wasConnected: false,
    seq: -1,
    busy: false,
    busyAt: 0,
    syncBusy: false,
    tickCount: 0,
    lastSnapSig: "",
    liveVersion: "",
    engine: "",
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
    readLiveVersion();
    syncLiveSet(true);
    refreshEngine();
    if (!pollTask) {
        pollTask = new Task(scheduleTick, this);
        pollTask.interval = 900;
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
                outlet(1, "reload", BASE + "/m4l-arranger");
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

function readLiveVersion() {
    try {
        var app = new LiveAPI("live_app");
        var major = parseInt(app.call("get_major_version"), 10);
        var minor = parseInt(app.call("get_minor_version"), 10);
        if (!isNaN(major) && major > 0) st.liveVersion = String(major) + (isNaN(minor) ? "" : "." + minor);
    } catch (e) { }
}

// Ask the app which AI engines are installed so the strip never claims more than is true.
function refreshEngine() {
    if (dead || IS_WIN) return;
    request("GET", "/api/m4l/arranger/state", null, function (d) {
        if (!d || !d.models || !(d.models.models instanceof Array)) { st.engine = "not available"; redraw(); return; }
        var ready = 0;
        for (var i = 0; i < d.models.models.length; i++) {
            if (d.models.models[i].installed) ready++;
        }
        var lyria = (d.lyria_key && d.lyria_key.set) ? 1 : 0;
        st.engine = (ready + lyria > 0) ? (ready + (ready == 1 ? " engine" : " engines") + " installed" + (lyria ? " + Lyria key" : "")) : "no AI engine installed yet";
        redraw();
    });
}

function nameOf(api) {
    try {
        var v = api.get("name");
        return (v instanceof Array) ? v.join(" ") : String(v || "");
    } catch (e) { return ""; }
}

function readNum(api, prop, fallback) {
    try {
        var v = parseFloat(api.get(prop));
        return isNaN(v) ? fallback : v;
    } catch (e) { return fallback; }
}

function readBool(api, prop) {
    try {
        return parseInt(api.get(prop), 10) ? true : false;
    } catch (e) { return false; }
}

function readStr(api, prop) {
    try {
        var v = api.get(prop);
        return (v instanceof Array) ? v.join(" ") : String(v || "");
    } catch (e) { return ""; }
}

function collectAudioClips(trackPath, trackName) {
    var clips = [];
    try {
        var trk = new LiveAPI(trackPath);
        // a group track has no arrangement clips, and asking logs an error in Max's console on every sync
        if (readBool(trk, "is_foldable")) return clips;
        var arrIds = trk.get("arrangement_clips");
        if (arrIds && arrIds.length >= 2) {
            for (var i = 0; i + 1 < arrIds.length && clips.length < 24; i += 2) {
                var clip = new LiveAPI("id " + arrIds[i + 1]);
                if (!clip || !clip.id || clip.id == "0") continue;
                if (!readBool(clip, "is_audio_clip")) continue;
                var fp = readStr(clip, "file_path");
                if (!fp) continue;
                var stB = readNum(clip, "start_time", 0.0);
                var enB = readNum(clip, "end_time", stB + 4.0);
                clips.push({
                    track: trackName,
                    name: nameOf(clip),
                    file_path: fp,
                    start_time: Math.round(stB * 10000) / 10000,
                    end_time: Math.round(enB * 10000) / 10000,
                    length: Math.round(Math.max(0.0, enB - stB) * 10000) / 10000,
                    muted: readBool(clip, "muted"),
                    is_arrangement: true
                });
            }
        }
        var ns = Math.min(16, trk.getcount("clip_slots"));
        for (var s = 0; s < ns && clips.length < 32; s++) {
            var cs = new LiveAPI(trackPath + " clip_slots " + s);
            if (!cs || !readBool(cs, "has_clip")) continue;
            var sc = new LiveAPI(cs.unquotedpath + " clip");
            if (!sc || !readBool(sc, "is_audio_clip")) continue;
            var sfp = readStr(sc, "file_path");
            if (!sfp) continue;
            var clen = readNum(sc, "length", 4.0);
            clips.push({
                track: trackName,
                name: nameOf(sc),
                file_path: sfp,
                start_time: 0.0,
                end_time: Math.round(clen * 10000) / 10000,
                length: Math.round(clen * 10000) / 10000,
                muted: readBool(sc, "muted"),
                is_arrangement: false,
                slot_index: s
            });
        }
    } catch (e) { }
    return clips;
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
        var loopLen = readNum(song, "loop_length", 16.0);
        var songLen = readNum(song, "song_length", 0.0);
        var selName = "";
        try {
            var sel = new LiveAPI("live_set view selected_track");
            if (sel && sel.id && sel.id != "0") selName = nameOf(sel);
        } catch (e0) { }

        var tracks = [];
        var allClips = [];
        var nt = Math.min(48, song.getcount("tracks"));
        for (var i = 0; i < nt; i++) {
            var tp = "live_set tracks " + i;
            var t = new LiveAPI(tp);
            if (!t || !t.id || t.id == "0") continue;
            var tName = nameOf(t);
            var tClips = collectAudioClips(tp, tName);
            for (var c = 0; c < tClips.length && allClips.length < 64; c++) {
                allClips.push(tClips[c]);
            }
            var tInfo = {
                index: i,
                kind: "track",
                name: tName,
                is_group: readBool(t, "is_foldable"),
                has_midi_input: readBool(t, "has_midi_input"),
                mute: readBool(t, "mute"),
                solo: readBool(t, "solo"),
                arm: false,
                devices: [],
                audio_clips: tClips
            };
            // Real fader and pan values; left out (not guessed) when Live will not tell us.
            try {
                var vApi = new LiveAPI(tp + " mixer_device volume");
                if (vApi && vApi.id && vApi.id != "0") {
                    var vv = parseFloat(vApi.get("value"));
                    if (!isNaN(vv)) tInfo.volume = Math.round(vv * 10000) / 10000;
                }
                var pApi = new LiveAPI(tp + " mixer_device panning");
                if (pApi && pApi.id && pApi.id != "0") {
                    var pv = parseFloat(pApi.get("value"));
                    if (!isNaN(pv)) tInfo.panning = Math.round(pv * 1000) / 1000;
                }
            } catch (eMix) { }
            tracks.push(tInfo);
        }
        return {
            source: "arranger",
            tempo: Math.round(tempo * 100) / 100,
            signature_numerator: sigNum,
            signature_denominator: sigDen,
            time_signature: sigNum + "/" + sigDen,
            is_playing: playing,
            current_song_time: Math.round(beat * 1000) / 1000,
            loop: loopOn,
            loop_start: Math.round(loopStart * 10000) / 10000,
            loop_length: Math.round(loopLen * 10000) / 10000,
            song_length: Math.round(songLen * 10000) / 10000,
            selected_track: selName,
            track_count: tracks.length,
            tracks: tracks,
            return_tracks: [],
            audio_clips: allClips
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
    // The playhead moves constantly while playing; it must not count as a change or every poll would re-send the whole set.
    var keepTime = snap.current_song_time;
    snap.current_song_time = 0;
    var sig = JSON.stringify(snap);
    snap.current_song_time = keepTime;
    if (!force && sig == st.lastSnapSig) return;
    if (st.syncBusy && !force) return;
    st.lastSnapSig = sig;
    st.syncBusy = true;
    request("POST", "/api/m4l/context", snap, function (d) {
        st.syncBusy = false;
        if (force && d && d.ok) flash("Synced " + snap.audio_clips.length + " audio clips (" + snap.tempo + " BPM)");
        redraw();
    });
}

function findTrackApi(target, indexHint) {
    var song = new LiveAPI("live_set");
    var name = String(target || "").trim();
    var n = song.getcount("tracks");
    if (name) {
        for (var i = 0; i < n; i++) {
            var t = new LiveAPI("live_set tracks " + i);
            if (nameOf(t) == name) return t;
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

function idList(api, prop) {
    var out = [];
    try {
        var raw = api.get(prop);
        if (raw && raw.length) {
            for (var i = 0; i + 1 < raw.length; i += 2) out.push(String(raw[i + 1]));
        }
    } catch (e) { }
    return out;
}

function countArrangementClips(trk) {
    try { return idList(trk, "arrangement_clips").length; } catch (e) { return 0; }
}

// Create an audio track and return a LiveAPI for exactly that track, found by its new id (never by name).
function createAudioTrack(song, insIdx) {
    var before = idList(song, "tracks");
    song.call("create_audio_track", insIdx);
    var after = idList(song, "tracks");
    for (var i = 0; i < after.length; i++) {
        if (before.indexOf(after[i]) < 0) return new LiveAPI("id " + after[i]);
    }
    return null;
}

function execCmd(c) {
    if (!st.ready || !c) return;
    var act = String(c.action || c.type || "");
    var ok = true;
    var detail = "";
    try {
        var song = new LiveAPI("live_set");
        if (act == "create_audio_track") {
            var insIdx = (typeof c.insert_index == "number") ? c.insert_index : -1;
            var trk = createAudioTrack(song, insIdx);
            if (!trk) throw "could not create the track";
            if (c.name) trk.set("name", String(c.name));
            var view = new LiveAPI("live_set view");
            view.set("selected_track", "id", trk.id);
            detail = "Created track " + (c.name || nameOf(trk));
        } else if (act == "create_audio_clip") {
            var acTrk = null;
            if (c.new_track) {
                // One step: make the track and put the clip on THAT track (by its id), never on a same-named track.
                acTrk = createAudioTrack(song, -1);
                if (!acTrk) throw "could not create the track";
                if (c.name) acTrk.set("name", String(c.name));
                new LiveAPI("live_set view").set("selected_track", "id", acTrk.id);
            } else {
                acTrk = findTrackApi(c.track, c.index);
            }
            if (!acTrk) throw "track not found: " + c.track;
            var posB = Math.max(0.0, parseFloat(c.position_beats) || 0.0);
            var clipsBefore = countArrangementClips(acTrk);
            var placed = false;
            try {
                acTrk.call("create_audio_clip", String(c.wav_path), posB);
                placed = countArrangementClips(acTrk) > clipsBefore;
            } catch (eClip) {
                placed = false;
            }
            detail = placed
                ? "Placed audio clip on " + nameOf(acTrk)
                : "Track ready (" + nameOf(acTrk) + "); the clip was not placed, so drag the WAV into Arrangement";
        } else if (act == "set_loop_range") {
            var nLS = c.loop_start !== undefined ? Math.max(0.0, parseFloat(c.loop_start)) : readNum(song, "loop_start", 0.0);
            var nLL = c.loop_length !== undefined ? Math.max(0.25, parseFloat(c.loop_length)) : readNum(song, "loop_length", 16.0);
            song.set("loop_start", nLS);
            song.set("loop_length", nLL);
            if (c.loop !== undefined) song.set("loop", c.loop ? 1 : 0);
            detail = "Loop " + nLS + " + " + nLL + " beats";
        } else if (act == "select_track") {
            var sTrk = findTrackApi(c.track, c.index);
            if (!sTrk) throw "track not found";
            new LiveAPI("live_set view").set("selected_track", "id", sTrk.id);
            detail = "Selected " + nameOf(sTrk);
        } else {
            ok = false;
            detail = "unsupported arranger action: " + act;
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
        request("GET", "/api/m4l/poll?role=arranger&since=" + st.seq, null, function (d) {
            st.busy = false;
            if (!d) { redraw(); return; }
            var first = st.seq < 0;
            var ranCmd = false;
            if (typeof d.seq == "number" && !first && d.seq < st.seq) {
                // The app was restarted and numbers its commands from the start again. Go back to zero so the
                // first command after the restart is picked up on the next poll, then re-send the Live Set.
                st.seq = 0;
                syncLiveSet(true);
                redraw();
                return;
            }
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
            if (ranCmd || d.need_sync) syncLiveSet(true);
            redraw();
        });
    }
    if (st.ready && (st.tickCount % 7 === 0)) {
        syncLiveSet(false);
    }
    if (st.ready && (st.tickCount % 33 === 0)) {
        refreshEngine();
    }
}

// ---------------------------------------------------------------- drawing (250 x 169 strip)
function clipText(str, maxW, size) {
    mgraphics.set_font_size(size);
    var s = String(str || "");
    while (s.length > 1 && mgraphics.text_measure(s)[0] > maxW) s = s.slice(0, -2) + "…";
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
    mgraphics.set_source_rgba(0.094, 0.090, 0.082, 1);
    mgraphics.rectangle(0, 0, W, H);
    mgraphics.fill();

    mgraphics.set_source_rgba(0.337, 0.651, 0.812, 0.9);
    mgraphics.rectangle(0, 0, W * 0.55, 2);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.690, 0.596, 0.941, 0.9);
    mgraphics.rectangle(W * 0.55, 0, W * 0.45, 2);
    mgraphics.fill();

    var ink = [0.933, 0.902, 0.855, 1];
    var mute = [0.604, 0.569, 0.525, 1];
    var violet = [0.690, 0.596, 0.941, 1];
    var sky = [0.337, 0.651, 0.812, 1];
    var amber = [0.878, 0.537, 0.365, 1];
    var okCol = [0.486, 0.749, 0.557, 1];
    var isConn = connected();

    drawText("AI ARRANGER", 10, 17, ink, 10.5, true);

    mgraphics.set_source_rgba(isConn ? okCol[0] : amber[0], isConn ? okCol[1] : amber[1], isConn ? okCol[2] : amber[2], 1);
    mgraphics.arc(14, 30, 3.5, 0, Math.PI * 2);
    mgraphics.fill();
    drawText(isConn ? ("Connected" + (st.liveVersion ? " · Live " + st.liveVersion : "")) : "Start HypnoMix App", 22, 34, isConn ? okCol : amber, 9.5, false);

    mgraphics.set_source_rgba(0.125, 0.118, 0.110, 1);
    mgraphics.rectangle_rounded(8, 43, W - 16, 58, 6, 6);
    mgraphics.fill();
    mgraphics.set_source_rgba(0.20, 0.18, 0.16, 1);
    mgraphics.set_line_width(1);
    mgraphics.rectangle_rounded(8.5, 43.5, W - 17, 57, 6, 6);
    mgraphics.stroke();

    var sn = st.snap;
    if (sn) {
        var topLine = sn.tempo.toFixed(1) + " BPM · " + sn.time_signature + " · " + sn.audio_clips.length + " clips";
        drawText(clipText(topLine, W - 30, 10), 15, 60, ink, 10, true);
        var loopEnd = sn.loop_start + sn.loop_length;
        var loopLine = "Loop: beats " + sn.loop_start.toFixed(1) + "–" + loopEnd.toFixed(1) + (sn.loop ? " (ON)" : " (off)");
        drawText(clipText(loopLine, W - 30, 9.5), 15, 76, mute, 9.5, false);
        var subLine = (now() < st.flashUntil && st.flash) ? st.flash : (isConn ? ("AI: " + (st.engine || "checking…")) : "Run hypnomix app to connect");
        drawText(clipText(subLine, W - 30, 9), 15, 92, (now() < st.flashUntil && st.flash) ? okCol : sky, 9, false);
    } else {
        drawText("Reading Live Set…", 15, 62, ink, 10, true);
        drawText("Syncs tempo, loop & audio clips", 15, 78, mute, 9.5, false);
        if (now() < st.flashUntil && st.flash) drawText(clipText(st.flash, W - 30, 9), 15, 92, okCol, 9, false);
    }

    drawButton("Pop Out AI Arranger", 8, 109, W - 16, 22, [0.22, 0.34, 0.48, 1], sky, [0.97, 0.96, 1, 1], "popout");
    var bw = Math.floor((W - 22) / 2);
    drawButton("Sync Live Set", 8, 137, bw, 22, [0.18, 0.16, 0.14, 1], violet, ink, "sync");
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
        flash("Opened AI Arranger window");
    } else if (a == "sync") {
        syncLiveSet(true);
    } else if (a == "app") {
        max.launchbrowser(BASE + "/");
    }
}
"""


def render_js(port=None):
    """Render `hypnomix_ai_arranger.js` with the active local app port and geometry."""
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
    """Transform a blank Max Audio Effect patcher dict into HypnoMix AI Arranger."""
    p = patch["patcher"]
    use_port = app_port() if port is None else int(port)
    url = f"http://127.0.0.1:{use_port}/m4l-arranger"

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
            "text": "Float Panel",
            "texton": "Float Panel",
            "fontsize": 9.0,
            "numinlets": 1,
            "numoutlets": 2,
            "outlettype": ["", ""],
            "parameter_enable": 1,
            "patching_rect": [520.0, 34.0, 66.0, 15.0],
            "presentation": 1,
            "presentation_rect": [float(W - 70), 4.0, 66.0, 15.0],
            "saved_attribute_attributes": {
                "valueof": {
                    "parameter_enum": ["off", "on"],
                    "parameter_longname": "Float Arranger",
                    "parameter_shortname": "Float Arranger",
                    "parameter_type": 2,
                    "parameter_mmax": 1,
                    "parameter_initial_enable": 1,
                    "parameter_initial": [1],
                }
            },
            "varname": "Float Arranger",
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
            box("obj-2", f"js {JS_NAME} window", [20.0, 690.0, 175.0, 22.0], 1, ["", ""]),
            box(
                "obj-3",
                "thispatcher",
                [20.0, 760.0, 69.0, 22.0],
                1,
                ["", ""],
                save=["#N", "thispatcher", ";", "#Q", "end", ";"],
            ),
            box("obj-4", "loadbang", [210.0, 690.0, 58.0, 22.0], 1, ["bang"]),
            {
                "box": {
                    "id": "obj-5",
                    "maxclass": "message",
                    "numinlets": 2,
                    "numoutlets": 1,
                    "outlettype": [""],
                    "patching_rect": [210.0, 725.0, 480.0, 22.0],
                    "text": (
                        "window flags float, window flags grow, window flags nozoom, "
                        'title "HypnoMix AI Arranger", window exec'
                    ),
                }
            },
            box("obj-6", "r ---hypnomix_arr_win", [400.0, 690.0, 128.0, 22.0], 0, [""]),
            box("obj-7", "live.thisdevice", [20.0, 658.0, 83.0, 22.0], 1, ["bang", "int", "int"]),
            {
                "box": {
                    "id": "obj-8",
                    "maxclass": "inlet",
                    "comment": "",
                    "index": 1,
                    "numinlets": 0,
                    "numoutlets": 1,
                    "outlettype": [""],
                    "patching_rect": [550.0, 690.0, 30.0, 30.0],
                }
            },
            box("obj-9", "deferlow", [112.0, 658.0, 56.0, 22.0], 1, [""]),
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
        box("obj-27", "p hypnomix_arranger_window", [520.0, 162.0, 152.0, 22.0], 1, [], patcher=sub),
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
        box("obj-30", "s ---hypnomix_arr_win", [310.0, 255.0, 128.0, 22.0], 1, []),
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
    p["description"] = "HypnoMix AI Arranger: AI part generation and loop redo inside Live"
    return patch


def build(out, tpl=None, port=None):
    """Build `HypnoMix AI Arranger.amxd` and `hypnomix_ai_arranger.js` into `out`."""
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
        prog="hypnomix arrangerdevice",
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
    except (FileNotFoundError, ValueError) as e:
        sys.exit(str(e))
    print(f"wrote {od / AMXD_NAME}\n      {od / JS_NAME}   (keep the two together)")
    print("In Live: drag HypnoMix AI Arranger from the browser onto Master or any track.")


if __name__ == "__main__":
    main()
